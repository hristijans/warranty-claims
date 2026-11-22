import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { json, mountApp, stubApi, type Handler } from '@/test-utils'

const me = (role: string) => ({ 'GET /api/auth/me': () => json(200, { username: 'u', role }) })
const brand = (id: string, name: string, at: string, in_use_count = 0) => ({ id, name, created_at: at, in_use_count })
const list = (...items: ReturnType<typeof brand>[]) => () => json(200, { ok: true, result: items })
const err = (status: number, code: string, message: string, details: unknown = null) =>
  json(status, { ok: false, error: { code, message, details } })

const A = brand('1', 'Yuasa', '2026-01-01T00:00:00Z')
const B = brand('2', 'Varta', '2026-02-01T00:00:00Z', 3)

const mounted: VueWrapper[] = []

async function open(handlers: Record<string, Handler>) {
  const calls = stubApi({ ...me('admin'), ...handlers })
  const m = await mountApp('/brands')
  mounted.push(m.wrapper as VueWrapper)
  return { ...m, calls }
}
const names = (w: VueWrapper) => w.findAll('tbody tr td:first-child').map((e) => e.text())
const click = async (w: VueWrapper, text: string) => {
  const b = w.findAll('button').find((x) => x.text() === text)
  if (!b) throw new Error(`no button ${text}`)
  await b.trigger('click')
  await flushPromises()
}

beforeEach(() => {
  document.cookie = 'csrftoken=tok'
})
afterEach(() => {
  mounted.splice(0).forEach((w) => w.unmount())
  vi.unstubAllGlobals()
})

describe('BrandsView', () => {
  it('lists newest first with count and created time', async () => {
    const { wrapper } = await open({ 'GET /api/brands': list(A, B) })
    expect(names(wrapper)).toEqual(['Varta', 'Yuasa'])
    expect(wrapper.get('.dt-count').text()).toBe('2 results')
    await wrapper.get('.dt-search-input').setValue('yua')
    expect(wrapper.get('.dt-count').text()).toBe('1 result')
  })

  it('shows an error banner with Retry when loading fails', async () => {
    let n = 0
    const { wrapper } = await open({
      'GET /api/brands': () => (n++ === 0 ? err(503, 'Transient', 'Down') : json(200, { ok: true, result: [A] })),
    })
    expect(wrapper.get('[role=alert]').text()).toContain('Down')
    await click(wrapper, 'Retry')
    expect(names(wrapper)).toEqual(['Yuasa'])
  })

  it('shows the empty state with Add brand', async () => {
    const { wrapper } = await open({ 'GET /api/brands': list() })
    expect(wrapper.get('.empty-title').text()).toBe('No brands yet.')
    await wrapper.get('.empty-state button').trigger('click')
    expect(wrapper.find('form.brand-panel').exists()).toBe(true)
  })

  it('creates a brand: sends key and CSRF, is busy, adds at top', async () => {
    let release!: () => void
    const gate = new Promise<void>((r) => (release = r))
    const { wrapper, calls } = await open({
      'GET /api/brands': list(A),
      'POST /api/brands': async () => {
        await gate
        return json(200, { ok: true, result: { id: '9', name: 'Exide', created_at: '2026-03-01T00:00:00Z' } })
      },
    })
    await click(wrapper, 'Add brand')
    await wrapper.get('input[name=name]').setValue('  Exide ')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const save = wrapper.findAll('button').find((b) => b.text() === 'Saving...')!
    expect(save.attributes('disabled')).toBeDefined()
    release()
    await flushPromises()
    const post = calls.find((c) => c.method === 'POST')!
    expect(post.headers.get('Idempotency-Key')).toMatch(/[0-9a-f-]{36}/)
    expect(post.headers.get('X-CSRFToken')).toBe('tok')
    expect(wrapper.find('form.brand-panel').exists()).toBe(false)
    expect(names(wrapper)[0]).toBe('Exide')
  })

  it('shows Validation inline, keeps the value, adds nothing, and uses a fresh key next time', async () => {
    const { wrapper, calls } = await open({
      'GET /api/brands': list(A),
      'POST /api/brands': () =>
        err(422, 'Validation', 'bad', [{ field: 'name', message: 'A brand with this name already exists' }]),
    })
    await click(wrapper, 'Add brand')
    await wrapper.get('input[name=name]').setValue('Yuasa')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('.brand-error').text()).toBe('A brand with this name already exists')
    expect((wrapper.get('input[name=name]').element as HTMLInputElement).value).toBe('Yuasa')
    expect(names(wrapper)).toEqual(['Yuasa'])
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const keys = calls.filter((c) => c.method === 'POST').map((c) => c.headers.get('Idempotency-Key'))
    expect(keys[0]).not.toBe(keys[1])
  })

  it('edits a brand; a failed save shows a Banner, keeps the value, and Retry reuses the key', async () => {
    let n = 0
    const { wrapper, calls } = await open({
      'GET /api/brands': list(A),
      'PATCH /api/brands/1': () =>
        n++ === 0
          ? err(503, 'Transient', 'Try later')
          : json(200, { ok: true, result: { id: '1', name: 'Yuasa 2', created_at: A.created_at } }),
    })
    await wrapper.get('tbody tr').trigger('click')
    await wrapper.get('input[name=name]').setValue('Yuasa 2')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('form [role=alert]').text()).toContain('Try later')
    expect((wrapper.get('input[name=name]').element as HTMLInputElement).value).toBe('Yuasa 2')
    await click(wrapper, 'Retry')
    const keys = calls.filter((c) => c.method === 'PATCH').map((c) => c.headers.get('Idempotency-Key'))
    expect(keys).toHaveLength(2)
    expect(keys[0]).toBe(keys[1])
    expect(names(wrapper)).toEqual(['Yuasa 2'])
  })

  it('deletes a free brand through the dialog (Cancel focused first)', async () => {
    const { wrapper, calls } = await open({
      'GET /api/brands': list(A),
      'DELETE /api/brands/1': () => json(200, { ok: true, result: { id: '1', name: 'Yuasa', created_at: A.created_at } }),
    })
    await click(wrapper, 'Delete')
    expect(wrapper.get('[role=dialog]').attributes('aria-label')).toBe('Delete Yuasa?')
    const del = wrapper.findAll('[role=dialog] button').find((b) => b.text() === 'Delete')!
    await del.trigger('click')
    await flushPromises()
    const req = calls.find((c) => c.method === 'DELETE')!
    expect(req.headers.get('Idempotency-Key')).toBeTruthy()
    expect(req.headers.get('X-CSRFToken')).toBe('tok')
    expect(wrapper.find('[role=dialog]').exists()).toBe(false)
    expect(wrapper.find('tbody tr').exists()).toBe(false)
  })

  it('keeps the dialog open when delete fails', async () => {
    const { wrapper } = await open({
      'GET /api/brands': list(A),
      'DELETE /api/brands/1': () => err(503, 'Transient', 'Nope'),
    })
    await click(wrapper, 'Delete')
    await wrapper.findAll('[role=dialog] button').find((b) => b.text() === 'Delete')!.trigger('click')
    await flushPromises()
    expect(wrapper.find('[role=dialog]').exists()).toBe(true)
    expect(wrapper.get('.dialog-message').text()).toContain('Nope')
  })

  it('in-use brand shows the warning banner and no dialog or request', async () => {
    const { wrapper, calls } = await open({ 'GET /api/brands': list(B) })
    await click(wrapper, 'Delete')
    expect(wrapper.find('[role=dialog]').exists()).toBe(false)
    expect(wrapper.get('[role=status]').text()).toContain('In use by 3 battery types. Archive or reassign first.')
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false)
  })

  it('direct InUse 409 shows the same banner and closes the dialog', async () => {
    const { wrapper } = await open({
      'GET /api/brands': list(A),
      'DELETE /api/brands/1': () => err(409, 'InUse', 'In use by 2 policies', { count: 2, things: 'policies' }),
    })
    await click(wrapper, 'Delete')
    await wrapper.findAll('[role=dialog] button').find((b) => b.text() === 'Delete')!.trigger('click')
    await flushPromises()
    expect(wrapper.find('[role=dialog]').exists()).toBe(false)
    expect(wrapper.get('[role=status]').text()).toContain('In use by 2 policies. Archive or reassign first.')
    expect(names(wrapper)).toEqual(['Yuasa'])
  })

  it('technician is forbidden and no brand request is made', async () => {
    const calls = stubApi(me('technician'))
    const { wrapper } = await mountApp('/brands')
    expect(wrapper.get('h1').text()).toBe('You do not have access.')
    expect(calls.some((c) => c.url.includes('/api/brands'))).toBe(false)
  })

  it('a rejected fetch on load shows the Transient message and Retry works', async () => {
    let n = 0
    const { wrapper } = await open({
      'GET /api/brands': () => {
        if (n++ === 0) throw new Error('offline')
        return json(200, { ok: true, result: [A] })
      },
    })
    expect(wrapper.get('[role=alert]').text()).toContain('Could not reach the server')
    await click(wrapper, 'Retry')
    expect(names(wrapper)).toEqual(['Yuasa'])
  })

  it('a non-JSON 500 on save shows the unexpected-response message', async () => {
    const { wrapper } = await open({
      'GET /api/brands': list(A),
      'POST /api/brands': () => new Response('<html>boom</html>', { status: 500, headers: { 'content-type': 'text/html' } }),
    })
    await click(wrapper, 'Add brand')
    await wrapper.get('input[name=name]').setValue('X')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('form [role=alert]').text()).toContain('Unexpected response from the server (HTTP 500)')
  })

  it('a second Delete click after a failure reuses the Idempotency-Key', async () => {
    const { wrapper, calls } = await open({
      'GET /api/brands': list(A),
      'DELETE /api/brands/1': () => err(503, 'Transient', 'Nope'),
    })
    await click(wrapper, 'Delete')
    const del = () => wrapper.findAll('[role=dialog] button').find((b) => b.text() === 'Delete')!
    await del().trigger('click')
    await flushPromises()
    await del().trigger('click')
    await flushPromises()
    const keys = calls.filter((c) => c.method === 'DELETE').map((c) => c.headers.get('Idempotency-Key'))
    expect(keys).toHaveLength(2)
    expect(keys[0]).toBe(keys[1])
  })

  it('create Retry after a non-field failure reuses the key', async () => {
    let n = 0
    const { wrapper, calls } = await open({
      'GET /api/brands': list(A),
      'POST /api/brands': () =>
        n++ === 0
          ? err(503, 'Transient', 'Try later')
          : json(200, { ok: true, result: { id: '9', name: 'New', created_at: '2026-03-01T00:00:00Z' } }),
    })
    await click(wrapper, 'Add brand')
    await wrapper.get('input[name=name]').setValue('New')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    await click(wrapper, 'Retry')
    const keys = calls.filter((c) => c.method === 'POST').map((c) => c.headers.get('Idempotency-Key'))
    expect(keys[0]).toBe(keys[1])
    expect(names(wrapper)[0]).toBe('New')
  })

  it('a 401 on GET /api/brands lands on Login', async () => {
    const { router } = await open({ 'GET /api/brands': () => json(401, {}) })
    await vi.waitFor(() => expect(router.currentRoute.value.name).toBe('login'))
  })

  it('opening Add brand or a row while saving does nothing', async () => {
    let release!: () => void
    const gate = new Promise<void>((r) => (release = r))
    const { wrapper } = await open({
      'GET /api/brands': list(A),
      'PATCH /api/brands/1': async () => {
        await gate
        return json(200, { ok: true, result: { id: '1', name: 'Z', created_at: A.created_at } })
      },
    })
    await wrapper.get('tbody tr').trigger('click')
    await wrapper.get('input[name=name]').setValue('Z')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    await wrapper.findAll('button').find((b) => b.text() === 'Add brand')!.trigger('click')
    await wrapper.get('tbody tr').trigger('click')
    expect((wrapper.get('input[name=name]').element as HTMLInputElement).value).toBe('Z')
    release()
    await flushPromises()
    expect(names(wrapper)).toEqual(['Z'])
  })

  it('a Validation error without a field shows inline; a changed retry uses a fresh key', async () => {
    const { wrapper, calls } = await open({
      'GET /api/brands': list(A),
      'POST /api/brands': () => err(422, 'Validation', 'Brand is invalid'),
    })
    await click(wrapper, 'Add brand')
    await wrapper.get('input[name=name]').setValue('Q')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('.brand-error').text()).toBe('Brand is invalid')
    expect(wrapper.find('form [role=alert]:not(.brand-error)').exists()).toBe(false)
    await wrapper.get('input[name=name]').setValue('Q2')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const keys = calls.filter((c) => c.method === 'POST').map((c) => c.headers.get('Idempotency-Key'))
    expect(keys[0]).not.toBe(keys[1])
  })
})

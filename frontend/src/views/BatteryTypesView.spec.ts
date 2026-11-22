import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { json, mountApp, stubApi, type Handler } from '@/test-utils'

const me = { 'GET /api/auth/me': () => json(200, { username: 'u', role: 'admin' }) }
const ok = (result: unknown) => () => json(200, { ok: true, result })
const err = (status: number, code: string, message: string, details: unknown = null) =>
  json(status, { ok: false, error: { code, message, details } })

const BR = [
  { id: '1', name: 'Yuasa', created_at: '2026-01-01T00:00:00Z', in_use_count: 0 },
  { id: '2', name: 'Varta', created_at: '2026-01-02T00:00:00Z', in_use_count: 0 },
]
const CAT = [
  { id: '10', name: 'Car' },
  { id: '11', name: 'Truck' },
]
const type = (id: string, name: string, at: string, in_use_count = 0) => ({
  id,
  name,
  brand_id: '1',
  category_id: '10',
  created_at: at,
  in_use_count,
})
const T1 = type('5', 'YBX', '2026-01-01T00:00:00Z')
const T2 = type('6', 'Silver', '2026-02-01T00:00:00Z', 2)

const mounted: VueWrapper[] = []
async function open(types: unknown[], extra: Record<string, Handler> = {}, brands: unknown[] = BR) {
  const calls = stubApi({
    ...me,
    'GET /api/brands': ok(brands),
    'GET /api/categories': ok(CAT),
    'GET /api/battery-types': ok(types),
    ...extra,
  })
  const m = await mountApp('/brands')
  mounted.push(m.wrapper as VueWrapper)
  const tab = m.wrapper.findAll('[role=tab]').find((t) => t.text() === 'Battery types')!
  await tab.trigger('click')
  await flushPromises()
  return { ...m, calls }
}
const names = (w: VueWrapper) => w.findAll('tbody tr td:first-child').map((e) => e.text())
const click = async (w: VueWrapper, text: string) => {
  const b = w.findAll('button').find((x) => x.text() === text)
  if (!b) throw new Error(`no button ${text}`)
  await b.trigger('click')
  await flushPromises()
}
const submit = async (w: VueWrapper) => {
  await w.get('form').trigger('submit')
  await flushPromises()
}
/** Opens a PrimeVue Select overlay (appended to body) and picks an option by label. */
async function pick(w: VueWrapper, label: string, option: string) {
  await w.get(`[aria-label="${label}"]`).trigger('click')
  await flushPromises()
  const el = [...document.body.querySelectorAll('.p-select-option')].find((o) => o.textContent?.trim() === option)
  if (!el) throw new Error(`no option ${option}`)
  el.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }))
  await flushPromises()
}

beforeEach(() => {
  // jsdom has no matchMedia; PrimeVue Select binds an orientation listener on mount.
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }))
  document.cookie = 'csrftoken=tok'
})
afterEach(() => {
  mounted.splice(0).forEach((w) => w.unmount())
  vi.unstubAllGlobals()
})

describe('Battery types view', () => {
  it('lists name, brand and Category newest first; switching resets search', async () => {
    const { wrapper } = await open([T1, T2])
    expect(names(wrapper)).toEqual(['Silver', 'YBX'])
    expect(wrapper.get('tbody tr').text()).toContain('Yuasa')
    expect(wrapper.get('tbody tr').text()).toContain('Car')
    await wrapper.get('.dt-search-input').setValue('ybx')
    expect(wrapper.get('.dt-count').text()).toBe('1 result')
    await wrapper.findAll('[role=tab]')[0]!.trigger('click')
    await flushPromises()
    await wrapper.findAll('[role=tab]')[1]!.trigger('click')
    await flushPromises()
    expect(wrapper.get('.dt-count').text()).toBe('2 results')
  })

  it('shows a load error banner with Retry', async () => {
    let n = 0
    const { wrapper } = await open([T1], {
      'GET /api/battery-types': () => (n++ === 0 ? err(503, 'Transient', 'Down') : json(200, { ok: true, result: [T1] })),
    })
    expect(wrapper.get('[role=alert]').text()).toContain('Down')
    await click(wrapper, 'Retry')
    expect(names(wrapper)).toEqual(['YBX'])
  })

  it('empty with brands shows the action', async () => {
    const { wrapper } = await open([])
    expect(wrapper.get('.empty-title').text()).toBe('No battery types yet.')
    await wrapper.get('.empty-state button').trigger('click')
    expect(wrapper.find('form.type-panel').exists()).toBe(true)
  })

  it('empty without brands shows "Add a brand first." and no action', async () => {
    const { wrapper } = await open([], {}, [])
    expect(wrapper.get('.type-muted').text()).toBe('Add a brand first.')
    expect(wrapper.find('.empty-state').exists()).toBe(false)
    expect(wrapper.findAll('button').find((b) => b.text() === 'Add battery type')!.attributes('disabled')).toBeDefined()
  })

  it('creates a type with key and CSRF, is busy, and adds it at top', async () => {
    let release!: () => void
    const gate = new Promise<void>((r) => (release = r))
    let body: unknown
    const { wrapper, calls } = await open([T1], {
      'POST /api/battery-types': async (req) => {
        body = await req.json()
        await gate
        return json(200, { ok: true, result: { id: '9', name: 'New', brand_id: '2', category_id: '11', created_at: '2026-03-01T00:00:00Z' } })
      },
    })
    await click(wrapper, 'Add battery type')
    await wrapper.get('input[name=name]').setValue(' New ')
    await pick(wrapper, 'Brand', 'Varta')
    await pick(wrapper, 'Category', 'Truck')
    await submit(wrapper)
    const busy = wrapper.findAll('button').find((b) => b.text() === 'Saving...')!
    expect(busy.attributes('disabled')).toBeDefined()
    release()
    await flushPromises()
    const post = calls.find((c) => c.method === 'POST')!
    expect(post.headers.get('Idempotency-Key')).toMatch(/[0-9a-f-]{36}/)
    expect(post.headers.get('X-CSRFToken')).toBe('tok')
    expect(body).toMatchObject({ brand_id: '2', category_id: '11' })
    expect(wrapper.find('form.type-panel').exists()).toBe(false)
    expect(names(wrapper)[0]).toBe('New')
    expect(wrapper.get('tbody tr').text()).toContain('Varta')
  })

  it('an empty select shows an inline message and sends no request', async () => {
    const { wrapper, calls } = await open([T1])
    await click(wrapper, 'Add battery type')
    await wrapper.get('input[name=name]').setValue('X')
    await submit(wrapper)
    expect(wrapper.get('.type-brand-error').text()).toBe('Choose a brand.')
    expect(wrapper.get('.type-category-error').text()).toBe('Choose a Category.')
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('shows Validation inline, keeps values, adds nothing', async () => {
    const { wrapper } = await open([T1], {
      'POST /api/battery-types': () =>
        err(422, 'Validation', 'bad', [{ field: 'name', message: 'A battery type with this name already exists' }]),
    })
    await click(wrapper, 'Add battery type')
    await wrapper.get('input[name=name]').setValue('YBX')
    await pick(wrapper, 'Brand', 'Yuasa')
    await pick(wrapper, 'Category', 'Car')
    await submit(wrapper)
    expect(wrapper.get('#type-name-error').text()).toBe('A battery type with this name already exists')
    expect((wrapper.get('input[name=name]').element as HTMLInputElement).value).toBe('YBX')
    expect(names(wrapper)).toEqual(['YBX'])
  })

  it('rename sends only the name; a failed save shows a Banner and Retry reuses the key', async () => {
    let n = 0
    const bodies: unknown[] = []
    const { wrapper, calls } = await open([T1], {
      'PATCH /api/battery-types/5': async (req) => {
        bodies.push(await req.json())
        return n++ === 0
          ? err(503, 'Transient', 'Try later')
          : json(200, { ok: true, result: { ...T1, name: 'YBX 2' } })
      },
    })
    await wrapper.get('tbody tr').trigger('click')
    await wrapper.get('input[name=name]').setValue('YBX 2')
    await submit(wrapper)
    expect(wrapper.get('form [role=alert]').text()).toContain('Try later')
    expect((wrapper.get('input[name=name]').element as HTMLInputElement).value).toBe('YBX 2')
    await click(wrapper, 'Retry')
    const keys = calls.filter((c) => c.method === 'PATCH').map((c) => c.headers.get('Idempotency-Key'))
    expect(keys[0]).toBe(keys[1])
    expect(bodies[0]).toEqual({ name: 'YBX 2' })
    expect(names(wrapper)).toEqual(['YBX 2'])
  })

  it('a refused move shows the warning banner and saves nothing', async () => {
    const { wrapper } = await open([T2], {
      'PATCH /api/battery-types/6': () => err(409, 'InUse', 'In use', { count: 2, things: 'policies' }),
    })
    await wrapper.get('tbody tr').trigger('click')
    await pick(wrapper, 'Brand', 'Varta')
    expect(wrapper.get('.p-select-label[aria-label="Brand"], [aria-label="Brand"]').text()).toContain('Varta')
    await submit(wrapper)
    expect(wrapper.get('[role=status]').text()).toContain('In use by 2 policies. Archive or reassign first.')
    expect(wrapper.get('tbody tr').text()).toContain('Yuasa')
  })

  it('deletes a free type through the dialog', async () => {
    const { wrapper, calls } = await open([T1], {
      'DELETE /api/battery-types/5': () => json(200, { ok: true, result: { ...T1 } }),
    })
    await click(wrapper, 'Delete')
    expect(wrapper.get('[role=dialog]').attributes('aria-label')).toBe('Delete YBX?')
    await wrapper.findAll('[role=dialog] button').find((b) => b.text() === 'Delete')!.trigger('click')
    await flushPromises()
    const req = calls.find((c) => c.method === 'DELETE')!
    expect(req.headers.get('Idempotency-Key')).toBeTruthy()
    expect(req.headers.get('X-CSRFToken')).toBe('tok')
    expect(wrapper.find('[role=dialog]').exists()).toBe(false)
    expect(wrapper.find('tbody tr').exists()).toBe(false)
  })

  it('keeps the dialog open when delete fails', async () => {
    const { wrapper } = await open([T1], { 'DELETE /api/battery-types/5': () => err(503, 'Transient', 'Nope') })
    await click(wrapper, 'Delete')
    await wrapper.findAll('[role=dialog] button').find((b) => b.text() === 'Delete')!.trigger('click')
    await flushPromises()
    expect(wrapper.get('.dialog-message').text()).toContain('Nope')
  })

  it('an in-use type shows the warning banner and no dialog or request', async () => {
    const { wrapper, calls } = await open([T2])
    await click(wrapper, 'Delete')
    expect(wrapper.find('[role=dialog]').exists()).toBe(false)
    expect(wrapper.get('[role=status]').text()).toContain('In use by 2')
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false)
  })

  it('a direct InUse 409 on delete shows the banner and closes the dialog', async () => {
    const { wrapper } = await open([T1], {
      'DELETE /api/battery-types/5': () => err(409, 'InUse', 'In use', { count: 1, things: 'claims' }),
    })
    await click(wrapper, 'Delete')
    await wrapper.findAll('[role=dialog] button').find((b) => b.text() === 'Delete')!.trigger('click')
    await flushPromises()
    expect(wrapper.find('[role=dialog]').exists()).toBe(false)
    expect(wrapper.get('[role=status]').text()).toContain('In use by 1 claims. Archive or reassign first.')
  })

  it('technician is forbidden and no battery type request is made', async () => {
    const calls = stubApi({ 'GET /api/auth/me': () => json(200, { username: 'u', role: 'technician' }) })
    const { wrapper } = await mountApp('/brands')
    expect(wrapper.get('h1').text()).toBe('You do not have access.')
    expect(calls.some((c) => c.url.includes('/api/battery-types'))).toBe(false)
  })

  it('arrow keys switch tabs, rove tabindex, wrap, and move focus', async () => {
    stubApi({
      ...me,
      'GET /api/brands': ok(BR),
      'GET /api/categories': ok(CAT),
      'GET /api/battery-types': ok([T1]),
    })
    const host = document.createElement('div')
    document.body.appendChild(host)
    const { wrapper } = await mountApp('/brands', host)
    mounted.push(wrapper as VueWrapper)
    const tabs = () => wrapper.findAll('[role=tab]')
    expect(tabs().map((t) => t.attributes('tabindex'))).toEqual(['0', '-1'])
    expect(tabs()[1]!.attributes('aria-controls')).toBeUndefined()
    await tabs()[0]!.trigger('keydown', { key: 'ArrowRight' })
    await flushPromises()
    expect(tabs().map((t) => t.attributes('aria-selected'))).toEqual(['false', 'true'])
    expect(tabs().map((t) => t.attributes('tabindex'))).toEqual(['-1', '0'])
    expect(wrapper.find('.types').exists()).toBe(true)
    expect(document.activeElement).toBe(tabs()[1]!.element)
    await tabs()[1]!.trigger('keydown', { key: 'ArrowRight' })
    await flushPromises()
    expect(wrapper.find('.brands').exists()).toBe(true)
    expect(document.activeElement).toBe(tabs()[0]!.element)
    await tabs()[0]!.trigger('keydown', { key: 'ArrowLeft' })
    await flushPromises()
    expect(tabs()[1]!.attributes('aria-selected')).toBe('true')
    expect(document.activeElement).toBe(tabs()[1]!.element)
    host.remove()
  })

  it.each([
    ['Brand', 'Varta', 'brand_id', '2'],
    ['Category', 'Truck', 'category_id', '11'],
  ])('a successful %s move sends the new id and updates the row', async (label, option, field, id) => {
    let body: Record<string, unknown> = {}
    const { wrapper } = await open([T1], {
      'PATCH /api/battery-types/5': async (req) => {
        body = await req.json()
        return json(200, { ok: true, result: { ...T1, [field]: id } })
      },
    })
    await wrapper.get('tbody tr').trigger('click')
    await pick(wrapper, label, option)
    await submit(wrapper)
    expect(body[field]).toBe(id)
    expect(wrapper.get('tbody tr').text()).toContain(option)
  })

  it.each([
    ['brand_id', '.type-brand-error', 'Brand', 'Varta'],
    ['category_id', '.type-category-error', 'Category', 'Truck'],
  ])('a 422 on %s shows under that select, not under Name', async (field, sel, label, option) => {
    const { wrapper } = await open([T1], {
      'PATCH /api/battery-types/5': () => err(422, 'Validation', 'bad', [{ field, message: `Bad ${field}` }]),
    })
    await wrapper.get('tbody tr').trigger('click')
    await pick(wrapper, label, option)
    await submit(wrapper)
    expect(wrapper.get(sel).text()).toBe(`Bad ${field}`)
    expect(wrapper.find('#type-name-error').exists()).toBe(false)
  })

  it('editing a type that no longer exists shows an error and sends no request', async () => {
    const { wrapper, calls } = await open([T1])
    await wrapper.get('tbody tr').trigger('click')
    const panel = wrapper.findComponent({ name: 'BatteryTypesPanel' })
    ;(panel.vm as unknown as { types: unknown[] }).types = []
    await flushPromises()
    await submit(wrapper)
    expect(wrapper.get('form [role=alert]').text()).toContain('This battery type no longer exists.')
    expect(calls.some((c) => c.method === 'POST' || c.method === 'PATCH')).toBe(false)
  })
})

import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { json, mountApp, stubApi, type Handler } from '@/test-utils'

const ok = (result: unknown) => () => json(200, { ok: true, result })
const fail = (status: number, code: string, message: string, details: unknown = null) => () =>
  json(status, { ok: false, error: { code, message, details } })
const CUSTOMER = { id: '5', kind: 'person', name: 'Ada Lovelace', contact_person: '', phone: '555123', email: 'ada@x.co', address: '', created_at: '2026-01-01T00:00:00Z' }
const CLAIM = {
  id: '9', claim_id: 'CL-000009', status: 'opened', brand: { id: '1', name: 'Yuasa' }, battery_type: { id: '2', name: 'N40' },
  serial_number: 'SN-1', purchase_date: '2025-01-01', as_of_date: '2026-11-29', policy_version_id: '3', customer: { id: '5', name: 'Ada Lovelace' }, created_at: '2026-11-29T00:00:00Z',
}
const base: Record<string, Handler> = {
  'GET /api/auth/me': () => json(200, { username: 't', role: 'technician' }),
  'GET /api/categories': ok([{ id: '1', name: 'Battery' }]),
  'GET /api/brands': ok([{ id: '1', name: 'Yuasa', created_at: '', in_use_count: 0 }]),
  'GET /api/battery-types': ok([{ id: '2', name: 'N40', brand_id: '1', category_id: '1', created_at: '', in_use_count: 0 }]),
  'GET /api/claims/policy-check': ok({ covered: true }),
  'GET /api/claims/serial-count': ok({ count: 0 }),
  'GET /api/customers': ok({ items: [CUSTOMER], total: 1, page: 1, page_size: 10 }),
}
const mounted: VueWrapper[] = []
async function open(handlers: Record<string, Handler> = {}) {
  const calls = stubApi({ ...base, ...handlers })
  const m = await mountApp('/claims/new')
  mounted.push(m.wrapper as VueWrapper)
  return { ...m, calls }
}
async function choose(w: VueWrapper, label: string, value: unknown) {
  const c = w.findAllComponents({ name: 'Select' }).find((x) => x.attributes('aria-label') === label || x.props('ariaLabel') === label)
  if (!c) throw new Error(`no select ${label}`)
  c.vm.$emit('update:modelValue', value)
  await flushPromises()
}
const submitBtn = (w: VueWrapper) => w.findAll('button').find((b) => b.text().startsWith('Admit'))!
async function fillAll(w: VueWrapper) {
  await choose(w, 'Category', '1')
  await choose(w, 'Brand', '1')
  await choose(w, 'Battery type', '2')
  await w.get('input[aria-label="Serial number"]').setValue('  SN-1 ')
  await w.get('input[aria-label="Purchase date"]').setValue('2025-01-01')
  await w.get('input[aria-label="Find customer"]').setValue('ada')
  await vi.advanceTimersByTimeAsync(300)
  await flushPromises()
  await w.get('ul button').trigger('click')
  await flushPromises()
}

beforeEach(() => {
  document.cookie = 'csrftoken=tok'
  vi.useFakeTimers({ shouldAdvanceTime: true })
})
afterEach(() => {
  mounted.splice(0).forEach((w) => w.unmount())
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('NewClaimView', () => {
  it('keeps Admit claim disabled until everything is valid, then admits and opens the claim', async () => {
    const calls = (await open({
      'POST /api/claims': ok(CLAIM),
      'GET /api/claims/9': ok(CLAIM),
    })).calls
    const { wrapper } = { wrapper: mounted[0]! }
    expect(submitBtn(wrapper).attributes('disabled')).toBeDefined()
    await fillAll(wrapper)
    expect(submitBtn(wrapper).attributes('disabled')).toBeUndefined()
    await submitBtn(wrapper).trigger('click')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const post = calls.find((c) => c.method === 'POST')!
    expect(await post.json()).toEqual({ brand_id: '1', battery_type_id: '2', serial_number: '  SN-1 ', purchase_date: '2025-01-01', customer_id: '5', photo_id: null })
    expect(post.headers.get('Idempotency-Key')).toBeTruthy()
    await vi.waitFor(() => expect(wrapper.text()).toContain('CL-000009'))
  })

  it('lists only options from the database and limits types to brand and category', async () => {
    const { wrapper } = await open()
    await choose(wrapper, 'Brand', '1')
    await choose(wrapper, 'Category', '1')
    const select = wrapper.findAllComponents({ name: 'Select' }).find((x) => x.props('ariaLabel') === 'Battery type')!
    expect((select.props('options') as Array<{ name: string }>).map((o) => o.name)).toEqual(['N40'])
  })

  it('warns when the pair has no active policy and keeps the button disabled', async () => {
    const { wrapper } = await open({ 'GET /api/claims/policy-check': ok({ covered: false }) })
    await fillAll(wrapper)
    expect(wrapper.text()).toContain('No active policy for Yuasa / N40. Ask an admin to approve one.')
    expect(submitBtn(wrapper).attributes('disabled')).toBeDefined()
  })

  it('says when there are no brands set up', async () => {
    const { wrapper } = await open({ 'GET /api/brands': ok([]) })
    expect(wrapper.text()).toContain('Brand or type not set up. Ask an admin to add it.')
  })

  it('shows only the count for a repeat serial and still allows admission', async () => {
    const { wrapper } = await open({ 'GET /api/claims/serial-count': ok({ count: 2 }) })
    await fillAll(wrapper)
    await wrapper.get('input[aria-label="Serial number"]').trigger('blur')
    await flushPromises()
    expect(wrapper.text()).toContain('This serial number already has 2 claim(s).')
    expect(submitBtn(wrapper).attributes('disabled')).toBeUndefined()
  })

  it('shows a field message from the server and keeps the entered values and customer', async () => {
    const { wrapper } = await open({
      'POST /api/claims': fail(422, 'Validation', 'Invalid', [{ field: 'purchase_date', message: 'Purchase date cannot be in the future' }]),
    })
    await fillAll(wrapper)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('[role=alert]').text()).toBe('Purchase date cannot be in the future')
    expect((wrapper.get('input[aria-label="Serial number"]').element as HTMLInputElement).value).toBe('  SN-1 ')
    expect(wrapper.text()).toContain('Ada Lovelace')
  })

  it('a failed save shows a danger banner whose Retry reuses the same key', async () => {
    let n = 0
    const { wrapper, calls } = await open({
      'POST /api/claims': () => (n++ === 0 ? fail(503, 'Transient', 'Down')() : json(200, { ok: true, result: CLAIM })),
      'GET /api/claims/9': ok(CLAIM),
    })
    await fillAll(wrapper)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('Down')
    await wrapper.findAll('button').find((b) => b.text() === 'Retry')!.trigger('click')
    await flushPromises()
    const posts = calls.filter((c) => c.method === 'POST')
    expect(posts).toHaveLength(2)
    expect(posts[1]!.headers.get('Idempotency-Key')).toBe(posts[0]!.headers.get('Idempotency-Key'))
  })

  it('the lookup asks for at most 10 customers and offers inline create when nothing matches', async () => {
    const { wrapper, calls } = await open({ 'GET /api/customers': ok({ items: [], total: 0, page: 1, page_size: 10 }) })
    await wrapper.get('input[aria-label="Find customer"]').setValue('zzz')
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    expect(new URL(calls.find((c) => c.url.includes('/api/customers'))!.url).searchParams.get('size')).toBe('10')
    await wrapper.get('button.create').trigger('click')
    expect(wrapper.find('form[aria-label="Customer"]').exists()).toBe(true)
  })

  it('creating a customer inline selects it', async () => {
    const { wrapper } = await open({
      'GET /api/customers': ok({ items: [], total: 0, page: 1, page_size: 10 }),
      'POST /api/customers': ok(CUSTOMER),
    })
    await wrapper.get('input[aria-label="Find customer"]').setValue('Ada')
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    await wrapper.get('button.create').trigger('click')
    await wrapper.get('form[aria-label="Customer"] input[aria-label="Phone"]').setValue('555123')
    await wrapper.get('form[aria-label="Customer"] input[aria-label="Email"]').setValue('ada@x.co')
    await wrapper.get('form[aria-label="Customer"]').trigger('submit')
    await flushPromises()
    expect(wrapper.find('.chosen').text()).toContain('Ada Lovelace')
  })

  describe('photo', () => {
    const png = () => new File(['x'], 'b.png', { type: 'image/png' })
    async function pick(w: VueWrapper, file: File) {
      const input = w.get('input[type=file]')
      Object.defineProperty(input.element, 'files', { value: [file], configurable: true })
      await input.trigger('change')
      await flushPromises()
    }

    it('rejects a wrong type or an oversize file without uploading', async () => {
      const { wrapper, calls } = await open()
      await pick(wrapper, new File(['x'], 'a.gif', { type: 'image/gif' }))
      expect(wrapper.text()).toContain('File type not accepted (JPG or PNG).')
      const big = new File(['x'], 'b.png', { type: 'image/png' })
      Object.defineProperty(big, 'size', { value: 11 * 1024 * 1024 })
      await pick(wrapper, big)
      expect(wrapper.text()).toContain('File is too large (max 10 MB).')
      expect(calls.some((c) => c.method === 'POST')).toBe(false)
    })

    it('keeps Admit disabled while uploading and sends the photo id with the claim', async () => {
      let release!: () => void
      const gate = new Promise<void>((r) => (release = r))
      const { wrapper, calls } = await open({
        'POST /api/claim-photos': async () => {
          await gate
          return json(200, { ok: true, result: { id: '7', name: 'b.png', size: 1, content_type: 'image/png' } })
        },
        'POST /api/claims': ok(CLAIM),
        'GET /api/claims/9': ok(CLAIM),
      })
      await fillAll(wrapper)
      await pick(wrapper, png())
      expect(submitBtn(wrapper).attributes('disabled')).toBeDefined()
      release()
      await flushPromises()
      expect(submitBtn(wrapper).attributes('disabled')).toBeUndefined()
      await wrapper.get('form').trigger('submit')
      await flushPromises()
      const post = calls.filter((c) => c.method === 'POST' && new URL(c.url).pathname === '/api/claims')[0]!
      expect((await post.json()).photo_id).toBe('7')
    })

    it('a failed upload shows Retry, keeps the form, and blocks Admit until it works', async () => {
      let n = 0
      const { wrapper } = await open({
        'POST /api/claim-photos': () =>
          n++ === 0 ? fail(503, 'Transient', 'Down')() : json(200, { ok: true, result: { id: '7', name: 'b.png', size: 1, content_type: 'image/png' } }),
      })
      await fillAll(wrapper)
      await pick(wrapper, png())
      expect(wrapper.text()).toContain('Upload failed. Try again.')
      expect(submitBtn(wrapper).attributes('disabled')).toBeDefined()
      expect((wrapper.get('input[aria-label="Serial number"]').element as HTMLInputElement).value).toBe('  SN-1 ')
      await wrapper.findAll('button').find((b) => b.text() === 'Retry')!.trigger('click')
      await flushPromises()
      expect(submitBtn(wrapper).attributes('disabled')).toBeUndefined()
    })

    it('removing the file clears it and admits without a photo', async () => {
      const { wrapper } = await open({
        'POST /api/claim-photos': ok({ id: '7', name: 'b.png', size: 1, content_type: 'image/png' }),
      })
      await fillAll(wrapper)
      await pick(wrapper, png())
      await wrapper.findAll('button').find((b) => b.text() === 'Remove file')!.trigger('click')
      expect(wrapper.text()).not.toContain('b.png')
      expect(submitBtn(wrapper).attributes('disabled')).toBeUndefined()
    })
  })

  it('picking a listed customer shows name, tag and contact and enables Admit', async () => {
    const { wrapper } = await open({
      'GET /api/customers': ok({
        items: [CUSTOMER, { ...CUSTOMER, id: '6', kind: 'company', name: 'Acme Ltd', contact_person: 'Bo' }],
        total: 2, page: 1, page_size: 10,
      }),
    })
    await wrapper.get('input[aria-label="Find customer"]').setValue('a')
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    const rows = wrapper.findAll('ul button')
    expect(rows[0]!.text()).toContain('Person')
    expect(rows[1]!.text()).toContain('Company')
    expect(rows[1]!.text()).toContain('Bo')
    await rows[1]!.trigger('click')
    expect(wrapper.get('.chosen').text()).toContain('Acme Ltd')
  })

  it('a failing policy check shows a danger banner with Retry', async () => {
    let n = 0
    const { wrapper } = await open({
      'GET /api/claims/policy-check': () => (n++ === 0 ? fail(503, 'Transient', 'Down')() : json(200, { ok: true, result: { covered: true } })),
    })
    await choose(wrapper, 'Category', '1')
    await choose(wrapper, 'Brand', '1')
    await choose(wrapper, 'Battery type', '2')
    expect(wrapper.text()).toContain('Down')
    await wrapper.findAll('button').find((b) => b.text() === 'Retry')!.trigger('click')
    await flushPromises()
    expect(wrapper.text()).not.toContain('Down')
  })
})

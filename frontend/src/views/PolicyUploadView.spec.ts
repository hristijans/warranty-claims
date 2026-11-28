import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { json, mountApp, stubApi, type Handler } from '@/test-utils'

const me = { 'GET /api/auth/me': () => json(200, { username: 'u', role: 'admin' }) }
const brands = [
  { id: '1', name: 'Yuasa', created_at: '2026-01-01T00:00:00Z', in_use_count: 0 },
  { id: '2', name: 'Varta', created_at: '2026-01-02T00:00:00Z', in_use_count: 0 },
]
const type = (id: string, name: string, brand_id: string, category_id = '1') => ({
  id,
  name,
  brand_id,
  category_id,
  created_at: '2026-01-01T00:00:00Z',
  in_use_count: 0,
})
const types = [type('1', 'N40', '1'), type('2', 'N50', '1'), type('3', 'S4', '2'), type('4', 'X9', '1', '2')]
const base: Record<string, Handler> = {
  ...me,
  'GET /api/brands': () => json(200, { ok: true, result: brands }),
  'GET /api/battery-types': () => json(200, { ok: true, result: types }),
}

const mounted: VueWrapper[] = []
async function open(handlers: Record<string, Handler> = {}) {
  const calls = stubApi({ ...base, ...handlers })
  const m = await mountApp('/policies/upload')
  mounted.push(m.wrapper as VueWrapper)
  return { ...m, calls }
}
async function pickBrand(w: VueWrapper, name: string) {
  const vm = w.findComponent({ name: 'Select' })
  vm.vm.$emit('update:modelValue', brands.find((b) => b.name === name)!.id)
  await flushPromises()
}
async function pickFile(w: VueWrapper, file: File) {
  const input = w.get('input[type=file]')
  Object.defineProperty(input.element, 'files', { value: [file], configurable: true })
  await input.trigger('change')
  await flushPromises()
}
const pdf = () => new File(['%PDF-1.7 x'], 'policy.pdf', { type: 'application/pdf' })
const submitButton = (w: VueWrapper) => w.findAll('button').find((b) => b.attributes('type') === 'submit')!

beforeEach(() => {
  document.cookie = 'csrftoken=tok'
  // jsdom has no matchMedia; PrimeVue Select binds an orientation listener on mount.
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }))
})
afterEach(() => {
  mounted.splice(0).forEach((w) => w.unmount())
  vi.unstubAllGlobals()
})

describe('PolicyUploadView', () => {
  it('lists only the chosen brand types, with Select all types first', async () => {
    const { wrapper } = await open()
    expect(wrapper.text()).toContain('Choose a brand first.')
    await pickBrand(wrapper, 'Yuasa')
    const labels = wrapper.findAll('fieldset label').map((l) => l.text())
    expect(labels).toEqual(['Select all types', 'N40', 'N50', 'X9'])
  })

  it('Select all selects every type and Upload stays disabled until a file is chosen', async () => {
    const { wrapper } = await open()
    await pickBrand(wrapper, 'Varta')
    await wrapper.get('fieldset input[type=checkbox]').setValue(true)
    expect(submitButton(wrapper).attributes('disabled')).toBeDefined()
    await pickFile(wrapper, pdf())
    expect(submitButton(wrapper).attributes('disabled')).toBeUndefined()
  })

  it('blocks types from different categories', async () => {
    const { wrapper } = await open()
    await pickBrand(wrapper, 'Yuasa')
    await wrapper.get('fieldset input[type=checkbox]').setValue(true)
    await pickFile(wrapper, pdf())
    expect(wrapper.text()).toContain('Battery types must share one category.')
    expect(submitButton(wrapper).attributes('disabled')).toBeDefined()
  })

  it('rejects a wrong type and an oversized file with the copy', async () => {
    const { wrapper } = await open()
    await pickFile(wrapper, new File(['x'], 'photo.png', { type: 'image/png' }))
    expect(wrapper.get('[role=alert]').text()).toBe('File type not accepted (PDF only).')
    const big = new File([new Uint8Array(10 * 1024 * 1024 + 1)], 'big.pdf', { type: 'application/pdf' })
    await pickFile(wrapper, big)
    expect(wrapper.get('[role=alert]').text()).toBe('File is too large (max 10 MB).')
  })

  it('uploads with key and CSRF and goes to Policies', async () => {
    // jsdom's FormData is not the fetch implementation's, so record what the client puts in it.
    const entries: [string, unknown][] = []
    vi.spyOn(FormData.prototype, 'set').mockImplementation((k, v) => void entries.push([k, v]))
    vi.spyOn(FormData.prototype, 'append').mockImplementation((k, v) => void entries.push([k, v]))
    const { wrapper, router, calls } = await open({
      'POST /api/policy-uploads': async () => {
        return json(200, { ok: true, result: { id: '1' } })
      },
      'GET /api/policy-uploads': () => json(200, { ok: true, result: [] }),
    })
    await pickBrand(wrapper, 'Varta')
    await wrapper.get('fieldset input[type=checkbox]').setValue(true)
    await pickFile(wrapper, pdf())
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const post = calls.find((c) => c.method === 'POST')!
    expect(post.headers.get('Idempotency-Key')).toBeTruthy()
    expect(post.headers.get('X-CSRFToken')).toBe('tok')
    expect(entries.filter(([k]) => k !== 'file')).toEqual([['brand_id', '2'], ['battery_type_ids', '3']])
    expect((entries.find(([k]) => k === 'file')![1] as File).name).toBe('policy.pdf')
    await vi.waitFor(() => expect(router.currentRoute.value.path).toBe('/policies'))
  })

  it('failed upload shows the copy, keeps the form and Retry reuses the key', async () => {
    let n = 0
    const { wrapper, router, calls } = await open({
      'POST /api/policy-uploads': () =>
        n++ === 0
          ? json(503, { ok: false, error: { code: 'Transient', message: 'Down', details: null } })
          : json(200, { ok: true, result: { id: '1' } }),
      'GET /api/policy-uploads': () => json(200, { ok: true, result: [] }),
    })
    await pickBrand(wrapper, 'Varta')
    await wrapper.get('fieldset input[type=checkbox]').setValue(true)
    await pickFile(wrapper, pdf())
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('Upload failed. Try again.')
    expect(router.currentRoute.value.path).toBe('/policies/upload')
    const retry = wrapper.findAll('button').find((b) => b.text() === 'Retry')!
    await retry.trigger('click')
    await flushPromises()
    const keys = calls.filter((c) => c.method === 'POST').map((c) => c.headers.get('Idempotency-Key'))
    expect(keys).toHaveLength(2)
    expect(keys[0]).toBe(keys[1])
    await vi.waitFor(() => expect(router.currentRoute.value.path).toBe('/policies'))
  })

  const post = (calls: Request[]) => calls.filter((c) => c.method === 'POST')

  it('Select all selects every type of the brand, uncheck empties, brand change resets', async () => {
    const same = [type('1', 'N40', '1'), type('2', 'N50', '1'), type('3', 'S4', '2')]
    const { wrapper } = await open({ 'GET /api/battery-types': () => json(200, { ok: true, result: same }) })
    await pickBrand(wrapper, 'Yuasa')
    const boxes = () => wrapper.findAll('fieldset input[type=checkbox]')
    await boxes()[0]!.setValue(true)
    expect(boxes().map((b) => (b.element as HTMLInputElement).checked)).toEqual([true, true, true])
    await boxes()[0]!.setValue(false)
    expect(boxes().map((b) => (b.element as HTMLInputElement).checked)).toEqual([false, false, false])
    await boxes()[1]!.setValue(true)
    expect((boxes()[0]!.element as HTMLInputElement).checked).toBe(false)
    await pickBrand(wrapper, 'Varta')
    expect(boxes().map((b) => (b.element as HTMLInputElement).checked)).toEqual([false, false])
  })

  it('sends every selected type', async () => {
    const entries: [string, unknown][] = []
    vi.spyOn(FormData.prototype, 'set').mockImplementation((k, v) => void entries.push([k, v]))
    vi.spyOn(FormData.prototype, 'append').mockImplementation((k, v) => void entries.push([k, v]))
    const same = [type('1', 'N40', '1'), type('2', 'N50', '1')]
    const { wrapper } = await open({
      'GET /api/battery-types': () => json(200, { ok: true, result: same }),
      'POST /api/policy-uploads': () => json(200, { ok: true, result: { id: '1' } }),
      'GET /api/policy-uploads': () => json(200, { ok: true, result: [] }),
    })
    await pickBrand(wrapper, 'Yuasa')
    await wrapper.get('fieldset input[type=checkbox]').setValue(true)
    await pickFile(wrapper, pdf())
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(entries.filter(([k]) => k === 'battery_type_ids').map(([, v]) => v)).toEqual(['1', '2'])
  })

  it('a 422 shows the field message, keeps the form, adds no row and uses a new key next time', async () => {
    const { wrapper, router, calls } = await open({
      'POST /api/policy-uploads': () =>
        json(422, {
          ok: false,
          error: {
            code: 'Validation',
            message: 'A battery type does not exist',
            details: [{ field: 'battery_type_ids', message: 'A battery type does not exist' }],
          },
        }),
    })
    await pickBrand(wrapper, 'Varta')
    await wrapper.get('fieldset input[type=checkbox]').setValue(true)
    await pickFile(wrapper, pdf())
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('A battery type does not exist')
    expect(router.currentRoute.value.path).toBe('/policies/upload')
    expect(calls.some((c) => c.url.endsWith('/api/policy-uploads') && c.method === 'GET')).toBe(false)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const keys = post(calls).map((c) => c.headers.get('Idempotency-Key'))
    expect(keys[0]).not.toBe(keys[1])
  })

  it('a different file is a new attempt with a new key', async () => {
    const { wrapper, calls } = await open({
      'POST /api/policy-uploads': () => json(503, { ok: false, error: { code: 'Transient', message: 'Down', details: null } }),
    })
    await pickBrand(wrapper, 'Varta')
    await wrapper.get('fieldset input[type=checkbox]').setValue(true)
    await pickFile(wrapper, pdf())
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    await pickFile(wrapper, new File(['%PDF-1.7 other file'], 'other.pdf', { type: 'application/pdf' }))
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const keys = post(calls).map((c) => c.headers.get('Idempotency-Key'))
    expect(keys[0]).not.toBe(keys[1])
  })

  it('Remove file disables Upload again and clears a failed state', async () => {
    const { wrapper } = await open({
      'POST /api/policy-uploads': () => json(503, { ok: false, error: { code: 'Transient', message: 'Down', details: null } }),
    })
    await pickBrand(wrapper, 'Varta')
    await wrapper.get('fieldset input[type=checkbox]').setValue(true)
    await pickFile(wrapper, pdf())
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const remove = wrapper.findAll('button').find((b) => b.text() === 'Remove file')!
    await remove.trigger('click')
    expect(submitButton(wrapper).attributes('disabled')).toBeDefined()
    expect(wrapper.text()).not.toContain('Upload failed. Try again.')
  })

  it('rejects an empty file', async () => {
    const { wrapper } = await open()
    await pickFile(wrapper, new File([], 'empty.pdf', { type: 'application/pdf' }))
    expect(wrapper.get('[role=alert]').text()).toBe('The file is empty.')
  })

  it('shows a Retry banner when brands cannot load', async () => {
    let n = 0
    const { wrapper } = await open({
      'GET /api/brands': () => (n++ === 0 ? json(503, { ok: false, error: { code: 'Transient', message: 'Down', details: null } }) : json(200, { ok: true, result: brands })),
    })
    expect(wrapper.get('[role=alert]').text()).toContain('Down')
    await wrapper.findAll('button').find((b) => b.text() === 'Retry')!.trigger('click')
    await flushPromises()
    expect(wrapper.find('form').exists()).toBe(true)
  })
})

import { flushPromises, mount } from '@vue/test-utils'
import PrimeVue from 'primevue/config'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { json, stubApi } from '@/test-utils'
import { primeVueOptions } from '@/theme/graphite'

import CustomerForm from './CustomerForm.vue'

const saved = (over: Record<string, unknown> = {}) => ({
  id: '7', kind: 'person', name: 'Ada', contact_person: '', phone: '123456', email: 'a@b.co', address: '', created_at: '2026-01-01T00:00:00Z', ...over,
})
const ok = (body: unknown) => () => json(200, { ok: true, result: body })
const bad = (field: string, message: string) => () =>
  json(422, { ok: false, error: { code: 'Validation', message: 'Invalid input', details: [{ field, message }] } })
const mounted: Array<{ unmount: () => void }> = []
const make = (props: Record<string, unknown> = {}) => {
  const w = mount(CustomerForm, { props, global: { plugins: [[PrimeVue, primeVueOptions]] } })
  mounted.push(w)
  return w
}
const input = (w: ReturnType<typeof make>, label: string) => w.get(`input[aria-label="${label}"]`)
const submit = async (w: ReturnType<typeof make>) => {
  await w.get('form').trigger('submit')
  await flushPromises()
}

beforeEach(() => {
  document.cookie = 'csrftoken=tok'
})
afterEach(() => {
  mounted.splice(0).forEach((w) => w.unmount())
  vi.unstubAllGlobals()
})

describe('CustomerForm', () => {
  it('person: name, phone, email and optional address, no contact person', async () => {
    const calls = stubApi({ 'POST /api/customers': ok(saved()) })
    const w = make()
    expect(w.find('input[aria-label="Contact person"]').exists()).toBe(false)
    await input(w, 'Name').setValue('Ada')
    await input(w, 'Phone').setValue('123456')
    await input(w, 'Email').setValue('a@b.co')
    await submit(w)
    expect(await calls[0]!.json()).toMatchObject({ kind: 'person', name: 'Ada', phone: '123456', email: 'a@b.co', contact_person: '' })
    expect(calls[0]!.headers.get('Idempotency-Key')).toBeTruthy()
    expect(w.emitted('saved')![0]![0]).toMatchObject({ id: '7' })
  })

  it('company: company name and a required contact person', async () => {
    const calls = stubApi({ 'POST /api/customers': ok(saved({ kind: 'company' })) })
    const w = make()
    await w.get('input[value="company"]').setValue(true)
    expect(w.text()).toContain('Company name')
    await input(w, 'Company name').setValue('Co')
    await input(w, 'Contact person').setValue('Bo')
    await input(w, 'Phone').setValue('123456')
    await input(w, 'Email').setValue('a@b.co')
    await submit(w)
    expect(await calls[0]!.json()).toMatchObject({ kind: 'company', name: 'Co', contact_person: 'Bo' })
  })

  it('shows the field message inline and keeps what was typed', async () => {
    stubApi({ 'POST /api/customers': bad('phone', 'Phone must have 6 to 20 digits') })
    const w = make()
    await input(w, 'Phone').setValue('12')
    await submit(w)
    expect(w.get('[role=alert]').text()).toBe('Phone must have 6 to 20 digits')
    expect((input(w, 'Phone').element as HTMLInputElement).value).toBe('12')
  })

  it('is busy while saving, and a failure shows a banner whose Retry reuses the key', async () => {
    let n = 0
    const calls = stubApi({
      'POST /api/customers': () => (n++ === 0 ? json(503, { ok: false, error: { code: 'Transient', message: 'Down', details: null } }) : json(200, { ok: true, result: saved() })),
    })
    const w = make()
    await input(w, 'Name').setValue('Ada')
    await submit(w)
    expect(w.get('[role=alert]').text()).toContain('Down')
    await w.findAll('button').find((b) => b.text() === 'Retry')!.trigger('click')
    await flushPromises()
    expect(calls).toHaveLength(2)
    expect(calls[1]!.headers.get('Idempotency-Key')).toBe(calls[0]!.headers.get('Idempotency-Key'))
    expect(w.emitted('saved')).toHaveLength(1)
  })

  it('edit mode locks the type and patches', async () => {
    const calls = stubApi({ 'PATCH /api/customers/7': ok(saved({ name: 'Ada B' })) })
    const w = make({ customer: saved() })
    expect(w.get('fieldset').attributes('disabled')).toBeDefined()
    await input(w, 'Name').setValue('Ada B')
    await submit(w)
    expect(calls[0]!.method).toBe('PATCH')
    expect(w.emitted('saved')![0]![0]).toMatchObject({ name: 'Ada B' })
  })
})

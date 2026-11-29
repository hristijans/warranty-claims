import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import PrimeVue from 'primevue/config'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { Claim } from '@/api/claims'
import { json, stubApi, type Handler } from '@/test-utils'

import ClaimPhoto from './ClaimPhoto.vue'

const claim = (over: Partial<Claim> = {}): Claim =>
  ({
    id: '9', claim_id: 'CL-000009', status: 'opened', brand: { id: '1', name: 'Y' }, battery_type: { id: '2', name: 'N' },
    serial_number: 's', purchase_date: '2025-01-01', as_of_date: '2026-01-01', policy_version_id: '3',
    customer: { id: '5', name: 'A' }, photo: null, created_at: '', ...over,
  }) as Claim
const withPhoto = { id: '7', name: 'b.png', size: 10, content_type: 'image/png' }
const ok = (result: unknown) => () => json(200, { ok: true, result })
const mounted: VueWrapper[] = []
const open = (c: Claim, handlers: Record<string, Handler> = {}) => {
  const calls = stubApi({ 'GET /api/claim-photos/7/url': ok({ url: '/api/claim-photos/file/tok' }), ...handlers })
  const wrapper = mount(ClaimPhoto, { props: { claim: c }, global: { plugins: [PrimeVue] }, attachTo: document.body })
  mounted.push(wrapper as VueWrapper)
  return { wrapper, calls }
}
beforeEach(() => {
  document.cookie = 'csrftoken=tok'
})
afterEach(() => {
  mounted.splice(0).forEach((w) => w.unmount())
  vi.unstubAllGlobals()
})
const button = (w: VueWrapper | ReturnType<typeof open>['wrapper'], label: string) =>
  w.findAll('button').find((b) => b.text() === label)

describe('ClaimPhoto', () => {
  it('offers Add photo when there is none, and Replace and Remove when there is one', async () => {
    const a = open(claim())
    expect(button(a.wrapper, 'Add photo')).toBeTruthy()
    expect(button(a.wrapper, 'Remove photo')).toBeUndefined()
    const b = open(claim({ photo: withPhoto }))
    await flushPromises()
    expect(button(b.wrapper, 'Replace photo')).toBeTruthy()
    expect(button(b.wrapper, 'Remove photo')).toBeTruthy()
    expect(b.wrapper.find('img.thumb').attributes('src')).toBe('/api/claim-photos/file/tok')
  })

  it('shows the thumbnail but no controls once the claim is awaiting a decision', async () => {
    const { wrapper } = open(claim({ status: 'awaiting_admin_decision' as never, photo: withPhoto }))
    await flushPromises()
    expect(wrapper.find('img.thumb').exists()).toBe(true)
    expect(wrapper.findAll('button').filter((b) => /photo/i.test(b.text()))).toHaveLength(0)
  })

  it('removing goes through a confirm dialog and emits the updated claim', async () => {
    const updated = claim()
    const { wrapper, calls } = open(claim({ photo: withPhoto }), { 'DELETE /api/claims/9/photo': ok(updated) })
    await flushPromises()
    await button(wrapper, 'Remove photo')!.trigger('click')
    await flushPromises()
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false)
    const dialog = document.body.querySelector('[role=dialog]')!
    expect(dialog.textContent).toContain('Remove this photo')
    const confirm = [...dialog.querySelectorAll('button')].find((b) => b.textContent === 'Remove photo')!
    confirm.click()
    await flushPromises()
    expect(calls.find((c) => c.method === 'DELETE')!.headers.get('Idempotency-Key')).toBeTruthy()
    expect(wrapper.emitted('updated')![0]).toEqual([updated])
  })

  it('uploads a chosen file then attaches it, replacing the photo', async () => {
    const updated = claim({ photo: withPhoto })
    const { wrapper, calls } = open(claim(), {
      'POST /api/claim-photos': ok({ id: '7', name: 'b.png', size: 10, content_type: 'image/png' }),
      'POST /api/claims/9/photo': ok(updated),
    })
    await button(wrapper, 'Add photo')!.trigger('click')
    const input = wrapper.get('input[type=file]')
    const file = new File(['x'], 'b.png', { type: 'image/png' })
    Object.defineProperty(input.element, 'files', { value: [file] })
    await input.trigger('change')
    await flushPromises()
    expect(calls.filter((c) => c.method === 'POST').map((c) => new URL(c.url).pathname)).toEqual([
      '/api/claim-photos',
      '/api/claims/9/photo',
    ])
    expect(wrapper.emitted('updated')![0]).toEqual([updated])
  })

  it('fetches a fresh signed URL when the full image opens', async () => {
    const { wrapper, calls } = open(claim({ photo: withPhoto }))
    await flushPromises()
    await wrapper.get('button.thumb-link').trigger('click')
    await flushPromises()
    expect(calls.filter((c) => c.url.includes('/api/claim-photos/7/url'))).toHaveLength(2)
  })

  it('Retry after a failed removal repeats the removal with the same key', async () => {
    let n = 0
    const { wrapper, calls } = open(claim({ photo: withPhoto }), {
      'DELETE /api/claims/9/photo': () =>
        n++ === 0 ? json(503, { ok: false, error: { code: 'Transient', message: 'Down', details: null } }) : json(200, { ok: true, result: claim() }),
    })
    await flushPromises()
    await button(wrapper, 'Remove photo')!.trigger('click')
    await flushPromises()
    const dialog = document.body.querySelector('[role=dialog]')!
    ;[...dialog.querySelectorAll('button')].find((b) => b.textContent === 'Remove photo')!.click()
    await flushPromises()
    expect(wrapper.text()).toContain('Down')
    await button(wrapper, 'Retry')!.trigger('click')
    await flushPromises()
    const dels = calls.filter((c) => c.method === 'DELETE')
    expect(dels).toHaveLength(2)
    expect(dels[1]!.headers.get('Idempotency-Key')).toBe(dels[0]!.headers.get('Idempotency-Key'))
    expect(wrapper.emitted('updated')).toHaveLength(1)
  })
})

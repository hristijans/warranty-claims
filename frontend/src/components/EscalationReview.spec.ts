import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { json, mountApp, stubApi, type Handler } from '@/test-utils'

const CLAIM = {
  id: '9', claim_id: 'CL-000009', status: 'awaiting_admin_decision', outcome: 'awaiting_review', brand: { id: '1', name: 'Yuasa' },
  battery_type: { id: '2', name: 'N40' }, serial_number: 'SN-1', purchase_date: '2025-01-01', as_of_date: '2026-11-29',
  policy_version_id: '3', customer: { id: '5', name: 'Ada Lovelace' }, photo: null, created_at: '',
}
const REVIEW = {
  claim: CLAIM,
  customer: { id: '5', name: 'Ada Lovelace', contact_person: '', phone: '123', email: 'ada@example.com', address: '' },
  technician: 'tess', waiting_since: '2026-12-18T10:00:00Z', reason: 'gap',
  sentence: 'Voltage of <b>13.0</b> falls between two policy ranges.',
  facts: [{ id: 'volts', name: 'Voltage', answer: '13.0' }],
  rules: [{ id: 'r1', outcome: 'reject', clause: { id: 'c1', label: 'C3', page: 2, text: 'Wear is excluded.' } }],
  answers: [],
}
const mounted: VueWrapper[] = []
let calls: Request[] = []
const stale = () => json(409, { ok: false, error: { code: 'StaleClaimState', message: 'This claim has changed.', details: null } })

async function open(extra: Record<string, Handler> = {}) {
  calls = stubApi({
    'GET /api/auth/me': () => json(200, { username: 'a', role: 'admin' }),
    'GET /api/claims/9': () => json(200, { ok: true, result: CLAIM }),
    'GET /api/claims/9/inspections': () => json(200, { ok: true, result: { items: [] } }),
    'GET /api/claims/9/escalation': () => json(200, { ok: true, result: REVIEW }),
    'GET /api/notifications/unread': () => json(200, { ok: true, result: { unread: 0 } }),
    'GET /api/claims/awaiting-review': () => json(200, { ok: true, result: { items: [], total: 0, page: 1, page_size: 25 } }),
    ...extra,
  })
  const m = await mountApp('/claims/9')
  mounted.push(m.wrapper as VueWrapper)
  await flushPromises()
  return m
}
const button = (w: VueWrapper, label: string) => w.findAll('button').find((b) => b.text() === label)!

beforeEach(() => {
  document.cookie = 'csrftoken=tok'
})
afterEach(() => {
  mounted.splice(0).forEach((w) => w.unmount())
  vi.unstubAllGlobals()
})

describe('EscalationReview', () => {
  it('explains why it escalated as escaped text and quotes the cited clause', async () => {
    const { wrapper } = await open()
    const why = wrapper.get('[aria-label="Why it escalated"]')
    expect(why.text()).toContain('Voltage of <b>13.0</b> falls between two policy ranges.')
    expect(why.find('b').exists()).toBe(false)
    expect(why.text()).toContain('C3: "Wear is excluded."')
    expect(why.get('a').attributes('href')).toBe('/claims/9/policy?clause=C3')
    expect(wrapper.text()).toContain('ada@example.com')
  })

  it('has three unselected options and Decide is disabled until one is chosen', async () => {
    const { wrapper } = await open()
    const radios = wrapper.findAll('input[type=radio]')
    expect(radios).toHaveLength(3)
    expect(radios.some((r) => (r.element as HTMLInputElement).checked)).toBe(false)
    expect(button(wrapper, 'Decide').attributes('disabled')).toBeDefined()
    expect(wrapper.text()).toContain('Optional')
    await radios[1]!.setValue(true)
    expect(button(wrapper, 'Decide').attributes('disabled')).toBeUndefined()
    expect(wrapper.text()).not.toContain('Send back')
  })

  it('confirms with Cancel focused, then decides and returns to the queue', async () => {
    const m = await open({
      'POST /api/claims/9/decide': () => json(200, { ok: true, result: { ...CLAIM, status: 'decided' } }),
    })
    const w = m.wrapper as VueWrapper
    await w.findAll('input[type=radio]')[2]!.setValue(true)
    await w.get('textarea').setValue('Out of scope')
    await button(w, 'Decide').trigger('click')
    await flushPromises()
    const dialog = w.get('[role=dialog]')
    expect(dialog.text()).toContain('Decide Reject for claim CL-000009')
    expect(dialog.text()).toContain('final')
    await dialog.findAll('button')[1]!.trigger('click')
    await flushPromises()
    const post = calls.find((c) => c.method === 'POST')!
    expect(await post.clone().json()).toEqual({ outcome: 'reject', reason: 'Out of scope' })
    expect(post.headers.get('Idempotency-Key')).toBeTruthy()
    await vi.waitFor(() => expect(m.router.currentRoute.value.path).toBe('/review'))
  })

  it('shows the stale banner and disables the panel when another admin decided first', async () => {
    const m = await open({ 'POST /api/claims/9/decide': stale })
    const w = m.wrapper as VueWrapper
    await w.findAll('input[type=radio]')[0]!.setValue(true)
    await button(w, 'Decide').trigger('click')
    await flushPromises()
    await w.get('[role=dialog]').findAll('button')[1]!.trigger('click')
    await flushPromises()
    expect(w.text()).toContain('This claim has changed.')
    expect(button(w, 'Refresh')).toBeTruthy()
    expect(w.get('fieldset').attributes('disabled')).toBeDefined()
  })

  it('shows the banner when the review data reports the claim has changed', async () => {
    const { wrapper } = await open({ 'GET /api/claims/9/escalation': stale })
    expect(wrapper.text()).toContain('This claim has changed.')
    expect(wrapper.get('fieldset').attributes('disabled')).toBeDefined()
  })
})

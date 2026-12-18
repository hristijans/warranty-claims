import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { json, mountApp, stubApi, type Handler } from '@/test-utils'

const row = (n: number, status = 'opened', outcome: string | null = null) => ({
  id: String(n), claim_id: `CL-00000${n}`, status, brand: { id: '1', name: 'Yuasa' }, battery_type: { id: '2', name: 'N40' },
  serial_number: `SN-${n}`, customer: { id: '5', name: 'Ada Lovelace' }, technician: { id: '3', name: 'tess' }, outcome, created_at: '',
})
const page = (items: unknown[]) => () => json(200, { ok: true, result: { items, total: items.length, page: 1, page_size: 25 } })
const mounted: VueWrapper[] = []
async function open(role: string, handlers: Record<string, Handler> = {}) {
  const calls = stubApi({ 'GET /api/auth/me': () => json(200, { username: 'a', role }), ...handlers })
  const m = await mountApp('/all-claims')
  mounted.push(m.wrapper as VueWrapper)
  await flushPromises()
  return { ...m, calls }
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

describe('AllClaimsView', () => {
  it('lists every claim with technician, outcome and status, and no New claim or Delete', async () => {
    const { wrapper } = await open('admin', { 'GET /api/claims/all': page([row(2, 'decided', 'repair'), row(1)]) })
    expect(wrapper.get('h1').text()).toBe('All claims')
    expect(wrapper.findAll('th').map((h) => h.text())).toEqual(['Claim ID', 'Battery', 'Customer', 'Technician', 'Outcome', 'Status'])
    expect(wrapper.findAll('tbody tr')[0]!.text()).toContain('tess')
    expect(wrapper.findAll('tbody tr')[0]!.get('.outcome-badge').text()).toBe('Repair')
    expect(wrapper.findAll('button').some((b) => b.text() === 'New claim' || b.text() === 'Delete')).toBe(false)
    expect(wrapper.text()).toContain('2 claims')
  })

  it('shows "No claims yet." without an action', async () => {
    const { wrapper } = await open('admin', { 'GET /api/claims/all': page([]) })
    expect(wrapper.text()).toContain('No claims yet.')
    expect(wrapper.findAll('button').some((b) => b.text() === 'New claim')).toBe(false)
  })

  it('searches on the backend', async () => {
    const { wrapper, calls } = await open('admin', { 'GET /api/claims/all': page([row(1)]) })
    await wrapper.get('input[aria-label="Search claims"]').setValue('tess')
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    const last = new URL(calls.filter((c) => c.url.includes('/api/claims/all')).at(-1)!.url)
    expect(last.searchParams.get('q')).toBe('tess')
  })

  it('a technician is sent to the forbidden screen and never calls the endpoint', async () => {
    const { wrapper, calls } = await open('technician')
    expect(wrapper.text()).toContain('You do not have access.')
    expect(calls.some((c) => c.url.includes('/api/claims/all'))).toBe(false)
  })
})

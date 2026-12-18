import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { json, mountApp, stubApi, type Handler } from '@/test-utils'

const row = (n: number) => ({
  id: String(n), claim_id: `CL-00000${n}`, status: 'awaiting_admin_decision', brand: { id: '1', name: 'Yuasa' },
  battery_type: { id: '2', name: 'N40' }, serial_number: `SN-${n}`, customer: { id: '5', name: 'Ada Lovelace' },
  technician: { id: '3', name: 'tess' }, outcome: 'awaiting_review', waiting_since: new Date(Date.now() - 3 * 3600_000).toISOString(), created_at: '',
})
const page = (items: unknown[]) => () => json(200, { ok: true, result: { items, total: items.length, page: 1, page_size: 25 } })
const mounted: VueWrapper[] = []
async function open(role: string, handlers: Record<string, Handler> = {}) {
  const calls = stubApi({
    'GET /api/auth/me': () => json(200, { username: 'a', role }),
    'GET /api/notifications/unread': () => json(200, { ok: true, result: { unread: 0 } }),
    ...handlers,
  })
  const m = await mountApp('/review')
  mounted.push(m.wrapper as VueWrapper)
  await flushPromises()
  return { ...m, calls }
}
beforeEach(() => {
  document.cookie = 'csrftoken=tok'
})
afterEach(() => {
  mounted.splice(0).forEach((w) => w.unmount())
  vi.unstubAllGlobals()
})

describe('ReviewQueueView', () => {
  it('lists waiting claims with a count and relative waiting time, and opens one on click', async () => {
    const { wrapper, router } = await open('admin', { 'GET /api/claims/awaiting-review': page([row(2), row(1)]) })
    expect(wrapper.get('h1').text()).toBe('Awaiting review')
    expect(wrapper.text()).toContain('2 claims')
    expect(wrapper.findAll('th').map((h) => h.text())).toEqual(['Claim ID', 'Battery', 'Customer', 'Technician', 'Waiting since'])
    expect(wrapper.findAll('tbody tr')[0]!.text()).toContain('3 h ago')
    await wrapper.findAll('tbody tr')[0]!.trigger('click')
    await vi.waitFor(() => expect(router.currentRoute.value.path).toBe('/claims/2'))
  })

  it('shows "Nothing awaiting review." with no action when empty', async () => {
    const { wrapper } = await open('admin', { 'GET /api/claims/awaiting-review': page([]) })
    expect(wrapper.text()).toContain('Nothing awaiting review.')
    expect(wrapper.findAll('main button')).toHaveLength(0)
  })

  it('is in the Admin nav; a technician has no item and gets no access', async () => {
    const admin = await open('admin', { 'GET /api/claims/awaiting-review': page([]) })
    expect(admin.wrapper.findAll('.nav-item').some((n) => n.text() === 'Awaiting review')).toBe(true)
    const tech = await open('technician')
    expect(tech.wrapper.text()).toContain('You do not have access.')
    expect(tech.wrapper.findAll('.nav-item').some((n) => n.text() === 'Awaiting review')).toBe(false)
    expect(tech.calls.some((c) => c.url.includes('awaiting-review'))).toBe(false)
  })
})

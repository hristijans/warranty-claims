import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { json, mountApp, stubApi, type Handler } from '@/test-utils'

const row = (n: number, status = 'opened', outcome: string | null = null) => ({
  id: String(n), claim_id: `CL-00000${n}`, status, brand: { id: '1', name: 'Yuasa' }, battery_type: { id: '2', name: 'N40' },
  serial_number: `SN-${n}`, customer: { id: '5', name: 'Ada Lovelace' }, technician: { id: '3', name: 'tess' }, outcome, created_at: '',
})
const page = (items: unknown[], total = items.length) => () => json(200, { ok: true, result: { items, total, page: 1, page_size: 25 } })
const mounted: VueWrapper[] = []
async function open(handlers: Record<string, Handler>) {
  const calls = stubApi({ 'GET /api/auth/me': () => json(200, { username: 't', role: 'technician' }), ...handlers })
  const m = await mountApp('/claims')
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

describe('MyClaimsView', () => {
  it('lists claims with mono id, battery, customer, status badge and an Outcome badge beside it', async () => {
    const { wrapper } = await open({ 'GET /api/claims': page([row(2), row(1)]) })
    expect(wrapper.get('h1').text()).toBe('My claims')
    const headers = wrapper.findAll('th').map((h) => h.text())
    expect(headers).toEqual(['Claim ID', 'Battery', 'Customer', 'Outcome', 'Status', ''])
    const first = wrapper.findAll('tbody tr')[0]!
    expect(first.text()).toContain('CL-000002')
    expect(first.text()).toContain('Yuasa N40')
    expect(first.text()).toContain('In progress')
    expect(wrapper.text()).toContain('2 claims')
  })

  it('shows the empty state, and "No claims match." for a search', async () => {
    const { wrapper } = await open({ 'GET /api/claims': page([]) })
    expect(wrapper.text()).toContain('No claims yet.')
    expect(wrapper.findAll('button').some((b) => b.text() === 'New claim')).toBe(true)
    await wrapper.get('input[aria-label="Search claims"]').setValue('zzz')
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    expect(wrapper.text()).toContain('No claims match.')
  })

  it('searches on the backend and starts from page one', async () => {
    const { wrapper, calls } = await open({ 'GET /api/claims': page([row(1)]) })
    await wrapper.get('input[aria-label="Search claims"]').setValue('SN-1')
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    const last = new URL(calls.filter((c) => c.url.includes('/api/claims')).at(-1)!.url)
    expect(last.searchParams.get('q')).toBe('SN-1')
    expect(last.searchParams.get('page')).toBe('1')
  })

  it('deletes through a confirm dialog with Cancel focused, then refreshes', async () => {
    let listed = 0
    const { wrapper, calls } = await open({
      'GET /api/claims': () => json(200, { ok: true, result: { items: listed++ === 0 ? [row(1)] : [], total: listed === 1 ? 1 : 0, page: 1, page_size: 25 } }),
      'DELETE /api/claims/1': () => json(200, { ok: true, result: {} }),
    })
    await wrapper.get('button[aria-label="Delete CL-000001"]').trigger('click')
    await flushPromises()
    const dialog = wrapper.get('[role=dialog]')
    expect(dialog.text()).toContain('Delete this claim? This cannot be undone.')
    expect(dialog.findAll('button').map((b) => b.text())).toEqual(['Cancel', 'Delete'])
    await dialog.findAll('button').find((b) => b.text() === 'Delete')!.trigger('click')
    await flushPromises()
    expect(calls.find((c) => c.method === 'DELETE')!.headers.get('Idempotency-Key')).toBeTruthy()
    expect(wrapper.text()).toContain('No claims yet.')
  })

  it('a failed delete shows a danger banner with Retry and leaves the row', async () => {
    let n = 0
    const { wrapper } = await open({
      'GET /api/claims': page([row(1)]),
      'DELETE /api/claims/1': () =>
        n++ === 0 ? json(503, { ok: false, error: { code: 'Transient', message: 'Down', details: null } }) : json(200, { ok: true, result: {} }),
    })
    await wrapper.get('button[aria-label="Delete CL-000001"]').trigger('click')
    await flushPromises()
    await wrapper.get('[role=dialog]').findAll('button').find((b) => b.text() === 'Delete')!.trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Down')
    expect(wrapper.text()).toContain('CL-000001')
    await wrapper.findAll('button').find((b) => b.text() === 'Retry')!.trigger('click')
    await flushPromises()
    expect(n).toBe(2)
  })

  it('does not offer Delete on a completed claim', async () => {
    const { wrapper } = await open({ 'GET /api/claims': page([row(1, 'decided')]) })
    expect(wrapper.text()).toContain('Completed')
    expect(wrapper.find('button[aria-label="Delete CL-000001"]').exists()).toBe(false)
  })

  it('offers Delete only on claims that are in progress or gathering evidence', async () => {
    const { wrapper } = await open({
      'GET /api/claims': page([row(1, 'opened'), row(2, 'gathering_evidence'), row(3, 'awaiting_admin_decision')]),
    })
    expect(wrapper.find('button[aria-label="Delete CL-000001"]').exists()).toBe(true)
    expect(wrapper.find('button[aria-label="Delete CL-000002"]').exists()).toBe(true)
    expect(wrapper.find('button[aria-label="Delete CL-000003"]').exists()).toBe(false)
  })

  it('shows the outcome badge beside the status badge, or a muted en dash', async () => {
    const { wrapper } = await open({
      'GET /api/claims': page([row(1, 'decided', 'replace'), row(2, 'awaiting_admin_decision', 'awaiting_review'), row(3)]),
    })
    const rows = wrapper.findAll('tbody tr')
    expect(rows[0]!.get('.outcome-badge').text()).toBe('Replace')
    expect(rows[0]!.get('.status-badge').text()).toBe('Completed')
    expect(rows[1]!.get('.outcome-badge').text()).toBe('Awaiting review')
    expect(rows[1]!.get('.status-badge').text()).toBe('In progress')
    expect(rows[2]!.get('.outcome-badge').text()).toBe('–')
  })

  it('opens a decided or awaiting claim on the outcome screen and an open one on the claim page', async () => {
    const { wrapper, router } = await open({
      'GET /api/claims': page([row(1, 'decided', 'reject'), row(2, 'gathering_evidence')]),
    })
    await wrapper.findAll('tbody tr')[0]!.get('td').trigger('click')
    await vi.waitFor(() => expect(router.currentRoute.value.path).toBe('/claims/1/outcome'))
    await router.push('/claims')
    await flushPromises()
    await wrapper.findAll('tbody tr')[1]!.get('td').trigger('click')
    await vi.waitFor(() => expect(router.currentRoute.value.path).toBe('/claims/2'))
  })
})

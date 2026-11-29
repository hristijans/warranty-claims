import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { json, mountApp, stubApi, type Handler } from '@/test-utils'

const CUSTOMER = { id: '5', kind: 'person', name: 'Ada Lovelace', contact_person: '', phone: '555123', email: 'ada@x.co', address: '', created_at: '' }
const row = (n: number) => ({
  id: String(n), claim_id: `CL-00000${n}`, status: 'opened', brand: { id: '1', name: 'Yuasa' }, battery_type: { id: '2', name: 'N40' },
  serial_number: 's', customer: { id: '5', name: 'Ada Lovelace' }, created_at: '',
})
const claims = (items: unknown[], total = items.length) => () => json(200, { ok: true, result: { items, total, page: 1, page_size: 25 } })
const mounted: VueWrapper[] = []
async function open(role: 'admin' | 'technician', handlers: Record<string, Handler>) {
  const calls = stubApi({
    'GET /api/auth/me': () => json(200, { username: 'u', role }),
    'GET /api/customers/5': () => json(200, { ok: true, result: CUSTOMER }),
    ...handlers,
  })
  const m = await mountApp('/customers/5')
  mounted.push(m.wrapper as VueWrapper)
  await flushPromises()
  return { ...m, calls }
}
const btn = (w: VueWrapper | { findAll: VueWrapper['findAll'] }, label: string) => w.findAll('button').find((b) => b.text() === label)
beforeEach(() => {
  document.cookie = 'csrftoken=tok'
})
afterEach(() => {
  mounted.splice(0).forEach((w) => w.unmount())
  vi.unstubAllGlobals()
})

describe('CustomerDetailView claims', () => {
  it('technician: lists claims as links with a count, or the muted none line', async () => {
    const { wrapper } = await open('technician', { 'GET /api/claims/by-customer': claims([row(2), row(1)]) })
    const section = wrapper.get('section[aria-label=Claims]')
    expect(section.text()).toContain('2 claims')
    expect(section.find('a[href="/claims/2"]').text()).toBe('CL-000002')
    expect(btn(wrapper, 'Delete')).toBeUndefined()
    const none = await open('technician', { 'GET /api/claims/by-customer': claims([]) })
    expect(none.wrapper.text()).toContain('No claims for this customer.')
  })

  it('admin: sees claim ids as plain text, not links', async () => {
    const { wrapper } = await open('admin', { 'GET /api/claims/by-customer': claims([row(1)]) })
    const section = wrapper.get('section[aria-label=Claims]')
    expect(section.text()).toContain('CL-000001')
    expect(section.find('a').exists()).toBe(false)
  })

  it('pages the history at 25', async () => {
    const { calls, wrapper } = await open('technician', { 'GET /api/claims/by-customer': claims([row(1)], 40) })
    await btn(wrapper, 'Next')!.trigger('click')
    await flushPromises()
    expect(new URL(calls.filter((c) => c.url.includes('by-customer')).at(-1)!.url).searchParams.get('page')).toBe('2')
  })

  it('admin with claims gets the in-use warning and no dialog', async () => {
    const { wrapper } = await open('admin', { 'GET /api/claims/by-customer': claims([row(1)]) })
    await btn(wrapper, 'Delete')!.trigger('click')
    expect(wrapper.text()).toContain('In use by 1 claims. Archive or reassign first.')
    expect(wrapper.find('[role=dialog]').exists()).toBe(false)
  })

  it('admin without claims confirms, deletes and returns to the list', async () => {
    const { wrapper, router, calls } = await open('admin', {
      'GET /api/claims/by-customer': claims([]),
      'DELETE /api/customers/5': () => json(200, { ok: true, result: CUSTOMER }),
      'GET /api/customers': () => json(200, { ok: true, result: { items: [], total: 0, page: 1, page_size: 25 } }),
    })
    await btn(wrapper, 'Delete')!.trigger('click')
    const dialog = wrapper.get('[role=dialog]')
    expect(dialog.text()).toContain('Delete this customer? This cannot be undone.')
    await btn(dialog, 'Delete')!.trigger('click')
    await flushPromises()
    expect(calls.find((c) => c.method === 'DELETE')!.headers.get('Idempotency-Key')).toBeTruthy()
    await vi.waitFor(() => expect(router.currentRoute.value.fullPath).toBe('/customers'), { timeout: 3000 })
  })

  it('a failed delete shows a danger banner and keeps the customer', async () => {
    const { wrapper, router } = await open('admin', {
      'GET /api/claims/by-customer': claims([]),
      'DELETE /api/customers/5': () => json(503, { ok: false, error: { code: 'Transient', message: 'Down', details: null } }),
    })
    await btn(wrapper, 'Delete')!.trigger('click')
    await btn(wrapper.get('[role=dialog]'), 'Delete')!.trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Down')
    expect(router.currentRoute.value.fullPath).toBe('/customers/5')
  })
})

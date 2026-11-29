import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { json, mountApp, stubApi } from '@/test-utils'

const CLAIM = {
  id: '9', claim_id: 'CL-000009', status: 'opened', brand: { id: '1', name: 'Yuasa' }, battery_type: { id: '2', name: 'N40' },
  serial_number: 'SN-1', purchase_date: '2025-01-01', as_of_date: '2026-11-29', policy_version_id: '3', customer: { id: '5', name: 'Ada Lovelace' }, created_at: '',
}
const mounted: VueWrapper[] = []
beforeEach(() => {
  document.cookie = 'csrftoken=tok'
})
afterEach(() => {
  mounted.splice(0).forEach((w) => w.unmount())
  vi.unstubAllGlobals()
})
async function open(response: () => Response) {
  stubApi({ 'GET /api/auth/me': () => json(200, { username: 't', role: 'technician' }), 'GET /api/claims/9': response })
  const m = await mountApp('/claims/9')
  mounted.push(m.wrapper as VueWrapper)
  await flushPromises()
  return m.wrapper as VueWrapper
}

describe('ClaimView', () => {
  it('shows the header: claim id, battery, serial, customer, status, and the inspection line', async () => {
    const w = await open(() => json(200, { ok: true, result: CLAIM }))
    const header = w.get('.claim-header')
    expect(header.text()).toContain('CL-000009')
    expect(header.text()).toContain('Yuasa N40')
    expect(header.text()).toContain('SN-1')
    expect(header.text()).toContain('Ada Lovelace')
    expect(header.text()).toContain('In progress')
    expect(w.text()).toContain('Inspection starts here.')
  })

  it("says 'You do not have access.' for another technician's claim", async () => {
    const w = await open(() => json(403, { ok: false, error: { code: 'ForbiddenPrincipal', message: 'Role not permitted', details: null } }))
    expect(w.text()).toContain('You do not have access.')
    expect(w.find('.claim-header').exists()).toBe(false)
  })

  it('shows a warning with a link back when the claim no longer exists', async () => {
    const w = await open(() => json(404, { detail: 'Not Found' }))
    expect(w.text()).toContain('This claim no longer exists.')
    expect(w.find('a[href="/claims"]').exists()).toBe(true)
  })
})

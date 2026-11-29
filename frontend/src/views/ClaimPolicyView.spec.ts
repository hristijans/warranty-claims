import { flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { json, mountApp, stubApi } from '@/test-utils'

const tech = { username: 'tina', role: 'technician' }
const policy = {
  claim_id: '9',
  brand: 'Yuasa',
  guidance: [{ id: '2', label: 'C2', page: 1, text: 'Be kind to customers.' }],
  clauses: [
    { id: '1', label: 'C1', page: 1, text: 'Cells are covered.' },
    { id: '2', label: 'C2', page: 1, text: 'Be kind to customers.' },
  ],
}
const api = (over: Record<string, () => Response | Promise<Response>> = {}) =>
  stubApi({
    'GET /api/auth/me': () => json(200, tech),
    'GET /api/claims/9/policy': () => json(200, { ok: true, result: policy }),
    ...over,
  })

beforeEach(() => {
  document.cookie = 'csrftoken=tok'
})
afterEach(() => vi.unstubAllGlobals())

describe('ClaimPolicyView', () => {
  it('shows Guidance first and the full policy on the other tab', async () => {
    api()
    const { wrapper } = await mountApp('/claims/9/policy')
    await vi.waitFor(() => expect(wrapper.text()).toContain('Be kind to customers.'))
    expect(wrapper.text()).not.toContain('Cells are covered.')
    await wrapper.findAll('[role=tab]')[1]!.trigger('click')
    expect(wrapper.text()).toContain('Cells are covered.')
  })

  it('a clause deep link opens the full policy and marks that clause', async () => {
    api()
    const { wrapper } = await mountApp('/claims/9/policy?clause=C2')
    await vi.waitFor(() => expect(wrapper.find('.clause.target').exists()).toBe(true))
    expect(wrapper.get('.clause.target').text()).toContain('C2')
    expect(wrapper.text()).toContain('Cells are covered.')
  })

  it('shows the access message for a claim that is not yours', async () => {
    api({ 'GET /api/claims/9/policy': () => json(403, { ok: false, error: { code: 'ForbiddenPrincipal', message: 'no', details: null } }) })
    const { wrapper } = await mountApp('/claims/9/policy')
    await vi.waitFor(() => expect(wrapper.text()).toContain('You do not have access.'))
    await flushPromises()
  })
})

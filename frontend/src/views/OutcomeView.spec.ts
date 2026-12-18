import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { json, mountApp, stubApi } from '@/test-utils'

const CLAIM = {
  id: '9', claim_id: 'CL-000009', status: 'decided', brand: { id: '1', name: 'Yuasa' }, battery_type: { id: '2', name: 'N40' },
  serial_number: 'SN-1', purchase_date: '2025-01-01', as_of_date: '2026-11-29', policy_version_id: '3', customer: { id: '5', name: 'Ada Lovelace' }, created_at: '',
}
const CLAUSE = { id: '1', label: 'C2', page: 3, text: 'Swollen cells are excluded.' }
const ANSWERS = [{ answer_id: '1', question_id: 'q1', text: 'Is the case swollen?', type: 'boolean', value: true, unit: null, options: [], file: null }]
const MESSAGES: Record<string, string> = {
  replace: 'Replace. The battery qualifies for replacement under the policy.',
  repair: 'Repair. The battery qualifies for repair under the policy.',
  reject: 'Reject. The battery does not qualify under the policy.',
}
const mounted: VueWrapper[] = []
beforeEach(() => {
  document.cookie = 'csrftoken=tok'
})
afterEach(() => {
  mounted.splice(0).forEach((w) => w.unmount())
  vi.unstubAllGlobals()
})
async function open(outcome: () => Response, role = 'technician') {
  stubApi({
    'GET /api/auth/me': () => json(200, { username: 't', role }),
    'GET /api/claims/9/outcome': outcome,
    'GET /api/claims': () => json(200, { ok: true, result: { items: [], total: 0, page: 1, page_size: 25 } }),
  })
  const m = await mountApp('/claims/9/outcome')
  mounted.push(m.wrapper as VueWrapper)
  await flushPromises()
  return m
}

describe('OutcomeView', () => {
  it.each(['replace', 'repair', 'reject'])('shows the %s message, clause, link and answers', async (name) => {
    const { wrapper: w } = await open(() =>
      json(200, { ok: true, result: { outcome: name, message: MESSAGES[name], clause: CLAUSE, answers: ANSWERS, claim: { ...CLAIM, outcome: name } } }),
    )
    expect(w.get('.message').text()).toBe(MESSAGES[name])
    expect(w.text()).toContain('C2')
    expect(w.text()).toContain('page 3')
    expect(w.text()).toContain('Swollen cells are excluded.')
    expect(w.text()).toContain('Is the case swollen? Yes')
    expect(w.text()).toContain('Yuasa N40')
    expect(w.text()).toContain('Ada Lovelace')
    expect(w.find('a[href="/claims/9/policy?clause=C2"]').exists()).toBe(true)
    expect(w.get('.status-badge').text()).toBe('Completed')
    expect(w.findAll('button').some((b) => /download/i.test(b.text()))).toBe(false)
  })

  it('shows an Admin reason as an extra line, escaped, and no clause when the rule has none', async () => {
    const { wrapper: w } = await open(() =>
      json(200, {
        ok: true,
        result: { outcome: 'repair', message: MESSAGES.repair, clause: null, reason: 'Goodwill <b>repair</b>', answers: [], claim: { ...CLAIM, outcome: 'repair' } },
      }),
    )
    expect(w.get('.reason').text()).toBe('Reason: Goodwill <b>repair</b>')
    expect(w.find('.reason b').exists()).toBe(false)
    expect(w.find('.clause').exists()).toBe(false)
  })

  it('shows the escalation message with no clause for an escalated claim', async () => {
    const { wrapper: w } = await open(() =>
      json(200, {
        ok: true,
        result: {
          outcome: 'awaiting_review',
          message: "Your claim needs a review. An administrator will decide, and you'll be notified.",
          clause: null,
          answers: [],
          claim: { ...CLAIM, status: 'awaiting_admin_decision', outcome: 'awaiting_review' },
        },
      }),
    )
    expect(w.get('.outcome-badge').text()).toBe('Awaiting review')
    expect(w.get('.status-badge').text()).toBe('In progress')
    expect(w.get('.message').text()).toContain('needs a review')
    expect(w.find('a[href*="clause="]').exists()).toBe(false)
  })

  it('shows a danger banner when the outcome cannot be read', async () => {
    const { wrapper: w } = await open(() =>
      json(422, { ok: false, error: { code: 'Validation', message: 'The policy clause for this outcome could not be found.', details: [] } }),
    )
    expect(w.get('[role=alert]').text()).toContain('could not be found')
    expect(w.find('.message').exists()).toBe(false)
  })

  it('says so when the claim no longer exists', async () => {
    const { wrapper: w } = await open(() => json(404, { ok: false, error: { code: 'NotFound', message: 'x', details: [] } }))
    expect(w.text()).toContain('This claim no longer exists.')
    expect(w.text()).toContain('Back to My claims')
  })

  it('refuses another technician', async () => {
    const { wrapper: w } = await open(() => json(403, { ok: false, error: { code: 'ForbiddenPrincipal', message: 'x', details: [] } }))
    expect(w.text()).toContain('You do not have access.')
  })

  it('Continue goes to My claims', async () => {
    const { wrapper: w, router } = await open(() =>
      json(200, { ok: true, result: { outcome: 'reject', message: MESSAGES.reject, clause: CLAUSE, answers: [], claim: { ...CLAIM, outcome: 'reject' } } }),
    )
    await w.findAll('button').find((b) => b.text() === 'Continue')!.trigger('click')
    await flushPromises()
    await vi.waitFor(() => expect(router.currentRoute.value.path).toBe('/claims'))
  })

  it('offers a Download PDF link next to Continue for a decided claim only', async () => {
    const decided = { outcome: 'reject', message: MESSAGES.reject, clause: CLAUSE, answers: ANSWERS, claim: { ...CLAIM, outcome: 'reject' } }
    const { wrapper: w } = await open(() => json(200, { ok: true, result: decided }))
    const link = w.get('a[download]')
    expect(link.text()).toBe('Download PDF')
    expect(link.attributes('href')).toBe('/api/claims/9/outcome.pdf')
    expect(w.findAll('button').some((b) => b.text() === 'Continue')).toBe(true)
  })

  it('has no Download PDF for an awaiting-review claim', async () => {
    const waiting = { outcome: 'awaiting_review', message: 'Your claim needs a review.', clause: null, answers: [], claim: { ...CLAIM, status: 'awaiting_admin_decision', outcome: 'awaiting_review' } }
    const { wrapper: w } = await open(() => json(200, { ok: true, result: waiting }))
    expect(w.find('a[download]').exists()).toBe(false)
  })

  it('shows an Admin the PDF and Back to All claims, with no Continue', async () => {
    const decided = { outcome: 'repair', message: MESSAGES.repair, clause: CLAUSE, answers: ANSWERS, claim: { ...CLAIM, outcome: 'repair' } }
    const { wrapper: w, router } = await open(() => json(200, { ok: true, result: decided }), 'admin')
    expect(w.find('a[download]').exists()).toBe(true)
    const labels = w.findAll('button').map((b) => b.text())
    expect(labels).not.toContain('Continue')
    await w.findAll('button').find((b) => b.text() === 'Back to All claims')!.trigger('click')
    await vi.waitFor(() => expect(router.currentRoute.value.path).toBe('/all-claims'))
  })
})

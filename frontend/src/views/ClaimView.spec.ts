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
const attempt = (n: number, answered = 0) => ({
  id: String(n), claim_id: '9', number: n, label: `Attempt ${n}`, mode: 'form', answered, created_at: '2026-11-29T10:00:00Z',
})
const list = (items: unknown[]) => () => json(200, { ok: true, result: { items } })
const STATE = {
  inspection_id: '1', claim_id: '9', answer_seq: 0, editable: true, answered: [], done: false,
  current: { id: 'q1', text: 'Is the case swollen?', type: 'boolean', unit: null, help: null, options: [] },
}
let calls: ReturnType<typeof stubApi> = []
async function open(response: () => Response, extra: Record<string, () => Response | Promise<Response>> = {}) {
  calls = stubApi({
    'GET /api/auth/me': () => json(200, { username: 't', role: 'technician' }),
    'GET /api/claims/9': response,
    'GET /api/claims/9/inspections': list([]),
    'GET /api/inspections/1/state': () => json(200, { ok: true, result: STATE }),
    'GET /api/inspections/2/state': () => json(200, { ok: true, result: STATE }),
    ...extra,
  })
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
    expect(w.findAll('button').some((b) => b.text() === 'Start inspection')).toBe(true)
  })

  it('starts with Questions preselected and Chat enabled, then shows the attempt and tabs', async () => {
    const w = await open(() => json(200, { ok: true, result: CLAIM }), {
      'GET /chat/status': () => json(200, { available: true }),
      'POST /api/claims/9/inspections': () => json(200, { ok: true, result: attempt(1) }),
    })
    await w.findAll('button').find((b) => b.text() === 'Start inspection')!.trigger('click')
    const radios = w.findAll('input[type=radio]')
    expect((radios[0]!.element as HTMLInputElement).checked).toBe(true)
    expect(radios[1]!.attributes('disabled')).toBeUndefined()
    expect(w.text()).not.toContain('Chat is not available yet.')
    await w.findAll('button').find((b) => b.text() === 'Start')!.trigger('click')
    await flushPromises()
    const post = calls.find((c) => c.method === 'POST')!
    expect(await post.clone().json()).toEqual({ mode: 'form' })
    expect(post.headers.get('Idempotency-Key')).toBeTruthy()
    expect(w.get('.attempts-list').text()).toContain('Attempt 1')
    expect(w.get('.attempts-list').text()).toContain('0 answered')
    const tabs = w.findAll('.inspection-tabs .tab')
    expect(tabs.map((t) => t.text())).toEqual(['Questions', 'Chat'])
    expect(tabs[0]!.classes()).toContain('active')
    expect(tabs[1]!.attributes('disabled')).toBeDefined()
  })

  it('starting Chat opens a locked Chat tab with Questions disabled', async () => {
    const chat = { ...attempt(1), mode: 'chat' }
    const w = await open(() => json(200, { ok: true, result: CLAIM }), {
      'GET /chat/status': () => json(200, { available: true }),
      'POST /api/claims/9/inspections': () => json(200, { ok: true, result: chat }),
      'POST /api/inspections/1/chat-token': () => json(403, { ok: false, error: { code: 'ForbiddenPrincipal', message: 'no', details: null } }),
    })
    await w.findAll('button').find((b) => b.text() === 'Start inspection')!.trigger('click')
    await w.findAll('input[type=radio]')[1]!.setValue(true)
    await w.findAll('button').find((b) => b.text() === 'Start')!.trigger('click')
    await flushPromises()
    const post = calls.find((c) => c.method === 'POST')!
    expect(await post.clone().json()).toEqual({ mode: 'chat' })
    const tabs = w.findAll('.inspection-tabs .tab')
    expect(tabs[1]!.classes()).toContain('active')
    expect(tabs[0]!.attributes('disabled')).toBeDefined()
    expect(w.find('.chat-panel').exists() || w.text().includes('You do not have access.')).toBe(true)
    expect(w.find('.questions').exists()).toBe(false)
    expect(w.get('.attempts-list').text()).toContain('Chat')
  })

  it('disables Chat with a note when the AI service reports it is down, and Start still works', async () => {
    const w = await open(() => json(200, { ok: true, result: CLAIM }), {
      'GET /chat/status': () => json(200, { available: false }),
      'POST /api/claims/9/inspections': () => json(200, { ok: true, result: attempt(1) }),
    })
    await w.findAll('button').find((b) => b.text() === 'Start inspection')!.trigger('click')
    await flushPromises()
    const radios = w.findAll('input[type=radio]')
    expect(radios[1]!.attributes('disabled')).toBeDefined()
    expect((radios[0]!.element as HTMLInputElement).checked).toBe(true)
    expect(w.text()).toContain('Chat is unavailable right now. Use Questions.')
    await w.findAll('button').find((b) => b.text() === 'Start')!.trigger('click')
    await flushPromises()
    expect(await calls.find((c) => c.method === 'POST')!.clone().json()).toEqual({ mode: 'form' })
  })

  it('treats a status call that never answers as down within two seconds', async () => {
    vi.useFakeTimers()
    try {
      const w = await open(() => json(200, { ok: true, result: CLAIM }), {
        'GET /chat/status': () => new Promise<Response>(() => {}),
      })
      await w.findAll('button').find((b) => b.text() === 'Start inspection')!.trigger('click')
      expect(w.findAll('button').find((b) => b.text() === 'Start')!.attributes('disabled')).toBeUndefined()
      await vi.advanceTimersByTimeAsync(2100)
      await flushPromises()
      expect(w.findAll('input[type=radio]')[1]!.attributes('disabled')).toBeDefined()
    } finally {
      vi.useRealTimers()
    }
  })

  it('lists earlier attempts newest first and offers another attempt', async () => {
    const w = await open(() => json(200, { ok: true, result: { ...CLAIM, status: 'gathering_evidence' } }), {
      'GET /api/claims/9/inspections': list([attempt(1, 3), attempt(2)]),
    })
    const rows = w.findAll('.attempts-list .attempt')
    expect(rows.map((r) => r.find('.label').text())).toEqual(['Attempt 2', 'Attempt 1'])
    expect(rows[1]!.text()).toContain('3 answered')
    expect(w.findAll('button').some((b) => b.text() === 'Start another attempt')).toBe(true)
  })

  it('shows the cause and keeps the chooser open when Start fails', async () => {
    const w = await open(() => json(200, { ok: true, result: CLAIM }), {
      'POST /api/claims/9/inspections': () =>
        json(422, { ok: false, error: { code: 'Validation', message: 'The policy cannot be used for an inspection (x).', details: null } }),
    })
    await w.findAll('button').find((b) => b.text() === 'Start inspection')!.trigger('click')
    await w.findAll('button').find((b) => b.text() === 'Start')!.trigger('click')
    await flushPromises()
    expect(w.text()).toContain('cannot be used for an inspection')
    expect(w.find('.attempts-list').exists()).toBe(false)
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

  it('shows a muted dash before any outcome', async () => {
    const b = await open(() => json(200, { ok: true, result: CLAIM }))
    expect(b.get('.outcome-badge').text()).toBe('–')
  })

  it.each(['decided', 'awaiting_admin_decision'])('redirects a %s claim to the outcome screen', async (status) => {
    calls = stubApi({
      'GET /api/auth/me': () => json(200, { username: 't', role: 'technician' }),
      'GET /api/claims/9': () => json(200, { ok: true, result: { ...CLAIM, status } }),
      'GET /api/claims/9/outcome': () => json(500, { ok: false, error: { code: 'Internal', message: 'x', details: null } }),
    })
    const m = await mountApp('/claims/9')
    mounted.push(m.wrapper as VueWrapper)
    await flushPromises()
    await vi.waitFor(() => expect(m.router.currentRoute.value.path).toBe('/claims/9/outcome'))
    expect(calls.some((c) => c.url.endsWith('/api/claims/9/inspections'))).toBe(false)
  })

  it('submits from the form, then goes to the outcome screen', async () => {
    calls = stubApi({
      'GET /api/auth/me': () => json(200, { username: 't', role: 'technician' }),
      'GET /api/claims/9': () => json(200, { ok: true, result: { ...CLAIM, status: 'gathering_evidence' } }),
      'GET /api/claims/9/inspections': list([attempt(1, 1), attempt(2, 1)]),
      'GET /api/inspections/2/state': () => json(200, { ok: true, result: { ...STATE, inspection_id: '2', done: true, current: null, answer_seq: 1 } }),
      'POST /api/inspections/2/submit': () => json(200, { ok: true, result: { ...CLAIM, status: 'decided', outcome: 'replace' } }),
      'GET /api/claims/9/outcome': () => json(500, { ok: false, error: { code: 'Internal', message: 'x', details: null } }),
    })
    const m = await mountApp('/claims/9')
    mounted.push(m.wrapper as VueWrapper)
    await flushPromises()
    const w = m.wrapper as VueWrapper
    await w.findAll('button').find((b) => b.text() === 'Submit inspection')!.trigger('click')
    await flushPromises()
    expect(w.get('[role=dialog]').text()).toContain('Other attempts on this claim will be deleted.')
    await w.get('[role=dialog]').findAll('button')[1]!.trigger('click')
    await flushPromises()
    await vi.waitFor(() => expect(m.router.currentRoute.value.path).toBe('/claims/9/outcome'))
  })

  describe('as an Admin', () => {
    const ANSWERED = [{ answer_id: '1', question_id: 'q1', text: 'Is the case swollen?', type: 'boolean', value: false, unit: null, options: [], file: null }]
    const admin = {
      'GET /api/auth/me': () => json(200, { username: 'a', role: 'admin' }),
      'GET /api/claims/9/inspections': list([attempt(1, 1)]),
      'GET /api/inspections/1/state': () => json(200, { ok: true, result: { ...STATE, editable: false, answered: ANSWERED, current: null, done: true } }),
    }

    it('reads an in-progress claim with answers as text and no controls', async () => {
      const w = await open(() => json(200, { ok: true, result: { ...CLAIM, status: 'gathering_evidence' } }), admin)
      expect(w.get('.answered-rows').text()).toContain('Is the case swollen? No')
      const labels = w.findAll('button').map((b) => b.text())
      for (const banned of ['Delete', 'Start inspection', 'Start another attempt', 'Add photo', 'Replace photo', 'Remove photo', 'Submit inspection']) {
        expect(labels).not.toContain(banned)
      }
      expect(w.find('a[href$="/policy"]').exists()).toBe(false)
      expect(w.find('input').exists()).toBe(false)
      expect(w.text()).toContain('Back to All claims')
    })

    it('shows an awaiting-review claim here with its badges instead of redirecting', async () => {
      const w = await open(() => json(200, { ok: true, result: { ...CLAIM, status: 'awaiting_admin_decision', outcome: 'awaiting_review' } }), admin)
      expect(w.get('.outcome-badge').text()).toBe('Awaiting review')
      expect(w.get('.status-badge').text()).toBe('In progress')
      expect(w.find('.answered-rows').exists()).toBe(true)
    })

    it('says a deleted claim no longer exists and links back to All claims', async () => {
      const w = await open(() => json(404, { ok: false, error: { code: 'NotFound', message: 'x', details: null } }), admin)
      expect(w.text()).toContain('This claim no longer exists.')
      expect(w.text()).toContain('Back to All claims')
    })
  })
})

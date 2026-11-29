import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { json, mountApp, stubApi, type Handler } from '@/test-utils'

const rule = { id: 'r1', summary: 'All of: Voltage is at least 12 V', outcome: 'reject', priority: 2, clause: { id: '11', label: 'C1' } }
const question = {
  id: 'q1', text: 'What is the voltage?', order: 1, answer_type: 'numeric', unit: 'V', options: [], trigger_summary: 'Seal intact is Yes',
  valid_range: { lower: '0', upper: '15' }, clause: { id: '12', label: 'C2' },
}
const view = (over: Record<string, unknown> = {}) => ({
  ok: true,
  result: {
    status: 'approved', brand: 'Yuasa', battery_types: ['N40'], approved_by: 'ada', approved_at: '2026-02-01T10:00:00Z', replaced_by: null, archived_at: null,
    history: [{ upload_id: '2', status: 'approved', approved_by: 'ada', approved_at: '2026-02-01T10:00:00Z', created_at: '2026-01-01T00:00:00Z', current: true }, { upload_id: '1', status: 'archived', approved_by: 'bob', approved_at: '2026-01-05T10:00:00Z', created_at: '2026-01-01T00:00:00Z', current: false }],
    content: { rules: [rule], questions: [question] },
    ...over,
  },
})
const guidance = { ok: true, result: { upload_id: '2', guidance: [{ clause_id: '13', label: 'C3', page: 2, text: 'Keep the receipt.' }] } }

const mounted: VueWrapper[] = []
async function open(handlers: Record<string, Handler>) {
  const calls = stubApi({
    'GET /api/auth/me': () => json(200, { username: 'u', role: 'admin' }),
    'GET /api/policy-uploads/2/guidance': () => json(200, guidance),
    ...handlers,
  })
  const m = await mountApp('/policies/2/view')
  mounted.push(m.wrapper as VueWrapper)
  await flushPromises()
  return { ...m, calls }
}
beforeEach(() => {
  document.cookie = 'csrftoken=tok'
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }))
})
afterEach(() => {
  mounted.splice(0).forEach((w) => w.unmount())
  vi.unstubAllGlobals()
})

describe('PolicyVersionView', () => {
  it('shows the header, questions, rules, guidance and history with no edit controls', async () => {
    const { wrapper, calls } = await open({ 'GET /api/policy-uploads/2/version-view': () => json(200, view()) })
    const text = wrapper.text()
    expect(text).toContain('Yuasa')
    expect(text).toContain('N40')
    expect(text).toContain('Active')
    expect(text).toContain('Approved by ada')
    expect(text).toContain('What is the voltage?')
    expect(text).toContain('Number')
    expect(text).toContain('0 to 15 V')
    expect(text).toContain('ask only when Seal intact is Yes')
    expect(text).toContain('All of: Voltage is at least 12 V')
    expect(text).toContain('Keep the receipt.')
    expect(wrapper.find('main input, main textarea, main select').exists()).toBe(false)
    const labels = wrapper.findAll('main button').map((b) => b.text())
    expect(labels.filter((l) => /save|approve|edit|flag|review/i.test(l))).toEqual([])
    expect(calls.some((c) => c.method !== 'GET' && !c.url.includes('/auth/'))).toBe(false)
  })

  it('shows which version replaced an archived one and links its history', async () => {
    const { wrapper, router } = await open({
      'GET /api/policy-uploads/2/version-view': () =>
        json(200, view({ status: 'archived', archived_at: '2026-03-01T10:00:00Z', replaced_by: { upload_id: '3', approved_by: 'cy', approved_at: '2026-03-01T10:00:00Z' } })),
    })
    expect(wrapper.text()).toContain('Archived')
    expect(wrapper.text()).toContain('Replaced on')
    const history = wrapper.get('[aria-label="Version history"]')
    expect(history.text()).toContain('this version')
    await history.findAll('a')[0]!.trigger('click')
    await vi.waitFor(() => expect(router.currentRoute.value.path).toBe('/policies/1/view'))
  })

  it('opens the source panel from a clause link', async () => {
    const { wrapper, router } = await open({ 'GET /api/policy-uploads/2/version-view': () => json(200, view()) })
    await wrapper.get('[aria-label="Rules"] a').trigger('click')
    await vi.waitFor(() => expect(router.currentRoute.value.fullPath).toBe('/policies/2?clause=11'))
  })

  it('sends a version still in progress to the editor', async () => {
    const { router } = await open({
      'GET /api/policy-uploads/2/version-view': () => json(200, view({ status: 'in_review' })),
      'GET /api/policy-uploads/2/source': () => json(404, {}),
    })
    await vi.waitFor(() => expect(router.currentRoute.value.path).toBe('/policies/2'))
  })

  it('shows a danger banner with Retry when it cannot load', async () => {
    const { wrapper } = await open({
      'GET /api/policy-uploads/2/version-view': () => json(500, { ok: false, error: { code: 'Transient', message: 'Could not load.', details: null } }),
    })
    expect(wrapper.text()).toContain('Could not load.')
    expect(wrapper.findAll('button').some((b) => b.text() === 'Retry')).toBe(true)
  })
})

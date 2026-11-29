// Real-Chromium checks: editor rows stay 32-36px, a long rule never scrolls the page sideways.
import { createPinia, setActivePinia } from 'pinia'
import PrimeVue from 'primevue/config'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'

import '@/theme/graphite.css'
import { primeVueOptions } from '@/theme/graphite'
import PolicySourceView from './PolicySourceView.vue'

document.documentElement.classList.add('graphite-dark')
let app: ReturnType<typeof createApp> | undefined
let host: HTMLElement | undefined
afterEach(() => {
  app?.unmount()
  host?.remove()
  vi.unstubAllGlobals()
})

const reply = (body: unknown) =>
  new Response(JSON.stringify({ ok: true, result: body }), { status: 200, headers: { 'content-type': 'application/json' } })

describe('Rule set editor in a real browser', () => {
  it('keeps fact and rule rows at the row height and never scrolls the page sideways', async () => {
    const long = 'All of: ' + Array.from({ length: 12 }, (_, i) => `Voltage reading ${i} is at least 12.0001 and below 12.6 V`).join('; ')
    const clauses = [{ id: '1', label: 'C1', page: 1, char_start: 0, char_end: 9, text: 'Alpha one', link_count: 1, linked: [] }]
    const facts = [
      { id: 'f1', name: 'Voltage', type: 'number', unit: 'V', options: [], used_by: 1, asked: false, content_hash: 'f'.repeat(64), valid_range: { lower: '0', upper: '15', lower_closed: true, upper_closed: true } },
      { id: 'f2', name: 'Terminal', type: 'choice', unit: null, options: ['Clean', 'Corroded'], used_by: 0, asked: true, content_hash: 'f'.repeat(64), valid_range: null },
    ]
    const rule = {
      id: 'r1', condition: { kind: 'and', operands: [] }, outcome: 'reject', priority: 0, summary: long,
      content_hash: 'h', reviewed: false, edited: false, flags: [], source_clause: { document_id: '5', char_start: 0, char_end: 9 }, clause: { id: '1', label: 'C1' },
    }
    vi.stubGlobal(
      'fetch',
      vi.fn(async (req: Request) => {
        const path = new URL(req.url).pathname
        if (path.endsWith('/approval-check')) return reply({ upload_id: '1', version_status: 'draft', ready: true, gates: [], rule_set_hash: 'a'.repeat(64), coverage_token: '1/1:0', question_diffs: [], brand: 'Yuasa', battery_types: ['N40'], replaces_active: false })
        if (path.endsWith('/guidance') && req.method === 'GET') return reply({ upload_id: '1', guidance: [] })
        if (path.endsWith('/range-findings')) return reply({ upload_id: '1', findings: [], not_fully_analyzed: [], flags: { ambiguities: [], findings: [], clear: true } })
        if (path.endsWith('/rule-set')) return reply({ upload_id: '1', version_id: '9', version_status: 'draft', editable: true, facts, rules: [rule], questions: [], review: { reviewed: 0, total: 1 } })
        return reply({ document_id: '5', clauses, upload: { id: '1', brand: { id: '1', name: 'Yuasa' }, battery_types: [{ id: '1', name: 'N40' }], status: 'ready_for_review' } })
      }),
    )
    setActivePinia(createPinia())
    const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/policies/:id', component: PolicySourceView }] })
    await router.push('/policies/1')
    host = document.createElement('div')
    document.body.appendChild(host)
    app = createApp(PolicySourceView)
    app.use(PrimeVue, primeVueOptions).use(router).mount(host)
    await vi.waitFor(() => expect(host!.querySelectorAll('tbody tr').length).toBe(1))
    const heights = [...host.querySelectorAll('.fact, tbody tr')].map((el) => el.getBoundingClientRect().height)
    for (const h of heights) {
      expect(h).toBeGreaterThanOrEqual(32)
      expect(h).toBeLessThanOrEqual(36.5)
    }
    const page = document.scrollingElement!
    expect(page.scrollWidth).toBeLessThanOrEqual(page.clientWidth)
  })

  it('lays a review row out side by side without scrolling the page sideways', async () => {
    const long = 'All of: ' + Array.from({ length: 12 }, (_, i) => `Voltage reading ${i} is at least 12.0001 and below 12.6 V`).join('; ')
    const text = 'Alpha one '.repeat(60)
    const clauses = [{ id: '1', label: 'C1', page: 1, char_start: 0, char_end: 9, text, link_count: 1, linked: [] }]
    const rule = {
      id: 'r1', condition: { kind: 'and', operands: [] }, outcome: 'reject', priority: 0, summary: long,
      content_hash: 'h', reviewed: false, edited: false, flags: [], source_clause: { document_id: '5', char_start: 0, char_end: 9 }, clause: { id: '1', label: 'C1' },
    }
    vi.stubGlobal(
      'fetch',
      vi.fn(async (req: Request) => {
        const path = new URL(req.url).pathname
        if (path.endsWith('/approval-check')) return reply({ upload_id: '1', version_status: 'draft', ready: true, gates: [], rule_set_hash: 'a'.repeat(64), coverage_token: '1/1:0', question_diffs: [], brand: 'Yuasa', battery_types: ['N40'], replaces_active: false })
        if (path.endsWith('/guidance') && req.method === 'GET') return reply({ upload_id: '1', guidance: [] })
        if (path.endsWith('/range-findings')) return reply({ upload_id: '1', findings: [], not_fully_analyzed: [], flags: { ambiguities: [], findings: [], clear: true } })
        if (path.endsWith('/rule-set')) return reply({ upload_id: '1', version_id: '9', version_status: 'draft', editable: true, facts: [], rules: [rule], questions: [], review: { reviewed: 0, total: 1 } })
        return reply({ document_id: '5', clauses, upload: { id: '1', brand: { id: '1', name: 'Yuasa' }, battery_types: [{ id: '1', name: 'N40' }], status: 'ready_for_review' } })
      }),
    )
    setActivePinia(createPinia())
    const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/policies/:id', component: PolicySourceView }] })
    await router.push('/policies/1')
    host = document.createElement('div')
    document.body.appendChild(host)
    app = createApp(PolicySourceView)
    app.use(PrimeVue, primeVueOptions).use(router).mount(host)
    await vi.waitFor(() => expect([...host!.querySelectorAll('[role=tab]')].length).toBeGreaterThan(2))
    const tab = [...host.querySelectorAll<HTMLElement>('[role=tab]')].find((t) => t.textContent?.trim() === 'Review')!
    tab.click()
    await vi.waitFor(() => expect(host!.querySelector('article .item')).toBeTruthy())
    const source = host.querySelector('article .source')!.getBoundingClientRect()
    const item = host.querySelector('article .item')!.getBoundingClientRect()
    expect(item.left).toBeGreaterThanOrEqual(source.right - 1)
    expect(Math.abs(item.top - source.top)).toBeLessThan(2)
    const page = document.scrollingElement!
    expect(page.scrollWidth).toBeLessThanOrEqual(page.clientWidth)
  })

  it('lays a guidance row out side by side with the Guidance label and no checkbox', async () => {
    const text = 'Alpha one '.repeat(60)
    const clauses = [{ id: '1', label: 'C1', page: 1, char_start: 0, char_end: 9, text, link_count: 1, linked: [{ kind: 'guidance', id: '9' }], guidance: true }]
    vi.stubGlobal(
      'fetch',
      vi.fn(async (req: Request) => {
        const path = new URL(req.url).pathname
        if (path.endsWith('/approval-check')) return reply({ upload_id: '1', version_status: 'draft', ready: true, gates: [], rule_set_hash: 'a'.repeat(64), coverage_token: '1/1:0', question_diffs: [], brand: 'Yuasa', battery_types: ['N40'], replaces_active: false })
        if (path.endsWith('/guidance') && req.method === 'GET') return reply({ upload_id: '1', guidance: [] })
        if (path.endsWith('/range-findings')) return reply({ upload_id: '1', findings: [], not_fully_analyzed: [], flags: { ambiguities: [], findings: [], clear: true } })
        if (path.endsWith('/rule-set')) return reply({ upload_id: '1', version_id: '9', version_status: 'draft', editable: true, facts: [], rules: [], questions: [], review: { reviewed: 0, total: 0 } })
        return reply({ document_id: '5', editable: true, clauses, upload: { id: '1', brand: { id: '1', name: 'Yuasa' }, battery_types: [{ id: '1', name: 'N40' }], status: 'ready_for_review' } })
      }),
    )
    setActivePinia(createPinia())
    const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/policies/:id', component: PolicySourceView }] })
    await router.push('/policies/1')
    host = document.createElement('div')
    document.body.appendChild(host)
    app = createApp(PolicySourceView)
    app.use(PrimeVue, primeVueOptions).use(router).mount(host)
    await vi.waitFor(() => expect([...host!.querySelectorAll('[role=tab]')].length).toBeGreaterThan(2))
    ;[...host.querySelectorAll<HTMLElement>('[role=tab]')].find((t) => t.textContent?.trim() === 'Review')!.click()
    await vi.waitFor(() => expect(host!.querySelector('article[aria-label="Guidance C1"] .item')).toBeTruthy())
    const row = host.querySelector('article[aria-label="Guidance C1"]')!
    const source = row.querySelector('.source')!.getBoundingClientRect()
    const item = row.querySelector('.item')!.getBoundingClientRect()
    expect(item.left).toBeGreaterThanOrEqual(source.right - 1)
    expect(row.querySelector('input[type=checkbox]')).toBeNull()
    expect(row.querySelector('.excerpt')!.getBoundingClientRect().height).toBeLessThanOrEqual(12 * 16 + 1)
    const page = document.scrollingElement!
    expect(page.scrollWidth).toBeLessThanOrEqual(page.clientWidth)
  })

  it('shows flag chips and header counts on a review row without scrolling sideways', async () => {
    const clauses = [{ id: '1', label: 'C1', page: 1, char_start: 0, char_end: 9, text: 'Alpha one', link_count: 1, linked: [] }]
    const note = 'Is the limit inclusive or exclusive when the reading sits exactly on it? '.repeat(4).trim()
    const flags = [
      { id: '1', note, resolved: false, resolved_by: null, resolved_at: null },
      { id: '2', note: 'Settled', resolved: true, resolved_by: '1', resolved_at: '2026-11-28T10:00:00Z' },
    ]
    const rule = {
      id: 'r1', condition: { kind: 'and', operands: [] }, outcome: 'reject', priority: 0, summary: 'Voltage is at least 12',
      content_hash: 'h', reviewed: false, edited: false, flags, source_clause: { document_id: '5', char_start: 0, char_end: 9 }, clause: { id: '1', label: 'C1' },
    }
    vi.stubGlobal(
      'fetch',
      vi.fn(async (req: Request) => {
        const path = new URL(req.url).pathname
        if (path.endsWith('/approval-check')) return reply({ upload_id: '1', version_status: 'draft', ready: true, gates: [], rule_set_hash: 'a'.repeat(64), coverage_token: '1/1:0', question_diffs: [], brand: 'Yuasa', battery_types: ['N40'], replaces_active: false })
        if (path.endsWith('/guidance') && req.method === 'GET') return reply({ upload_id: '1', guidance: [] })
        if (path.endsWith('/range-findings'))
          return reply({ upload_id: '1', findings: [], not_fully_analyzed: [], flags: { ambiguities: [{ flag_id: '1', item_id: 'r1', kind: 'rule', note }], findings: [], clear: false } })
        if (path.endsWith('/rule-set')) return reply({ upload_id: '1', version_id: '9', version_status: 'draft', editable: true, facts: [], rules: [rule], questions: [], review: { reviewed: 0, total: 1 } })
        return reply({ document_id: '5', editable: true, clauses, upload: { id: '1', brand: { id: '1', name: 'Yuasa' }, battery_types: [{ id: '1', name: 'N40' }], status: 'ready_for_review' } })
      }),
    )
    setActivePinia(createPinia())
    const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/policies/:id', component: PolicySourceView }] })
    await router.push('/policies/1')
    host = document.createElement('div')
    document.body.appendChild(host)
    app = createApp(PolicySourceView)
    app.use(PrimeVue, primeVueOptions).use(router).mount(host)
    await vi.waitFor(() => expect([...host!.querySelectorAll('[role=tab]')].length).toBeGreaterThan(2))
    ;[...host.querySelectorAll<HTMLElement>('[role=tab]')].find((t) => t.textContent?.trim() === 'Review')!.click()
    await vi.waitFor(() => expect(host!.querySelector('.flags .flag-chip')).toBeTruthy())
    const chips = [...host.querySelectorAll<HTMLElement>('.flags .flag-chip')]
    expect(chips.map((c) => c.textContent)).toEqual(['Ambiguous', 'Resolved'])
    expect(getComputedStyle(chips[0]!).borderRadius).not.toBe('0px')
    expect(host.querySelector('[aria-label="Review"] .count')!.textContent).toContain('1 ambiguity unresolved')
    const page = document.scrollingElement!
    expect(page.scrollWidth).toBeLessThanOrEqual(page.clientWidth)
  })
})

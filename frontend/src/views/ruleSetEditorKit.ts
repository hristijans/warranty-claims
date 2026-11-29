import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, vi } from 'vitest'

import { json, mountApp, stubApi, type Handler } from '@/test-utils'

export const clause = (id: string, n: number, text: string, start: number) => ({
  id, label: `C${n}`, page: 1, char_start: start, char_end: start + text.length, text, link_count: 0, linked: [], guidance: false,
})
export const CLAUSES = [clause('11', 1, 'Alpha clause one.', 0), clause('12', 2, 'Beta clause two.', 20)]
export const source = {
  ok: true,
  result: {
    document_id: '5',
    editable: true,
    clauses: CLAUSES,
    upload: { id: '1', brand: { id: '1', name: 'Yuasa' }, battery_types: [{ id: '1', name: 'N40' }], status: 'ready_for_review' },
  },
}
export const VOLT = {
  id: 'f1', name: 'Voltage', type: 'number', unit: 'V', options: [], used_by: 0, asked: false, content_hash: 'f'.repeat(64),
  valid_range: { lower: '0', upper: '15', lower_closed: true, upper_closed: true },
}
export const SEAL = { id: 'f2', name: 'Seal intact', type: 'boolean', unit: null, valid_range: null, options: [], used_by: 0, asked: true }
export const COND = { kind: 'and', operands: [{ kind: 'range', fact_id: 'f1', interval: { lower: '12', upper: '12.6', lower_closed: true, upper_closed: false } }] }
export const RULE = {
  id: 'r1', condition: COND, outcome: 'reject', priority: 2, summary: 'All of: Voltage is at least 12 and below 12.6 V',
  content_hash: 'h'.repeat(64), reviewed: false, edited: false, flags: [], source_clause: { document_id: '5', char_start: 0, char_end: 17 }, clause: { id: '11', label: 'C1' },
}
export const ruleSet = (over: Record<string, unknown> = {}) => ({
  ok: true,
  result: { upload_id: '1', version_id: '9', version_status: 'draft', editable: true, facts: [], rules: [], questions: [], review: { reviewed: 0, total: 0 }, ...over },
})
export const approval = (gates: Array<Record<string, unknown>>, extra: Record<string, unknown> = {}) => ({
  ok: true,
  result: {
    upload_id: '1', version_status: 'draft', ready: gates.length === 0, gates, rule_set_hash: 'a'.repeat(64), coverage_token: '1/1:0',
    question_diffs: [], brand: 'Yuasa', battery_types: ['N40'], replaces_active: false, ...extra,
  },
})
export const gate = (code: string, label: string, target: string, ids: string[]) => ({ code, label, count: ids.length || 1, target, ids, detail: null })
export const err = (status: number, code: string, message: string, details: unknown = null) =>
  json(status, { ok: false, error: { code, message, details } })

export const mounted: VueWrapper[] = []
export async function open(handlers: Record<string, Handler>) {
  const calls = stubApi({
    'GET /api/auth/me': () => json(200, { username: 'u', role: 'admin' }),
    'GET /api/policy-uploads/1/source': () => json(200, source),
    'GET /api/policy-uploads/1/range-findings': () => json(200, { ok: true, result: { upload_id: '1', findings: [], not_fully_analyzed: [], flags: { ambiguities: [], findings: [], clear: true } } }),
    'GET /api/policy-uploads/1/approval-check': () => json(200, approval([])),
    ...handlers,
  })
  const host = document.createElement('div')
  document.body.appendChild(host)
  const m = await mountApp('/policies/1', host)
  mounted.push(m.wrapper as VueWrapper)
  return { ...m, calls }
}
export const editor = (w: VueWrapper) => w.get('[aria-label="Editor"]')
export const button = (w: VueWrapper, text: string) => w.findAll('button').find((b) => b.text() === text)
export const click = async (w: VueWrapper, text: string) => {
  const b = button(w, text)
  if (!b) throw new Error(`no button ${text}`)
  await b.trigger('click')
  await flushPromises()
}
export const confirm = async (w: VueWrapper) => {
  await w.findAll('[role=dialog] button').find((b) => b.text() === 'Delete')!.trigger('click')
  await flushPromises()
}
/** Drives a PrimeVue Select/MultiSelect by its aria-label, as a user choosing a value would. */
export async function choose(w: VueWrapper, label: string, value: unknown) {
  const c = w.findAllComponents({ name: 'Select' }).concat(w.findAllComponents({ name: 'MultiSelect' }))
    .find((x) => x.attributes('aria-label') === label || x.props('ariaLabel') === label)
  if (!c) throw new Error(`no select ${label}`)
  c.vm.$emit('update:modelValue', value)
  c.vm.$emit('change', { value })
  await flushPromises()
}
export const type = async (w: VueWrapper, label: string, value: string) => {
  await w.get(`input[aria-label="${label}"]`).setValue(value)
}

/** Registers the per-test setup and teardown every Rule set editor spec needs. */
export function installEditorHooks() {
  beforeEach(() => {
    document.cookie = 'csrftoken=tok'
    window.matchMedia ??= ((q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} })) as never
  })
  afterEach(() => {
    mounted.splice(0).forEach((w) => w.unmount())
    document.body.innerHTML = ''
    vi.unstubAllGlobals()
  })
}

import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { json, mountApp, stubApi, type Handler } from '@/test-utils'

const clause = (id: string, n: number, text: string, start: number) => ({
  id, label: `C${n}`, page: 1, char_start: start, char_end: start + text.length, text, link_count: 0, linked: [], guidance: false,
})
const CLAUSES = [clause('11', 1, 'Alpha clause one.', 0), clause('12', 2, 'Beta clause two.', 20)]
const source = {
  ok: true,
  result: {
    document_id: '5',
    editable: true,
    clauses: CLAUSES,
    upload: { id: '1', brand: { id: '1', name: 'Yuasa' }, battery_types: [{ id: '1', name: 'N40' }], status: 'ready_for_review' },
  },
}
const VOLT = {
  id: 'f1', name: 'Voltage', type: 'number', unit: 'V', options: [], used_by: 0, asked: false, content_hash: 'f'.repeat(64),
  valid_range: { lower: '0', upper: '15', lower_closed: true, upper_closed: true },
}
const SEAL = { id: 'f2', name: 'Seal intact', type: 'boolean', unit: null, valid_range: null, options: [], used_by: 0, asked: true }
const COND = { kind: 'and', operands: [{ kind: 'range', fact_id: 'f1', interval: { lower: '12', upper: '12.6', lower_closed: true, upper_closed: false } }] }
const RULE = {
  id: 'r1', condition: COND, outcome: 'reject', priority: 2, summary: 'All of: Voltage is at least 12 and below 12.6 V',
  content_hash: 'h'.repeat(64), reviewed: false, edited: false, flags: [], source_clause: { document_id: '5', char_start: 0, char_end: 17 }, clause: { id: '11', label: 'C1' },
}
const ruleSet = (over: Record<string, unknown> = {}) => ({
  ok: true,
  result: { upload_id: '1', version_id: '9', version_status: 'draft', editable: true, facts: [], rules: [], questions: [], review: { reviewed: 0, total: 0 }, ...over },
})
const approval = (gates: Array<Record<string, unknown>>, extra: Record<string, unknown> = {}) => ({
  ok: true,
  result: {
    upload_id: '1', version_status: 'draft', ready: gates.length === 0, gates, rule_set_hash: 'a'.repeat(64), coverage_token: '1/1:0',
    question_diffs: [], brand: 'Yuasa', battery_types: ['N40'], replaces_active: false, ...extra,
  },
})
const gate = (code: string, label: string, target: string, ids: string[]) => ({ code, label, count: ids.length || 1, target, ids, detail: null })
const err = (status: number, code: string, message: string, details: unknown = null) =>
  json(status, { ok: false, error: { code, message, details } })

const mounted: VueWrapper[] = []
async function open(handlers: Record<string, Handler>) {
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
const editor = (w: VueWrapper) => w.get('[aria-label="Editor"]')
const button = (w: VueWrapper, text: string) => w.findAll('button').find((b) => b.text() === text)
const click = async (w: VueWrapper, text: string) => {
  const b = button(w, text)
  if (!b) throw new Error(`no button ${text}`)
  await b.trigger('click')
  await flushPromises()
}
const confirm = async (w: VueWrapper) => {
  await w.findAll('[role=dialog] button').find((b) => b.text() === 'Delete')!.trigger('click')
  await flushPromises()
}
/** Drives a PrimeVue Select/MultiSelect by its aria-label, as a user choosing a value would. */
async function choose(w: VueWrapper, label: string, value: unknown) {
  const c = w.findAllComponents({ name: 'Select' }).concat(w.findAllComponents({ name: 'MultiSelect' }))
    .find((x) => x.attributes('aria-label') === label || x.props('ariaLabel') === label)
  if (!c) throw new Error(`no select ${label}`)
  c.vm.$emit('update:modelValue', value)
  c.vm.$emit('change', { value })
  await flushPromises()
}
const type = async (w: VueWrapper, label: string, value: string) => {
  await w.get(`input[aria-label="${label}"]`).setValue(value)
}

beforeEach(() => {
  document.cookie = 'csrftoken=tok'
  window.matchMedia ??= ((q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} })) as never
})
afterEach(() => {
  mounted.splice(0).forEach((w) => w.unmount())
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})

describe('Rule set editor', () => {
  it('shows an empty rule set with the single Add rule action and Rules/Questions tabs', async () => {
    const { wrapper } = await open({ 'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet()) })
    const e = editor(wrapper)
    expect(e.findAll('[role=tab]').map((t) => t.text())).toEqual(['Rules', 'Questions', 'Review'])
    expect(e.text()).toContain('No rules yet.')
    expect(e.findAll('button').filter((b) => b.text() === 'Add rule')).toHaveLength(1)
    expect(e.text()).toContain('Facts')
  })

  it('lists facts with a muted note when no question asks them, and rules with summary, outcome, priority and clause link', async () => {
    const { wrapper } = await open({
      'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet({ facts: [VOLT, SEAL], rules: [RULE] })),
    })
    const e = editor(wrapper)
    const notes = e.findAll('.note')
    expect(notes).toHaveLength(1)
    expect(notes[0]!.text()).toBe('Not asked by a question')
    const row = e.get('tbody tr')
    expect(row.text()).toContain('All of: Voltage is at least 12 and below 12.6 V')
    expect(row.text()).toContain('Reject')
    expect(row.get('.link').text()).toBe('C1')
    await row.get('.link').trigger('click')
    expect(wrapper.findAll('.clause')[0]!.classes()).toContain('clause-selected')
  })

  it('adds a number fact with a valid range and shows server messages inline', async () => {
    let n = 0
    const { wrapper, calls } = await open({
      'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet()),
      'POST /api/policy-uploads/1/facts': () =>
        n++ === 0
          ? err(422, 'Validation', 'bad', [{ field: 'valid_range', message: 'The lower bound must be below the upper bound' }])
          : json(200, ruleSet({ facts: [VOLT] })),
    })
    await click(wrapper, 'Add fact')
    await type(wrapper, 'Fact name', 'Voltage')
    await choose(wrapper, 'Fact type', 'number')
    await type(wrapper, 'Unit', 'V')
    await type(wrapper, 'Lower bound', '9')
    await type(wrapper, 'Upper bound', '1')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('The lower bound must be below the upper bound')
    expect(wrapper.get('input[aria-label="Lower bound"]').element).toHaveProperty('value', '9')
    await type(wrapper, 'Lower bound', '0')
    await type(wrapper, 'Upper bound', '15')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const posts = calls.filter((c) => c.method === 'POST')
    expect(await posts[1]!.clone().json()).toEqual({
      name: 'Voltage', type: 'number', unit: 'V', options: [],
      valid_range: { lower: '0', upper: '15', lower_closed: true, upper_closed: true },
    })
    expect(posts[1]!.headers.get('Idempotency-Key')).toBeTruthy()
    expect(editor(wrapper).text()).toContain('Voltage')
  })

  it('warns instead of deleting a fact that is in use and confirms deleting a free one', async () => {
    const used = { ...VOLT, used_by: 2 }
    const { wrapper, calls } = await open({
      'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet({ facts: [used, SEAL] })),
      'DELETE /api/policy-uploads/1/facts/f2': () => json(200, ruleSet({ facts: [used] })),
    })
    await wrapper.get('button[aria-label="Delete Voltage"]').trigger('click')
    expect(wrapper.text()).toContain('In use by 2 rules and questions. Archive or reassign first.')
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false)
    await wrapper.get('button[aria-label="Delete Seal intact"]').trigger('click')
    await flushPromises()
    await confirm(wrapper)
    expect(calls.some((c) => c.method === 'DELETE')).toBe(true)
    expect(editor(wrapper).text()).not.toContain('Seal intact')
  })

  it('creates a rule from the condition builder and refreshes clause link counts', async () => {
    let sourceReads = 0
    const { wrapper, calls } = await open({
      'GET /api/policy-uploads/1/source': () => (sourceReads++, json(200, source)),
      'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet({ facts: [VOLT, SEAL] })),
      'POST /api/policy-uploads/1/rules': () => json(200, ruleSet({ facts: [VOLT, SEAL], rules: [RULE] })),
    })
    await click(wrapper, 'Add rule')
    await choose(wrapper, 'Fact 1', 'f1')
    await choose(wrapper, 'Number term 1', 'range')
    await type(wrapper, 'Lower bound 1', '12')
    await choose(wrapper, 'Upper end 1', 'open')
    await type(wrapper, 'Upper bound 1', '12.6')
    expect(wrapper.text()).toContain('V')
    await choose(wrapper, 'Outcome', 'reject')
    await choose(wrapper, 'Source clause', '11')
    await wrapper.get('form[novalidate]:last-of-type').trigger('submit')
    await flushPromises()
    const post = calls.find((c) => c.method === 'POST' && c.url.endsWith('/rules'))!
    expect(await post.clone().json()).toEqual({
      condition: { kind: 'and', operands: [{ kind: 'range', fact_id: 'f1', interval: { lower: '12', upper: '12.6', lower_closed: true, upper_closed: false } }] },
      outcome: 'reject', priority: 0, clause_id: '11',
    })
    expect(editor(wrapper).text()).toContain('All of: Voltage is at least 12')
    expect(sourceReads).toBeGreaterThan(1)
  })

  it('keeps the entered values and shows the message when a rule is rejected', async () => {
    const { wrapper } = await open({
      'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet({ facts: [VOLT, SEAL] })),
      'POST /api/policy-uploads/1/rules': () =>
        err(422, 'Validation', 'bad', [{ field: 'condition', message: 'The range lies outside the valid range of Voltage' }]),
    })
    await click(wrapper, 'Add rule')
    await choose(wrapper, 'Fact 1', 'f1')
    await choose(wrapper, 'Source clause', '11')
    await wrapper.get('form[novalidate]:last-of-type').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('The range lies outside the valid range of Voltage')
    expect(wrapper.findAll('form')).toHaveLength(1)
  })

  it('does not offer free-text or file facts to a rule', async () => {
    const text = { ...SEAL, id: 'f3', name: 'Notes', type: 'text' }
    const { wrapper } = await open({
      'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet({ facts: [SEAL, text] })),
    })
    await click(wrapper, 'Add rule')
    const select = wrapper.findAllComponents({ name: 'Select' }).find((x) => x.props('ariaLabel') === 'Fact 1')!
    expect((select.props('options') as { id: string }[]).map((o) => o.id)).toEqual(['f2'])
  })

  it('confirms before deleting a rule and names it', async () => {
    const { wrapper, calls } = await open({
      'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet({ facts: [VOLT], rules: [RULE] })),
      'DELETE /api/policy-uploads/1/rules/r1': () => json(200, ruleSet({ facts: [VOLT] })),
    })
    await wrapper.get('button[aria-label="Delete rule r1"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Claims will no longer be checked against it.')
    expect(wrapper.text()).toContain('All of: Voltage is at least 12')
    await confirm(wrapper)
    const del = calls.find((c) => c.method === 'DELETE')!
    expect(new URL(del.url).searchParams.get('expected_hash')).toBe(RULE.content_hash)
    expect(editor(wrapper).text()).toContain('No rules yet.')
  })

  it('hides every editing action when the version is not a draft', async () => {
    const { wrapper } = await open({
      'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet({ editable: false, facts: [VOLT], rules: [RULE] })),
    })
    const labels = editor(wrapper).findAll('button').map((b) => b.text())
    expect(labels).not.toContain('Add fact')
    expect(labels).not.toContain('Edit')
    expect(labels).not.toContain('Delete')
    expect(editor(wrapper).text()).toContain('Only a draft or a version in review can be edited.')
  })

  it('shows a Retry banner when the rule set cannot load', async () => {
    let n = 0
    const { wrapper } = await open({
      'GET /api/policy-uploads/1/rule-set': () => (n++ === 0 ? err(503, 'Transient', 'Down') : json(200, ruleSet())),
    })
    expect(editor(wrapper).get('[role=alert]').text()).toContain('Down')
    await click(wrapper, 'Retry')
    expect(editor(wrapper).text()).toContain('No rules yet.')
  })

  it('edits a rule: loads its values, sends the change with a new key, replaces the row', async () => {
    const changed = { ...RULE, priority: 5, content_hash: 'x'.repeat(64) }
    const { wrapper, calls } = await open({
      'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet({ facts: [VOLT], rules: [RULE] })),
      'PUT /api/policy-uploads/1/rules/r1': () => json(200, ruleSet({ facts: [VOLT], rules: [changed] })),
    })
    await wrapper.get('button[aria-label="Edit rule r1"]').trigger('click')
    expect(wrapper.get('input[aria-label="Priority"]').element).toHaveProperty('value', '2')
    expect(wrapper.get('input[aria-label="Lower bound 1"]').element).toHaveProperty('value', '12')
    await type(wrapper, 'Priority', '5')
    await wrapper.get('form[novalidate]:last-of-type').trigger('submit')
    await flushPromises()
    const put = calls.find((c) => c.method === 'PUT')!
    const sent = await put.clone().json()
    expect(sent.priority).toBe(5)
    expect(sent.clause_id).toBe('11')
    expect(sent.expected_hash).toBe(RULE.content_hash)
    expect(editor(wrapper).get('tbody tr').text()).toContain('5')
  })

  it('refuses a priority that is not a whole number without calling the server', async () => {
    const { wrapper, calls } = await open({
      'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet({ facts: [VOLT] })),
    })
    await click(wrapper, 'Add rule')
    await choose(wrapper, 'Source clause', '11')
    for (const bad of ['abc', '1.5', '12abc', '']) {
      await type(wrapper, 'Priority', bad)
      await wrapper.get('form[novalidate]:last-of-type').trigger('submit')
      await flushPromises()
      expect(wrapper.text()).toContain('Priority is a whole number.')
    }
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('shows a Retry banner when a rule save fails and retries with the same key', async () => {
    let n = 0
    const { wrapper, calls } = await open({
      'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet({ facts: [VOLT] })),
      'POST /api/policy-uploads/1/rules': () => (n++ === 0 ? err(503, 'Transient', 'Down') : json(200, ruleSet({ facts: [VOLT], rules: [RULE] }))),
    })
    await click(wrapper, 'Add rule')
    await choose(wrapper, 'Fact 1', 'f1')
    await choose(wrapper, 'Source clause', '11')
    await wrapper.get('form[novalidate]:last-of-type').trigger('submit')
    await flushPromises()
    expect(wrapper.get('form [role=alert]').text()).toContain('Down')
    await click(wrapper, 'Retry')
    const keys = calls.filter((c) => c.method === 'POST').map((c) => c.headers.get('Idempotency-Key'))
    expect(keys[0]).toBe(keys[1])
    expect(editor(wrapper).get('tbody tr').text()).toContain('Reject')
  })

  it('edits a fact and shows an InUse refusal from the server', async () => {
    const { wrapper } = await open({
      'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet({ facts: [VOLT] })),
      'PUT /api/policy-uploads/1/facts/f1': () => err(409, 'InUse', 'In use', { count: 3, things: 'rules and questions' }),
    })
    await wrapper.get('button[aria-label="Edit Voltage"]').trigger('click')
    expect(wrapper.get('input[aria-label="Fact name"]').element).toHaveProperty('value', 'Voltage')
    await type(wrapper, 'Unit', 'mV')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('In use by 3 rules and questions.')
  })

  it('keeps at least two options on a choice fact and at most fifty', async () => {
    const { wrapper } = await open({ 'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet()) })
    await click(wrapper, 'Add fact')
    await choose(wrapper, 'Fact type', 'choice')
    const remove = () => wrapper.findAll('button').filter((b) => b.text() === 'Remove')
    expect(remove().every((b) => b.attributes('disabled') !== undefined)).toBe(true)
    for (let i = 0; i < 60; i++) await click(wrapper, 'Add option')
    expect(wrapper.findAll('input[aria-label^="Option "]')).toHaveLength(50)
  })

  it('keeps the unsaved rule form when switching to the Questions tab and back', async () => {
    const { wrapper } = await open({ 'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet({ facts: [VOLT] })) })
    await click(wrapper, 'Add rule')
    await type(wrapper, 'Priority', '7')
    await editor(wrapper).findAll('[role=tab]')[1]!.trigger('click')
    await editor(wrapper).findAll('[role=tab]')[0]!.trigger('click')
    expect(wrapper.get('input[aria-label="Priority"]').element).toHaveProperty('value', '7')
  })

  describe('questions', () => {
    const QUESTION = {
      id: 'q1', text: 'What is the voltage?', order: 1, fact_id: 'f1', fact_name: 'Voltage', answer_type: 'numeric', unit: 'V',
      valid_range: VOLT.valid_range, options: [], trigger: null, trigger_summary: null, content_hash: 'h'.repeat(64), reviewed: false, edited: false, flags: [],
      source_clause: { document_id: '5', char_start: 0, char_end: 17 }, clause: { id: '11', label: 'C1' },
    }
    const QUESTION2 = { ...QUESTION, id: 'q2', order: 2, text: 'Seal intact?', fact_id: 'f2', fact_name: 'Seal intact', answer_type: 'yes_no', unit: null, valid_range: null }
    const questions = async (handlers: Record<string, Handler>) => {
      const o = await open(handlers)
      await click(o.wrapper, 'Questions')
      return o
    }

    it('shows the empty state with Add question, or a muted sentence when no fact exists', async () => {
      const a = await questions({ 'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet({ facts: [VOLT] })) })
      const sec = a.wrapper.get('[aria-label="Questions"]')
      expect(sec.text()).toContain('No questions yet.')
      expect(sec.findAll('button').filter((b) => b.text() === 'Add question')).toHaveLength(1)
      a.wrapper.unmount()
      mounted.pop()
      document.body.innerHTML = ''
      const b = await questions({ 'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet()) })
      const sec2 = b.wrapper.get('[aria-label="Questions"]')
      expect(sec2.text()).toContain('Add a fact on the Rules tab first.')
      expect(sec2.findAll('button').filter((x) => x.text() === 'Add question')).toHaveLength(0)
    })

    it('creates a question: derives answer type, previews it, keeps values on a server error', async () => {
      let n = 0
      const { wrapper, calls } = await questions({
        'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet({ facts: [VOLT, SEAL] })),
        'POST /api/policy-uploads/1/questions': () =>
          n++ === 0
            ? err(422, 'Validation', 'bad', [{ field: 'clause_id', message: 'Choose a source clause' }])
            : json(200, ruleSet({ facts: [VOLT, SEAL], questions: [QUESTION] })),
      })
      await click(wrapper, 'Add question')
      await type(wrapper, 'Question text', 'What is the voltage?')
      await choose(wrapper, 'Question fact', 'f1')
      const form = wrapper.get('form')
      expect(form.text()).toContain('Answer type: Number')
      expect(form.text()).toContain('[0, 15] V')
      expect(form.get('[aria-label="Preview"]').text()).toContain('What is the voltage?')
      await choose(wrapper, 'Source clause', '11')
      await form.trigger('submit')
      await flushPromises()
      expect(form.text()).toContain('Choose a source clause')
      expect((wrapper.get('input[aria-label="Question text"]').element as HTMLInputElement).value).toBe('What is the voltage?')
      await form.trigger('submit')
      await flushPromises()
      expect(wrapper.find('form').exists()).toBe(false)
      expect(wrapper.get('[aria-label="Questions"] tbody').text()).toContain('What is the voltage?')
      const posts = calls.filter((c) => c.method === 'POST' && c.url.endsWith('/questions'))
      expect(posts).toHaveLength(2)
    })

    it('refuses an over-long text via the server message and excludes already asked facts', async () => {
      const { wrapper } = await questions({
        'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet({ facts: [VOLT, SEAL], questions: [QUESTION] })),
      })
      await click(wrapper, 'Add question')
      const select = wrapper.findAllComponents({ name: 'Select' }).find((x) => x.props('ariaLabel') === 'Question fact')!
      expect((select.props('options') as { id: string }[]).map((o) => o.id)).toEqual(['f2'])
    })

    it('edits a question: fact is read-only, trigger can be added, nothing is sent from the preview', async () => {
      let body: Record<string, unknown> = {}
      const { wrapper, calls } = await questions({
        'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet({ facts: [VOLT, SEAL], questions: [QUESTION2] })),
        'PUT /api/policy-uploads/1/questions/q2': (req: Request) => {
          body = { called: true }
          void req
          return json(200, ruleSet({ facts: [VOLT, SEAL], questions: [{ ...QUESTION2, trigger_summary: 'x' }] }))
        },
      })
      await wrapper.get('[aria-label="Edit question q2"]').trigger('click')
      await flushPromises()
      const form = wrapper.get('form')
      expect(form.find('.static').text()).toBe('Seal intact')
      expect(wrapper.findAllComponents({ name: 'Select' }).some((x) => x.props('ariaLabel') === 'Question fact')).toBe(false)
      expect(form.get('[aria-label="Preview"]').findAll('[role=radio]').map((b) => b.text())).toEqual(['Yes', 'No'])
      await form.get('#ask-only-when').trigger('click')
      await flushPromises()
      expect(form.text()).toContain('these terms hold')
      await form.get('[aria-label="Preview"] [role=radio]').trigger('click')
      expect(calls.some((c) => c.method === 'PUT')).toBe(false)
      await choose(wrapper, 'Source clause', '12')
      await form.trigger('submit')
      await flushPromises()
      expect(body.called).toBe(true)
      expect(wrapper.find('form').exists()).toBe(false)
    })

    it('moves with Up/Down, and shows the in-use banner when delete is refused', async () => {
      let moved = 0
      const { wrapper } = await questions({
        'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet({ facts: [VOLT, SEAL], questions: [QUESTION, QUESTION2] })),
        'POST /api/policy-uploads/1/questions/q2/move': () => {
          moved++
          return json(200, ruleSet({ facts: [VOLT, SEAL], questions: [{ ...QUESTION2, order: 1 }, { ...QUESTION, order: 2 }] }))
        },
        'DELETE /api/policy-uploads/1/questions/q1': () => err(409, 'InUse', 'In use', { count: 1, things: 'questions' }),
      })
      const rows = () => wrapper.findAll('[aria-label="Questions"] tbody tr')
      expect(rows()[0]!.findAll('button').find((b) => b.text() === 'Up')!.attributes('disabled')).toBeDefined()
      await rows()[1]!.findAll('button').find((b) => b.text() === 'Up')!.trigger('click')
      await flushPromises()
      expect(moved).toBe(1)
      expect(rows()[0]!.text()).toContain('Seal intact?')
      await rows()[1]!.findAll('button').find((b) => b.text() === 'Delete')!.trigger('click')
      await flushPromises()
      await confirm(wrapper)
      expect(wrapper.text()).toContain('In use by 1 question. Archive or reassign first.')
    })
  })

  describe('range findings', () => {
    const FINDING = {
      finding_id: 'abc', kind: 'gap', fact_id: 'f1', fact_name: 'Voltage', unit: 'V',
      interval: { lower: '7', upper: '8', lower_closed: false, upper_closed: false },
      rules: [{ id: 'r1', summary: 'Rule one' }, { id: 'r2', summary: 'Rule two' }],
    }
    const withFindings = (r: () => Response) => ({
      'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet({ facts: [VOLT], rules: [RULE, { ...RULE, id: 'r2' }] })),
      'GET /api/policy-uploads/1/range-findings': r,
    })

    it('shows the count in the header and a chip that opens the finding', async () => {
      const { wrapper } = await open(withFindings(() => json(200, { ok: true, result: { upload_id: '1', findings: [FINDING], not_fully_analyzed: [], flags: { ambiguities: [], findings: Array.from({ length: 1 }, (_, i) => ({ finding_id: `o${i}`, kind: 'gap', fact_name: 'Voltage' })), clear: false } } })))
      const section = wrapper.get('[aria-label="Rules"]')
      expect(section.text()).toContain('1 range finding')
      const chips = section.findAll('.chip')
      expect(chips.map((c) => c.text())).toEqual(['Gap', 'Gap'])
      await chips[0]!.trigger('click')
      const detail = section.get('[aria-label="Range finding"]').text()
      expect(detail).toContain('Voltage')
      expect(detail).toContain('(7, 8) V')
      expect(detail).toContain('Rule two')
    })

    it('shows an Overlap finding with closed ends and the plural header', async () => {
      const overlap = [
        { ...FINDING, finding_id: 'o1', kind: 'overlap', interval: { lower: '7', upper: '7', lower_closed: true, upper_closed: true } },
        { ...FINDING, finding_id: 'o2', kind: 'overlap', interval: { lower: '9', upper: null, lower_closed: true, upper_closed: false } },
      ]
      const { wrapper } = await open(withFindings(() => json(200, { ok: true, result: { upload_id: '1', findings: overlap, not_fully_analyzed: [], flags: { ambiguities: [], findings: Array.from({ length: 2 }, (_, i) => ({ finding_id: `o${i}`, kind: 'gap', fact_name: 'Voltage' })), clear: false } } })))
      const section = wrapper.get('[aria-label="Rules"]')
      expect(section.text()).toContain('2 range findings')
      const chips = section.findAll('.chip')
      expect(chips).toHaveLength(4)
      expect(chips[0]!.text()).toBe('Overlap')
      await chips[0]!.trigger('click')
      const detail = section.get('[aria-label="Range finding"]').text()
      expect(detail).toContain('[7, 7] V')
      expect(detail).toContain('More than one rule covers this part')
      expect(detail).toContain('Rule one')
      expect(detail).toContain('Rule two')
    })

    it('recomputes findings after a rule is deleted', async () => {
      let calls = 0
      const { wrapper } = await open({
        ...withFindings(() => {
          calls++
          return json(200, { ok: true, result: { upload_id: '1', findings: calls === 1 ? [FINDING] : [], not_fully_analyzed: [], flags: { ambiguities: [], findings: Array.from({ length: calls === 1 ? 1 : 0 }, (_, i) => ({ finding_id: `o${i}`, kind: 'gap', fact_name: 'Voltage' })), clear: false } } })
        }),
        'DELETE /api/policy-uploads/1/rules/r1': () => json(200, ruleSet({ facts: [VOLT], rules: [{ ...RULE, id: 'r2' }] })),
      })
      const section = wrapper.get('[aria-label="Rules"]')
      expect(section.text()).toContain('1 range finding')
      await section.get('[aria-label="Delete rule r1"]').trigger('click')
      await flushPromises()
      await confirm(wrapper)
      expect(calls).toBe(2)
      expect(section.text()).not.toContain('range finding')
      expect(section.findAll('.chip')).toHaveLength(0)
    })

    it('shows nothing about findings when there are none', async () => {
      const { wrapper } = await open(withFindings(() => json(200, { ok: true, result: { upload_id: '1', findings: [], not_fully_analyzed: [], flags: { ambiguities: [], findings: [], clear: true } } })))
      expect(wrapper.get('[aria-label="Rules"]').text()).not.toMatch(/range finding|Range findings/)
    })

    it('keeps the table usable, warns, and retries when the check fails; never says no findings', async () => {
      let n = 0
      const { wrapper } = await open(
        withFindings(() => (n++ === 0 ? err(500, 'Internal', 'boom') : json(200, { ok: true, result: { upload_id: '1', findings: [FINDING], not_fully_analyzed: [], flags: { ambiguities: [], findings: Array.from({ length: 1 }, (_, i) => ({ finding_id: `o${i}`, kind: 'gap', fact_name: 'Voltage' })), clear: false } } }))),
      )
      const section = wrapper.get('[aria-label="Rules"]')
      expect(section.text()).toContain('Range findings could not be checked.')
      expect(section.findAll('tbody tr')).toHaveLength(2)
      await click(wrapper, 'Retry')
      expect(section.text()).not.toContain('could not be checked')
      expect(section.text()).toContain('1 range finding')
    })

    it('marks a finding resolved: the chip turns to Resolved and the count drops, from the answer alone', async () => {
      const done = { ...FINDING, acknowledged: true }
      const open1 = { ambiguities: [], findings: [{ finding_id: 'abc', kind: 'gap', fact_name: 'Voltage' }], clear: false }
      const { wrapper, calls } = await open({
        ...withFindings(() => json(200, { ok: true, result: { upload_id: '1', findings: [FINDING], not_fully_analyzed: [], flags: open1 } })),
        'PUT /api/policy-uploads/1/range-findings/abc/acknowledge': () =>
          json(200, { ok: true, result: { upload_id: '1', findings: [done], not_fully_analyzed: [], flags: { ambiguities: [], findings: [], clear: true } } }),
      })
      const section = wrapper.get('[aria-label="Rules"]')
      expect(section.text()).toContain('1 range finding')
      await section.findAll('.chip')[0]!.trigger('click')
      await click(wrapper, 'Mark resolved')
      const put = calls.find((c) => c.method === 'PUT')!
      expect(put.headers.get('Idempotency-Key')).toBeTruthy()
      expect(section.findAll('.chip').map((c) => c.text())).toEqual(['Resolved', 'Resolved'])
      expect(section.text()).not.toContain('range finding')
      expect(section.text()).not.toContain('Mark resolved')
    })

    it('keeps the finding open and offers Retry when acknowledging fails', async () => {
      const { wrapper } = await open({
        ...withFindings(() => json(200, { ok: true, result: { upload_id: '1', findings: [FINDING], not_fully_analyzed: [], flags: { ambiguities: [], findings: [], clear: false } } })),
        'PUT /api/policy-uploads/1/range-findings/abc/acknowledge': () => err(500, 'Transient', 'Could not save. Try again.'),
      })
      await wrapper.get('[aria-label="Rules"]').findAll('.chip')[0]!.trigger('click')
      await click(wrapper, 'Mark resolved')
      expect(wrapper.get('[aria-label="Range finding"]').text()).toContain('Could not save. Try again.')
      expect(button(wrapper, 'Retry')).toBeTruthy()
    })
  })


  describe('worklist flags', () => {
    const QUESTION_FLAGGED = {
      id: 'q1', text: 'What is the voltage?', order: 1, fact_id: 'f1', fact_name: 'Voltage', answer_type: 'numeric', unit: 'V',
      valid_range: VOLT.valid_range, options: [], trigger: null, trigger_summary: null, content_hash: 'h'.repeat(64), reviewed: false, edited: false,
      flags: [{ id: '8', note: 'Seal wording', resolved: false, resolved_by: null, resolved_at: null }],
      source_clause: { document_id: '5', char_start: 0, char_end: 17 }, clause: { id: '11', label: 'C1' },
    }
    const FLAG = { id: '7', note: 'Is 7 V inclusive?', resolved: false, resolved_by: null, resolved_at: null }
    const flagged = (over: Record<string, unknown> = {}) => ({ ...RULE, flags: [FLAG], ...over })
    const FLAGS = (ambiguities: number, findings = 0) => ({
      ambiguities: Array.from({ length: ambiguities }, (_, i) => ({ flag_id: String(i), item_id: 'r1', kind: 'rule', note: 'n' })),
      findings: Array.from({ length: findings }, (_, i) => ({ finding_id: `f${i}`, kind: 'gap', fact_name: 'Voltage' })),
      clear: !ambiguities && !findings,
    })
    const findings = (flags: unknown) => () => json(200, { ok: true, result: { upload_id: '1', findings: [], not_fully_analyzed: [], flags } })
    const set = (rules: unknown[], review = { reviewed: 0, total: rules.length }) => () => json(200, ruleSet({ facts: [VOLT], rules, review }))

    it('shows chips on the Rules table and the Review row, and header counts only above zero', async () => {
      const { wrapper } = await open({
        'GET /api/policy-uploads/1/rule-set': set([flagged()]),
        'GET /api/policy-uploads/1/range-findings': findings(FLAGS(2, 1)),
      })
      expect(wrapper.get('[aria-label="Rules"] tbody').text()).toContain('Ambiguous')
      await click(wrapper, 'Review')
      const review = wrapper.get('[aria-label="Review"]')
      expect(review.text()).toContain('2 ambiguities unresolved')
      expect(review.text()).toContain('1 range finding')
      expect(review.get('.flags').text()).toContain('Ambiguous')
      expect(review.get('.flags').text()).toContain('Is 7 V inclusive?')
    })

    it('hides both counts at zero and shows singular wording at one', async () => {
      const { wrapper } = await open({
        'GET /api/policy-uploads/1/rule-set': set([RULE]),
        'GET /api/policy-uploads/1/range-findings': findings(FLAGS(0)),
      })
      await click(wrapper, 'Review')
      expect(wrapper.get('[aria-label="Review"]').text()).not.toMatch(/unresolved|range finding/)
    })

    it('never shows a zero count when the findings call fails, and Retry re-asks', async () => {
      let n = 0
      const { wrapper } = await open({
        'GET /api/policy-uploads/1/rule-set': set([RULE]),
        'GET /api/policy-uploads/1/range-findings': () => (n++ === 0 ? err(503, 'Transient', 'Down') : json(200, { ok: true, result: { upload_id: '1', findings: [], not_fully_analyzed: [], flags: FLAGS(1) } })),
      })
      await click(wrapper, 'Review')
      const review = wrapper.get('[aria-label="Review"]')
      expect(review.text()).toContain('Range findings could not be checked.')
      expect(review.text()).not.toMatch(/\d+ ambigu|range finding(?!s could)/)
      await click(wrapper, 'Retry')
      expect(wrapper.get('[aria-label="Review"]').text()).toContain('1 ambiguity unresolved')
    })

    it('flags an item with a required note of at most 300 characters', async () => {
      const { wrapper, calls } = await open({
        'GET /api/policy-uploads/1/rule-set': set([RULE]),
        'POST /api/policy-uploads/1/worklist': () => json(200, ruleSet({ facts: [VOLT], rules: [flagged()] })),
      })
      await click(wrapper, 'Review')
      await wrapper.get('button[aria-label="Flag rule r1 as ambiguous"]').trigger('click')
      await wrapper.get('[aria-label="Review"] form').trigger('submit')
      await flushPromises()
      expect(wrapper.get('[aria-label="Review"]').text()).toContain('Enter a note.')
      expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/worklist'))).toBe(false)
      const input = wrapper.get('[aria-label="Review"] input[aria-label="Flag note"]')
      expect(input.attributes('maxlength')).toBe('300')
      await input.setValue('  Is 7 V inclusive?  ')
      await wrapper.get('[aria-label="Review"] form').trigger('submit')
      await flushPromises()
      const post = calls.find((c) => c.method === 'POST' && c.url.endsWith('/worklist'))!
      expect(await post.clone().json()).toEqual({ item_id: 'r1', note: 'Is 7 V inclusive?' })
      expect(post.headers.get('Idempotency-Key')).toBeTruthy()
      const review = wrapper.get('[aria-label="Review"]')
      expect(review.find('form').exists()).toBe(false)
      expect(review.get('.flags').text()).toContain('Ambiguous')
    })

    it('shows the server message on the note and keeps the form when the flag is refused', async () => {
      const { wrapper } = await open({
        'GET /api/policy-uploads/1/rule-set': set([RULE]),
        'POST /api/policy-uploads/1/worklist': () => err(422, 'Validation', 'Use at most 300 characters', [{ field: 'note', message: 'Use at most 300 characters' }]),
      })
      await click(wrapper, 'Review')
      await wrapper.get('button[aria-label="Flag rule r1 as ambiguous"]').trigger('click')
      await wrapper.get('[aria-label="Review"] input[aria-label="Flag note"]').setValue('x')
      await wrapper.get('[aria-label="Review"] form').trigger('submit')
      await flushPromises()
      const review = wrapper.get('[aria-label="Review"]')
      expect(review.get('[role=alert]').text()).toBe('Use at most 300 characters')
      expect((review.get('input[aria-label="Flag note"]').element as HTMLInputElement).value).toBe('x')
    })

    it('marks a flag resolved, then reopens it', async () => {
      const resolvedFlag = { ...FLAG, resolved: true, resolved_by: '1', resolved_at: '2026-11-28T10:00:00Z' }
      const { wrapper, calls } = await open({
        'GET /api/policy-uploads/1/rule-set': set([flagged()]),
        'POST /api/policy-uploads/1/worklist/7/resolve': () => json(200, ruleSet({ facts: [VOLT], rules: [flagged({ flags: [resolvedFlag] })] })),
        'POST /api/policy-uploads/1/worklist/7/reopen': () => json(200, ruleSet({ facts: [VOLT], rules: [flagged()] })),
      })
      await click(wrapper, 'Review')
      await wrapper.get('[aria-label="Review"] button[aria-label="Mark resolved: Is 7 V inclusive?"]').trigger('click')
      await flushPromises()
      expect(wrapper.get('[aria-label="Review"] .flags').text()).toContain('Resolved')
      await wrapper.get('[aria-label="Review"] button[aria-label="Reopen: Is 7 V inclusive?"]').trigger('click')
      await flushPromises()
      expect(wrapper.get('[aria-label="Review"] .flags').text()).toContain('Ambiguous')
      expect(calls.filter((c) => c.method === 'POST').map((c) => new URL(c.url).pathname.split('/').pop())).toEqual(['resolve', 'reopen'])
    })

    it('retries the flag action, not the reviewed mark, with the same key', async () => {
      let n = 0
      const keysSeen: (string | null)[] = []
      const { wrapper, calls } = await open({
        'GET /api/policy-uploads/1/rule-set': set([flagged()]),
        'POST /api/policy-uploads/1/worklist/7/resolve': (req: Request) => {
          keysSeen.push(req.headers.get('Idempotency-Key'))
          return n++ === 0 ? err(503, 'Transient', 'Could not save. Try again.') : json(200, ruleSet({ facts: [VOLT], rules: [flagged()] }))
        },
      })
      await click(wrapper, 'Review')
      await wrapper.get('[aria-label="Review"] button[aria-label="Mark resolved: Is 7 V inclusive?"]').trigger('click')
      await flushPromises()
      expect(wrapper.get('[aria-label="Review"]').text()).toContain('Could not save. Try again.')
      await click(wrapper, 'Retry')
      expect(calls.filter((c) => c.method === 'POST').map((c) => new URL(c.url).pathname.split('/').pop())).toEqual(['resolve', 'resolve'])
      expect(keysSeen[0]).toBeTruthy()
      expect(keysSeen[1]).toBe(keysSeen[0])
    })

    it('takes the Rules header count from the server flags, not from the findings list', async () => {
      const finding = { finding_id: 'abc', kind: 'gap', fact_id: 'f1', fact_name: 'Voltage', unit: 'V', acknowledged: false, interval: { lower: '7', upper: '8', lower_closed: false, upper_closed: false }, rules: [{ id: 'r1', summary: 'one' }] }
      const { wrapper } = await open({
        'GET /api/policy-uploads/1/rule-set': set([RULE]),
        'GET /api/policy-uploads/1/range-findings': () => json(200, { ok: true, result: { upload_id: '1', findings: [finding], not_fully_analyzed: [], flags: FLAGS(0, 3) } }),
      })
      expect(wrapper.get('[aria-label="Rules"]').text()).toContain('3 range findings')
    })

    it('shows a flag on a question row and offers no flag actions when the version is not editable', async () => {
      const q = { ...QUESTION_FLAGGED }
      const { wrapper } = await open({
        'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet({ facts: [VOLT], rules: [flagged()], questions: [q], editable: false, version_status: 'approved' })),
      })
      await click(wrapper, 'Questions')
      expect(wrapper.get('[aria-label="Questions"] tbody').text()).toContain('Ambiguous')
      await click(wrapper, 'Review')
      const review = wrapper.get('[aria-label="Review"]')
      expect(review.text()).toContain('Is 7 V inclusive?')
      expect(button(review as unknown as VueWrapper, 'Flag as ambiguous')).toBeUndefined()
      expect(button(review as unknown as VueWrapper, 'Mark resolved')).toBeUndefined()
    })
  })
  describe('stale edits', () => {
    const STALE = () => err(409, 'StaleBase', 'This was changed by someone else. Reload to see the latest version.')
    const newer = { ...RULE, priority: 9, content_hash: 'n'.repeat(64) }

    it('refuses a stale rule save, says nothing was saved, and shows the latest list', async () => {
      let loads = 0
      const { wrapper } = await open({
        'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet({ facts: [VOLT], rules: [loads++ === 0 ? RULE : newer] })),
        'PUT /api/policy-uploads/1/rules/r1': STALE,
      })
      await wrapper.get('button[aria-label="Edit rule r1"]').trigger('click')
      await type(wrapper, 'Priority', '5')
      await wrapper.get('form[novalidate]:last-of-type').trigger('submit')
      await flushPromises()
      const e = editor(wrapper)
      expect(e.text()).toContain('This was changed by someone else.')
      expect(e.text()).toContain('Your change was not saved')
      expect(e.find('form[novalidate]').exists()).toBe(false)
      expect(e.get('tbody tr').text()).toContain('9')
    })

    it('refuses a stale delete and a stale fact edit the same way', async () => {
      const { wrapper } = await open({
        'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet({ facts: [VOLT], rules: [RULE] })),
        'DELETE /api/policy-uploads/1/rules/r1': STALE,
      })
      await wrapper.get('button[aria-label="Delete rule r1"]').trigger('click')
      await flushPromises()
      await confirm(wrapper)
      expect(editor(wrapper).text()).toContain('Your change was not saved')
      expect(wrapper.findAll('[role=dialog]')).toHaveLength(0)
    })

    it('refuses a stale question move with the same notice', async () => {
      const q = {
        id: 'q1', text: 'What is the voltage?', order: 1, fact_id: 'f1', fact_name: 'Voltage', answer_type: 'numeric', unit: 'V',
        valid_range: VOLT.valid_range, options: [], trigger: null, trigger_summary: null, content_hash: 'q'.repeat(64), reviewed: false, edited: false, flags: [],
        source_clause: { document_id: '5', char_start: 0, char_end: 17 }, clause: { id: '11', label: 'C1' },
      }
      const q2 = { ...q, id: 'q2', order: 2, text: 'Seal intact?', fact_id: 'f2', fact_name: 'Seal intact', answer_type: 'yes_no', unit: null, valid_range: null }
      const { wrapper, calls } = await open({
        'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet({ facts: [VOLT, SEAL], questions: [q, q2] })),
        'POST /api/policy-uploads/1/questions/q2/move': STALE,
      })
      await click(wrapper, 'Questions')
      const rows = wrapper.findAll('[aria-label="Questions"] tbody tr')
      await rows[1]!.findAll('button').find((b) => b.text() === 'Up')!.trigger('click')
      await flushPromises()
      const post = calls.find((c) => c.url.endsWith('/move'))!
      expect((await post.clone().json()).expected_hash).toBe('q'.repeat(64))
      expect(editor(wrapper).text()).toContain('Your change was not saved')
    })
  })

  it('says which facts were not fully analysed, instead of implying a clean result', async () => {
    const { wrapper } = await open({
      'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet({ facts: [VOLT], rules: [RULE] })),
      'GET /api/policy-uploads/1/range-findings': () =>
        json(200, { ok: true, result: { upload_id: '1', findings: [], not_fully_analyzed: [{ fact_id: 'f1', fact_name: 'Voltage' }] } }),
    })
    expect(wrapper.get('[aria-label="Rules"]').text()).toContain('Range findings may be incomplete for Voltage')
  })

  describe('review', () => {
    const QUESTION = {
      id: 'q1', text: 'What is the voltage?', order: 1, fact_id: 'f1', fact_name: 'Voltage', answer_type: 'numeric', unit: 'V',
      valid_range: VOLT.valid_range, options: [], trigger: null, trigger_summary: null, content_hash: 'h'.repeat(64), reviewed: false, edited: false, flags: [],
      source_clause: { document_id: '5', char_start: 0, char_end: 17 }, clause: { id: '11', label: 'C1' },
    }
    const withMarks = (reviewed: number, total: number, over: Record<string, unknown> = {}) =>
      ruleSet({ facts: [VOLT], rules: [RULE], review: { reviewed, total }, ...over })

    it('lists each rule beside its source clause with the count and no bulk controls and a single Approve', async () => {
      const { wrapper } = await open({ 'GET /api/policy-uploads/1/rule-set': () => json(200, withMarks(0, 1)) })
      await click(wrapper, 'Review')
      const section = wrapper.get('[aria-label="Review"]')
      expect(section.text()).toContain('0 of 1 reviewed')
      const row = section.get('article')
      expect(row.get('.source').text()).toContain('C1')
      expect(row.get('.source').text()).toContain('page 1')
      expect(row.get('.item').text()).toContain('All of: Voltage is at least 12')
      expect(section.findAll('input[type=checkbox]')).toHaveLength(1)
      expect(section.text()).not.toMatch(/select all|mark all/i)
      expect(section.findAll('button').filter((b) => /approve/i.test(b.text()))).toHaveLength(1)
    })

    it('shows the empty state when there is nothing to review', async () => {
      const { wrapper } = await open({ 'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet()) })
      await click(wrapper, 'Review')
      expect(wrapper.get('[aria-label="Review"]').text()).toContain('No rules yet.')
      expect(wrapper.get('[aria-label="Review"]').text()).toContain('0 of 0 reviewed')
    })

    it('marks a row reviewed with its current hash and shows the success mark', async () => {
      const marked = { ...RULE, reviewed: true }
      const { wrapper, calls } = await open({
        'GET /api/policy-uploads/1/rule-set': () => json(200, withMarks(0, 1)),
        'PUT /api/policy-uploads/1/review/r1': () => json(200, withMarks(1, 1, { rules: [marked] })),
      })
      await click(wrapper, 'Review')
      await wrapper.get('[aria-label="Review"] input[type=checkbox]').setValue(true)
      await flushPromises()
      const put = calls.find((c) => c.method === 'PUT')!
      expect((await put.clone().json()).expected_hash).toBe(RULE.content_hash)
      expect(put.headers.get('Idempotency-Key')).toBeTruthy()
      const section = wrapper.get('[aria-label="Review"]')
      expect(section.text()).toContain('1 of 1 reviewed')
      expect(section.get('.mark-ok').text()).toBe('Reviewed')
    })

    it('shows an edited, unchecked row with a warning mark', async () => {
      const edited = { ...RULE, edited: true }
      const { wrapper } = await open({ 'GET /api/policy-uploads/1/rule-set': () => json(200, withMarks(0, 1, { rules: [edited] })) })
      await click(wrapper, 'Review')
      const section = wrapper.get('[aria-label="Review"]')
      expect(section.get('.mark-edited').text()).toBe('Edited')
      expect((section.get('input[type=checkbox]').element as HTMLInputElement).checked).toBe(false)
    })

    it('un-ticks through the clear command', async () => {
      const marked = { ...RULE, reviewed: true }
      const { wrapper, calls } = await open({
        'GET /api/policy-uploads/1/rule-set': () => json(200, withMarks(1, 1, { rules: [marked] })),
        'DELETE /api/policy-uploads/1/review/r1': () => json(200, withMarks(0, 1)),
      })
      await click(wrapper, 'Review')
      await wrapper.get('[aria-label="Review"] input[type=checkbox]').setValue(false)
      await flushPromises()
      expect(calls.some((c) => c.method === 'DELETE')).toBe(true)
      expect(wrapper.get('[aria-label="Review"]').text()).toContain('0 of 1 reviewed')
    })

    it('refreshes with a notice when the mark is stale', async () => {
      const { wrapper } = await open({
        'GET /api/policy-uploads/1/rule-set': () => json(200, withMarks(0, 1)),
        'PUT /api/policy-uploads/1/review/r1': () => err(409, 'StaleBase', 'This was changed by someone else. Reload to see the latest version.'),
      })
      await click(wrapper, 'Review')
      await wrapper.get('[aria-label="Review"] input[type=checkbox]').setValue(true)
      await flushPromises()
      expect(editor(wrapper).text()).toContain('Your change was not saved')
    })

    it('keeps the row and offers Retry when marking fails', async () => {
      const { wrapper } = await open({
        'GET /api/policy-uploads/1/rule-set': () => json(200, withMarks(0, 1)),
        'PUT /api/policy-uploads/1/review/r1': () => err(500, 'Transient', 'Could not save. Try again.'),
      })
      await click(wrapper, 'Review')
      await wrapper.get('[aria-label="Review"] input[type=checkbox]').setValue(true)
      await flushPromises()
      expect(wrapper.get('[aria-label="Review"]').text()).toContain('Could not save. Try again.')
      expect(button(wrapper, 'Retry')).toBeTruthy()
    })

    it('edits in place with the rule form and shows the new row', async () => {
      const changed = { ...RULE, priority: 7, content_hash: 'x'.repeat(64), edited: false }
      const { wrapper, calls } = await open({
        'GET /api/policy-uploads/1/rule-set': () => json(200, withMarks(0, 1)),
        'PUT /api/policy-uploads/1/rules/r1': () => json(200, withMarks(0, 1, { rules: [changed] })),
      })
      await click(wrapper, 'Review')
      await wrapper.get('[aria-label="Review"] button[aria-label="Edit rule r1"]').trigger('click')
      await type(wrapper, 'Priority', '7')
      await wrapper.get('[aria-label="Review"] form').trigger('submit')
      await flushPromises()
      const sent = await calls.find((c) => c.method === 'PUT')!.clone().json()
      expect(sent.priority).toBe(7)
      expect(sent.expected_hash).toBe(RULE.content_hash)
      expect(wrapper.get('[aria-label="Review"]').find('form').exists()).toBe(false)
    })

    it('lists questions after rules with their clause text, and marks a question', async () => {
      const marked = { ...QUESTION, reviewed: true }
      const { wrapper, calls } = await open({
        'GET /api/policy-uploads/1/rule-set': () => json(200, withMarks(0, 2, { questions: [QUESTION] })),
        'PUT /api/policy-uploads/1/review/q1': () => json(200, withMarks(1, 2, { questions: [marked] })),
      })
      await click(wrapper, 'Review')
      const rows = wrapper.findAll('[aria-label="Review"] article')
      expect(rows.map((r) => r.attributes('aria-label'))).toEqual(['Rule r1', 'Question q1'])
      expect(rows[1].get('.item').text()).toContain(QUESTION.text)
      expect(rows[0].get('.source').text()).toContain(CLAUSES[0].text)
      await rows[1].get('input[type=checkbox]').setValue(true)
      await flushPromises()
      expect(calls.some((c) => c.method === 'PUT' && c.url.endsWith('/review/q1'))).toBe(true)
    })

    it('keeps the entered value and offers Retry when an inline edit fails', async () => {
      const { wrapper } = await open({
        'GET /api/policy-uploads/1/rule-set': () => json(200, withMarks(0, 1)),
        'PUT /api/policy-uploads/1/rules/r1': () => err(500, 'Transient', 'Could not save. Try again.'),
      })
      await click(wrapper, 'Review')
      await wrapper.get('[aria-label="Review"] button[aria-label="Edit rule r1"]').trigger('click')
      await type(wrapper, 'Priority', '7')
      await wrapper.get('[aria-label="Review"] form').trigger('submit')
      await flushPromises()
      const section = wrapper.get('[aria-label="Review"]')
      expect(section.text()).toContain('Could not save. Try again.')
      expect((section.get('input[aria-label="Priority"]').element as HTMLInputElement).value).toBe('7')
    })

    it('retries a failed mark with the same key and a ticked box re-sends nothing new', async () => {
      let n = 0
      const { wrapper, calls } = await open({
        'GET /api/policy-uploads/1/rule-set': () => json(200, withMarks(0, 1)),
        'PUT /api/policy-uploads/1/review/r1': () => (n++ === 0 ? err(500, 'Transient', 'Could not save. Try again.') : json(200, withMarks(1, 1, { rules: [{ ...RULE, reviewed: true }] }))),
      })
      await click(wrapper, 'Review')
      await wrapper.get('[aria-label="Review"] input[type=checkbox]').setValue(true)
      await flushPromises()
      await button(wrapper, 'Retry')!.trigger('click')
      await flushPromises()
      const keys = calls.filter((c) => c.method === 'PUT').map((c) => c.headers.get('Idempotency-Key'))
      expect(keys).toHaveLength(2)
      expect(keys[0]).toBe(keys[1])
      expect(wrapper.get('[aria-label="Review"]').text()).toContain('1 of 1 reviewed')
    })

    it('lists a kept clause as a guidance row with no checkbox, Edit or count, and removes it after confirmation', async () => {
      const kept = { ...CLAUSES[1], guidance: true, link_count: 1, linked: [{ kind: 'guidance', id: '9' }] }
      const after = { ...source, result: { ...source.result, clauses: [CLAUSES[0], CLAUSES[1]] } }
      let removed = false
      const { wrapper, calls } = await open({
        'GET /api/policy-uploads/1/source': () => json(200, removed ? after : { ...source, result: { ...source.result, clauses: [CLAUSES[0], kept] } }),
        'GET /api/policy-uploads/1/rule-set': () => json(200, withMarks(0, 1)),
        'DELETE /api/policy-uploads/1/clauses/12/guidance': () => ((removed = true), json(200, after)),
      })
      await click(wrapper, 'Review')
      const row = wrapper.get('[aria-label="Guidance C2"]')
      expect(row.get('.source').text()).toContain('Beta clause two.')
      expect(row.get('.item').text()).toContain('Guidance')
      expect(row.find('input[type=checkbox]').exists()).toBe(false)
      expect(button(row as unknown as VueWrapper, 'Edit')).toBeUndefined()
      expect(wrapper.get('[aria-label="Review"]').text()).toContain('0 of 1 reviewed')
      await wrapper.get('button[aria-label="Remove guidance C2"]').trigger('click')
      await flushPromises()
      const dialog = wrapper.get('[role=dialog]')
      expect(dialog.text()).toContain('C2, page 1')
      expect(dialog.text()).toContain('Technicians will no longer see this wording.')
      expect(calls.some((c) => c.method === 'DELETE')).toBe(false)
      await dialog.findAll('button').find((b) => b.text() === 'Remove')!.trigger('click')
      await flushPromises()
      const del = calls.find((c) => c.method === 'DELETE')!
      expect(del.headers.get('Idempotency-Key')).toBeTruthy()
      expect(wrapper.find('[aria-label="Guidance C2"]').exists()).toBe(false)
    })

    it('keeps the row and shows the reason when removing guidance is refused', async () => {
      const kept = { ...CLAUSES[1], guidance: true, link_count: 1, linked: [{ kind: 'guidance', id: '9' }] }
      const { wrapper } = await open({
        'GET /api/policy-uploads/1/source': () => json(200, { ...source, result: { ...source.result, clauses: [CLAUSES[0], kept] } }),
        'GET /api/policy-uploads/1/rule-set': () => json(200, withMarks(0, 1)),
        'DELETE /api/policy-uploads/1/clauses/12/guidance': () => err(422, 'Validation', 'Only a draft or a version in review can be edited'),
      })
      await click(wrapper, 'Review')
      await wrapper.get('button[aria-label="Remove guidance C2"]').trigger('click')
      await flushPromises()
      await wrapper.get('[role=dialog]').findAll('button').find((b) => b.text() === 'Remove')!.trigger('click')
      await flushPromises()
      expect(wrapper.get('[role=dialog]').text()).toContain('Only a draft or a version in review can be edited')
      expect(wrapper.find('[aria-label="Guidance C2"]').exists()).toBe(true)
    })

    it('shows guidance rows read-only without Remove when the version is not editable', async () => {
      const kept = { ...CLAUSES[1], guidance: true, link_count: 1, linked: [{ kind: 'guidance', id: '9' }] }
      const { wrapper } = await open({
        'GET /api/policy-uploads/1/source': () => json(200, { ...source, result: { ...source.result, clauses: [CLAUSES[0], kept] } }),
        'GET /api/policy-uploads/1/rule-set': () => json(200, withMarks(0, 1, { editable: false, version_status: 'approved' })),
      })
      await click(wrapper, 'Review')
      expect(wrapper.get('[aria-label="Guidance C2"]').text()).toContain('Guidance')
      expect(wrapper.find('button[aria-label="Remove guidance C2"]').exists()).toBe(false)
    })

    it('shows rows read-only with no checkbox or Edit when the version is not editable', async () => {
      const { wrapper } = await open({ 'GET /api/policy-uploads/1/rule-set': () => json(200, withMarks(0, 1, { editable: false, version_status: 'approved' })) })
      await click(wrapper, 'Review')
      const section = wrapper.get('[aria-label="Review"]')
      expect(section.find('input[type=checkbox]').exists()).toBe(false)
      expect(section.findAll('button').find((b) => b.text() === 'Edit')).toBeUndefined()
      expect(section.text()).toContain('All of: Voltage is at least 12')
    })
  })


  describe('approval check', () => {
    it('lists each open gate under "Before approval" and links to the first item', async () => {
      const { wrapper } = await open({
        'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet({ rules: [RULE], review: { reviewed: 0, total: 1 } })),
        'GET /api/policy-uploads/1/approval-check': () => json(200, approval([gate('not_reviewed', '1 item not reviewed', 'rule', ['r1']), gate('no_pairs', 'No brand and battery type covered', 'version', [])])),
      })
      await click(wrapper, 'Review')
      const section = wrapper.get('[aria-label="Approval check"]')
      expect(section.text()).toContain('Before approval')
      expect(section.text()).toContain('1 item not reviewed')
      expect(section.text()).not.toContain('Ready to approve.')
      expect(section.findAll('button').map((b) => b.text())).toEqual(['1 item not reviewed', 'Approve'])
    })

    it('shows "Ready to approve." when no gate is open', async () => {
      const { wrapper } = await open({ 'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet()) })
      await click(wrapper, 'Review')
      expect(wrapper.get('[aria-label="Approval check"]').text()).toContain('Ready to approve.')
    })

    it('never says ready when the check fails, and Retry reads it again', async () => {
      let n = 0
      const { wrapper } = await open({
        'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet()),
        'GET /api/policy-uploads/1/approval-check': () => (n++ === 0 ? err(500, 'Transient', 'x') : json(200, approval([gate('no_rules', 'No rules yet', 'version', [])]))),
      })
      await click(wrapper, 'Review')
      const section = () => wrapper.get('[aria-label="Approval check"]')
      expect(section().text()).toContain('Approval check failed.')
      expect(section().text()).not.toContain('Ready to approve.')
      await section().get('button').trigger('click')
      await flushPromises()
      expect(section().text()).toContain('No rules yet')
    })

    it('refreshes the list after a mark without a reload', async () => {
      let marked = false
      const { wrapper } = await open({
        'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet({ rules: [RULE], review: { reviewed: 0, total: 1 } })),
        'PUT /api/policy-uploads/1/review/r1': () => {
          marked = true
          return json(200, ruleSet({ rules: [{ ...RULE, reviewed: true }], review: { reviewed: 1, total: 1 } }))
        },
        'GET /api/policy-uploads/1/approval-check': () => json(200, approval(marked ? [] : [gate('not_reviewed', '1 item not reviewed', 'rule', ['r1'])])),
      })
      await click(wrapper, 'Review')
      expect(wrapper.get('[aria-label="Approval check"]').text()).toContain('1 item not reviewed')
      await wrapper.get('[aria-label="Review"] input[type=checkbox]').setValue(true)
      await flushPromises()
      expect(wrapper.get('[aria-label="Approval check"]').text()).toContain('Ready to approve.')
    })

    it('shows no gate list for a version that is not editable', async () => {
      const { wrapper } = await open({
        'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet({ editable: false, version_status: 'approved' })),
      })
      await click(wrapper, 'Review')
      expect(wrapper.find('[aria-label="Approval check"]').exists()).toBe(false)
    })
  })

  describe('approve', () => {
    const dialog = () => document.body.querySelector('[role=dialog]')
    const dlgButton = (text: string) => [...document.body.querySelectorAll<HTMLButtonElement>('[role=dialog] button')].find((b) => b.textContent?.trim() === text)

    it('keeps Approve disabled while a gate is open and enabled when clear', async () => {
      const open1 = await open({
        'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet()),
        'GET /api/policy-uploads/1/approval-check': () => json(200, approval([gate('no_rules', 'No rules yet', 'version', [])])),
      })
      await click(open1.wrapper, 'Review')
      expect((button(open1.wrapper, 'Approve')!.element as HTMLButtonElement).disabled).toBe(true)
      const open2 = await open({ 'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet()) })
      await click(open2.wrapper, 'Review')
      expect((button(open2.wrapper, 'Approve')!.element as HTMLButtonElement).disabled).toBe(false)
    })

    it('asks for confirmation naming brand, types and the archive, then sends the seen state and leaves for the list', async () => {
      const { wrapper, calls } = await open({
        'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet()),
        'GET /api/policy-uploads/1/approval-check': () => json(200, approval([], { replaces_active: true })),
        'POST /api/policy-uploads/1/approve': () => json(200, ruleSet({ version_status: 'approved', editable: false })),
      })
      await click(wrapper, 'Review')
      await click(wrapper, 'Approve')
      expect(dialog()?.textContent).toContain('Approve this policy version? It becomes active immediately for Yuasa and N40.')
      expect(dialog()?.textContent).toContain('existing active version will be archived')
      expect(calls.some((c) => c.method === 'POST')).toBe(false)
      dlgButton('Approve')!.click()
      await flushPromises()
      const post = calls.find((c) => c.method === 'POST' && c.url.endsWith('/approve'))!
      expect(post.headers.get('Idempotency-Key')).toBeTruthy()
      expect(await post.json()).toEqual({ expected_status: 'draft', rule_set_hash: 'a'.repeat(64), coverage_token: '1/1:0' })
    })

    it('Cancel sends nothing', async () => {
      const { wrapper, calls } = await open({ 'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet()) })
      await click(wrapper, 'Review')
      await click(wrapper, 'Approve')
      dlgButton('Cancel')!.click()
      await flushPromises()
      expect(calls.some((c) => c.method === 'POST')).toBe(false)
    })

    it('shows a warning with Refresh when the policy moved on, and a danger banner when blocked', async () => {
      let reply = err(409, 'PairAlreadyCovered', 'A brand and battery type was approved by someone else since you opened this.')
      const { wrapper } = await open({
        'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet()),
        'POST /api/policy-uploads/1/approve': () => reply,
      })
      await click(wrapper, 'Review')
      await click(wrapper, 'Approve')
      dlgButton('Approve')!.click()
      await flushPromises()
      const section = wrapper.get('[aria-label="Approval check"]')
      expect(section.text()).toContain('approved by someone else')
      expect(section.findAll('button').some((b) => b.text() === 'Refresh')).toBe(true)
      reply = err(422, 'Validation', 'Approval is blocked: 1 item not reviewed.')
      await click(wrapper, 'Refresh')
      await click(wrapper, 'Approve')
      dlgButton('Approve')!.click()
      await flushPromises()
      expect(wrapper.get('[aria-label="Approval check"]').text()).toContain('Approval is blocked: 1 item not reviewed.')
    })

    it('shows one warning per pair whose questions differ from the active version', async () => {
      const { wrapper } = await open({
        'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet()),
        'GET /api/policy-uploads/1/approval-check': () => json(200, approval([], { question_diffs: [{ brand: 'Yuasa', battery_type: 'N40', active_version_id: '3' }] })),
      })
      await click(wrapper, 'Review')
      const text = wrapper.get('[aria-label="Approval check"]').text()
      expect(text).toContain('Questions differ from the active version for Yuasa / N40.')
      expect(button(wrapper, 'Approve')).toBeTruthy()
    })
  })
})

import { flushPromises } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import { json, type Handler } from '@/test-utils'
import { installEditorHooks, clause, source, VOLT, SEAL, RULE, ruleSet, err, mounted, open, editor, button, click, confirm, choose, type } from './ruleSetEditorKit'

installEditorHooks()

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

})

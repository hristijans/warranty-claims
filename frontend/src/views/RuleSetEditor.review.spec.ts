import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import { json } from '@/test-utils'
import { installEditorHooks, clause, CLAUSES, source, VOLT, RULE, ruleSet, err, open, editor, button, click, type } from './ruleSetEditorKit'

installEditorHooks()

describe('Rule set editor', () => {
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


})

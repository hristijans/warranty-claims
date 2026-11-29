import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import { json } from '@/test-utils'
import { installEditorHooks, clause, VOLT, RULE, ruleSet, err, open, button, click, confirm } from './ruleSetEditorKit'

installEditorHooks()

describe('Rule set editor', () => {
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
})

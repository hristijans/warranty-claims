import { describe, expect, it } from 'vitest'

import { json } from '@/test-utils'
import { flushPromises } from '@vue/test-utils'

import { installEditorHooks, RULE, VOLT, ruleSet, open, editor, click } from './ruleSetEditorKit'

installEditorHooks()

const drafted = (over: Record<string, unknown> = {}) => ({ ...RULE, drafted_by_ai: true, ai_edited: false, ...over })
const withDraft = (status: string, mode: string | null = 'full', over: Record<string, unknown> = {}) =>
  ruleSet({ facts: [VOLT], rules: [drafted()], review: { reviewed: 0, total: 1 }, draft: { status, number: 1, mode, embedding_model: null }, ...over })

describe('Rule set editor', () => {
  describe('AI draft', () => {
    it('labels an AI-drafted row, keeps the label with an edited mark, and shows the mode', async () => {
      const { wrapper } = await open({
        'GET /api/policy-uploads/1/rule-set': () => json(200, withDraft('succeeded', 'full', { rules: [drafted({ ai_edited: true })] })),
      })
      await click(wrapper, 'Review')
      const section = wrapper.get('[aria-label="Review"]')
      expect(section.get('.mark-ai').text()).toBe('Drafted by AI · edited')
      expect(section.text()).toContain('Drafted in full-policy mode')
      expect((section.get('input[type=checkbox]').element as HTMLInputElement).checked).toBe(false)
    })

    it('shows a plain label for an unedited AI item and names retrieval mode', async () => {
      const { wrapper } = await open({ 'GET /api/policy-uploads/1/rule-set': () => json(200, withDraft('succeeded', 'rag')) })
      await click(wrapper, 'Review')
      const section = wrapper.get('[aria-label="Review"]')
      expect(section.get('.mark-ai').text()).toBe('Drafted by AI')
      expect(section.text()).toContain('Drafted in retrieval mode')
    })

    it('says so when drafting failed, and the Admin can still write by hand', async () => {
      const { wrapper } = await open({ 'GET /api/policy-uploads/1/rule-set': () => json(200, withDraft('failed', null, { rules: [], review: { reviewed: 0, total: 0 } })) })
      expect(editor(wrapper).text()).toContain('Drafting failed. Write the rules by hand.')
      expect(wrapper.findAll('button').some((b) => /add rule|new rule/i.test(b.text()))).toBe(true)
    })

    it('shows a running notice and no Draft again button while a run is open', async () => {
      const { wrapper } = await open({ 'GET /api/policy-uploads/1/rule-set': () => json(200, withDraft('running', null)) })
      expect(editor(wrapper).text()).toContain('Drafting is running.')
      await click(wrapper, 'Review')
      expect(wrapper.findAll('button').some((b) => b.text() === 'Draft again')).toBe(false)
    })

    it('has no AI controls for a version that was never drafted', async () => {
      const { wrapper } = await open({ 'GET /api/policy-uploads/1/rule-set': () => json(200, ruleSet({ facts: [VOLT], rules: [RULE], review: { reviewed: 0, total: 1 } })) })
      await click(wrapper, 'Review')
      expect(wrapper.text()).not.toContain('Drafted by AI')
      expect(wrapper.findAll('button').some((b) => b.text() === 'Draft again')).toBe(false)
    })

    it('asks first, then starts a new run and shows its result', async () => {
      const { wrapper, calls } = await open({
        'GET /api/policy-uploads/1/rule-set': () => json(200, withDraft('succeeded')),
        'POST /api/policy-uploads/1/draft-again': () => json(200, withDraft('running', null, { rules: [], review: { reviewed: 0, total: 0 } })),
      })
      await click(wrapper, 'Review')
      await click(wrapper, 'Draft again')
      expect(document.body.textContent).toContain('Unreviewed AI-drafted items may be replaced')
      expect(calls.some((c) => c.method === 'POST')).toBe(false)
      await wrapper.findAll('[role=dialog] button').find((b) => b.text() === 'Draft again')!.trigger('click')
      await flushPromises()
      const post = calls.find((c) => c.method === 'POST')!
      expect(post.url).toContain('/draft-again')
      expect(post.headers.get('Idempotency-Key')).toBeTruthy()
      expect(editor(wrapper).text()).toContain('Drafting is running.')
    })
  })
})

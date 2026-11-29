import { flushPromises } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import { json } from '@/test-utils'
import { installEditorHooks, RULE, ruleSet, approval, gate, err, open, button, click, type } from './ruleSetEditorKit'

installEditorHooks()

describe('Rule set editor', () => {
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

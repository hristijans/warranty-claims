import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { json, mountApp, stubApi, type Handler } from '@/test-utils'

const me = (role: string) => ({ 'GET /api/auth/me': () => json(200, { username: 'u', role }) })
const clause = (id: string, n: number, text: string, start: number, over: Record<string, unknown> = {}) => ({
  id,
  label: `C${n}`,
  page: 1,
  char_start: start,
  char_end: start + text.length,
  text,
  link_count: 0,
  linked: [],
  guidance: false,
  ...over,
})
const source = (clauses: unknown[]) => ({
  ok: true,
  result: {
    document_id: '5',
    editable: true,
    clauses,
    upload: {
      id: '1',
      brand: { id: '1', name: 'Yuasa' },
      battery_types: [{ id: '1', name: 'N40' }, { id: '2', name: 'N50' }],
      status: 'ready_for_review',
    },
  },
})
const A = clause('11', 1, 'Alpha clause one.', 0)
const B = clause('12', 2, 'Beta clause two.', 20)
const err = (status: number, code: string, message: string, details: unknown = null) =>
  json(status, { ok: false, error: { code, message, details } })

const mounted: VueWrapper[] = []
async function open(handlers: Record<string, Handler>, path = '/policies/1', role = 'admin') {
  const calls = stubApi({ ...me(role), ...handlers })
  // Attached: a selection can only be placed in nodes that are in the document.
  const host = document.createElement('div')
  document.body.appendChild(host)
  const m = await mountApp(path, host)
  mounted.push(m.wrapper as VueWrapper)
  return { ...m, calls }
}
const labels = (w: VueWrapper) => w.findAll('.clause-head .mono:first-child').map((h) => h.text())
const button = (w: VueWrapper, text: string) => w.findAll('button').find((b) => b.text() === text)
const click = async (w: VueWrapper, text: string) => {
  const b = button(w, text)
  if (!b) throw new Error(`no button ${text}`)
  await b.trigger('click')
  await flushPromises()
}
/** Puts a collapsed caret inside a clause's text node, as a user click would. */
async function placeCaret(w: VueWrapper, index: number, at: number) {
  const el = w.findAll('.clause-text')[index]!.element
  const range = document.createRange()
  range.setStart(el.firstChild!, at)
  range.collapse(true)
  const sel = window.getSelection()!
  sel.removeAllRanges()
  sel.addRange(range)
  await w.findAll('.clause-text')[index]!.trigger('mouseup')
}

beforeEach(() => {
  document.cookie = 'csrftoken=tok'
})
afterEach(() => {
  mounted.splice(0).forEach((w) => w.unmount())
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})

describe('PolicySourceView', () => {
  it('shows brand, types, status and clauses with label and page', async () => {
    const { wrapper } = await open({ 'GET /api/policy-uploads/1/source': () => json(200, source([A, B])) })
    expect(wrapper.get('h1').text()).toBe('Yuasa')
    expect(wrapper.text()).toContain('N40, N50')
    expect(wrapper.get('.status-badge').text()).toBe('Ready for review')
    expect(labels(wrapper)).toEqual(['C1', 'C2'])
    expect(wrapper.findAll('.clause-head .mono:last-child').map((h) => h.text())).toEqual(['p. 1', 'p. 1'])
    expect(wrapper.findAll('.clause-text').map((t) => t.text())).toEqual(['Alpha clause one.', 'Beta clause two.'])
    expect(wrapper.find('textarea, [contenteditable]').exists()).toBe(false)
  })

  it('shows the no-source state when the policy is not ready', async () => {
    const { wrapper } = await open({ 'GET /api/policy-uploads/1/source': () => json(404, { detail: 'Not Found' }) })
    expect(wrapper.get('.empty-title').text()).toBe('This policy has no source text yet.')
  })

  it('shows a Retry banner on a load failure', async () => {
    let n = 0
    const { wrapper } = await open({
      'GET /api/policy-uploads/1/source': () => (n++ === 0 ? err(503, 'Transient', 'Down') : json(200, source([A]))),
    })
    expect(wrapper.get('[role=alert]').text()).toContain('Down')
    await click(wrapper, 'Retry')
    expect(wrapper.findAll('.clause')).toHaveLength(1)
  })

  it('selecting a clause highlights it, shows linked items and tools', async () => {
    const linked = clause('12', 2, 'Beta clause two.', 20, { link_count: 2, linked: [{ kind: 'rule', id: 'r1' }, { kind: 'question', id: 'q1' }] })
    const { wrapper } = await open({ 'GET /api/policy-uploads/1/source': () => json(200, source([A, linked])) })
    expect(wrapper.text()).toContain('2 linked')
    await wrapper.findAll('.clause-head')[1]!.trigger('click')
    expect(wrapper.findAll('.clause')[1]!.classes()).toContain('clause-selected')
    expect(wrapper.findAll('.linked li').map((l) => l.text())).toEqual(['Rule r1', 'Question q1'])
    expect(button(wrapper, 'Split here')).toBeTruthy()
  })

  it('selects and shows the clause named in the query', async () => {
    const { wrapper } = await open({ 'GET /api/policy-uploads/1/source': () => json(200, source([A, B])) }, '/policies/1?clause=12')
    expect(wrapper.findAll('.clause')[1]!.classes()).toContain('clause-selected')
  })

  it('Split here needs a caret, then sends the stored-text offset with a key', async () => {
    const after = source([clause('11', 1, 'Alpha', 0), clause('13', 3, 'clause one.', 6), B])
    const { wrapper, calls } = await open({
      'GET /api/policy-uploads/1/source': () => json(200, source([A, B])),
      'POST /api/policy-uploads/1/clauses/11/split': () => json(200, after),
    })
    await wrapper.findAll('.clause-head')[0]!.trigger('click')
    expect(button(wrapper, 'Split here')!.attributes('disabled')).toBeDefined()
    await placeCaret(wrapper, 0, 6)
    expect(button(wrapper, 'Split here')!.attributes('disabled')).toBeUndefined()
    await click(wrapper, 'Split here')
    const post = calls.find((c) => c.method === 'POST')!
    expect(await post.clone().json()).toEqual({ offset: 6 })
    expect(post.headers.get('Idempotency-Key')).toBeTruthy()
    expect(post.headers.get('X-CSRFToken')).toBe('tok')
    expect(labels(wrapper)).toEqual(['C1', 'C3', 'C2'])
  })

  it('Merge with next replaces the list; the last clause cannot merge', async () => {
    const merged = source([clause('11', 1, 'Alpha clause one.\n\nBeta clause two.', 0)])
    const { wrapper } = await open({
      'GET /api/policy-uploads/1/source': () => json(200, source([A, B])),
      'POST /api/policy-uploads/1/clauses/11/merge-next': () => json(200, merged),
    })
    await wrapper.findAll('.clause-head')[1]!.trigger('click')
    expect(button(wrapper, 'Merge with next')!.attributes('disabled')).toBeDefined()
    await wrapper.findAll('.clause-head')[0]!.trigger('click')
    await click(wrapper, 'Merge with next')
    expect(wrapper.findAll('.clause')).toHaveLength(1)
  })

  it('a linked clause is refused with the warning and no request', async () => {
    const linked = clause('11', 1, 'Alpha clause one.', 0, { link_count: 3, linked: [] })
    const { wrapper, calls } = await open({ 'GET /api/policy-uploads/1/source': () => json(200, source([linked, B])) })
    await wrapper.findAll('.clause-head')[0]!.trigger('click')
    await click(wrapper, 'Merge with next')
    expect(wrapper.text()).toContain('In use by 3 rules and questions. Unlink them first.')
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('an InUse answer from the server shows the same warning', async () => {
    const { wrapper } = await open({
      'GET /api/policy-uploads/1/source': () => json(200, source([A, B])),
      'POST /api/policy-uploads/1/clauses/11/merge-next': () =>
        err(409, 'InUse', 'In use', { count: 2, things: 'rules and questions' }),
    })
    await wrapper.findAll('.clause-head')[0]!.trigger('click')
    await click(wrapper, 'Merge with next')
    expect(wrapper.get('[role=status]').text()).toContain('In use by 2 rules and questions. Unlink them first.')
    expect(wrapper.findAll('.clause')).toHaveLength(2)
  })

  it('a transient failure keeps the key on retry', async () => {
    let n = 0
    const { wrapper, calls } = await open({
      'GET /api/policy-uploads/1/source': () => json(200, source([A, B])),
      'POST /api/policy-uploads/1/clauses/11/merge-next': () => (n++ === 0 ? err(503, 'Transient', 'Down') : json(200, source([A]))),
    })
    await wrapper.findAll('.clause-head')[0]!.trigger('click')
    await click(wrapper, 'Merge with next')
    expect(wrapper.get('[role=alert]').text()).toContain('Down')
    await wrapper.findAll('.clause-head')[0]!.trigger('click')
    await click(wrapper, 'Merge with next')
    const keys = calls.filter((c) => c.method === 'POST').map((c) => c.headers.get('Idempotency-Key'))
    expect(keys[0]).toBe(keys[1])
  })

  it('a technician is sent to Forbidden', async () => {
    const { router } = await open({}, '/policies/1', 'technician')
    expect(router.currentRoute.value.name).toBe('forbidden')
  })

  it('keeps the caret after the click that follows mouseup, and counts code points', async () => {
    const emoji = clause('11', 1, '\u{1F50B}\u{1F50B} Battery', 0)
    const { wrapper, calls } = await open({
      'GET /api/policy-uploads/1/source': () => json(200, source([emoji, B])),
      'POST /api/policy-uploads/1/clauses/11/split': () => json(200, source([emoji, B])),
    })
    await wrapper.findAll('.clause-head')[0]!.trigger('click')
    await placeCaret(wrapper, 0, 5) // UTF-16 index 5 = after two emoji and a space
    await wrapper.findAll('.clause-text')[0]!.trigger('click')
    expect(button(wrapper, 'Split here')!.attributes('disabled')).toBeUndefined()
    await click(wrapper, 'Split here')
    expect(await calls.find((c) => c.method === 'POST')!.clone().json()).toEqual({ offset: 3 })
  })

  it('reloads the clauses after a Validation rejection', async () => {
    let gets = 0
    const { wrapper } = await open({
      'GET /api/policy-uploads/1/source': () => json(200, source(gets++ === 0 ? [A, B] : [B])),
      'POST /api/policy-uploads/1/clauses/11/merge-next': () => err(422, 'Validation', 'Clause does not exist'),
    })
    await wrapper.findAll('.clause-head')[0]!.trigger('click')
    await click(wrapper, 'Merge with next')
    expect(wrapper.findAll('.clause')).toHaveLength(1)
  })
  describe('guidance', () => {
    const KEPT = clause('12', 2, 'Beta clause two.', 20, { guidance: true, link_count: 1, linked: [{ kind: 'guidance', id: '9' }] })

    it('tags a kept clause and keeps a clause as guidance with one idempotent call', async () => {
      const { wrapper, calls } = await open({
        'GET /api/policy-uploads/1/source': () => json(200, source([A, B])),
        'POST /api/policy-uploads/1/clauses/12/guidance': () => json(200, source([A, KEPT])),
      })
      expect(wrapper.find('.tag').exists()).toBe(false)
      await wrapper.findAll('.clause-head')[1]!.trigger('click')
      await click(wrapper, 'Keep as guidance')
      const post = calls.find((c) => c.method === 'POST')!
      expect(post.headers.get('Idempotency-Key')).toBeTruthy()
      expect(wrapper.get('.tag').text()).toBe('Guidance')
      expect(wrapper.findAll('.linked li').map((l) => l.text())).toEqual(['Guidance'])
      expect(button(wrapper, 'Keep as guidance')).toBeUndefined()
    })

    it('refuses a split on a guidance clause with wording that names guidance', async () => {
      const { wrapper, calls } = await open({ 'GET /api/policy-uploads/1/source': () => json(200, source([A, KEPT])) })
      await wrapper.findAll('.clause-head')[1]!.trigger('click')
      await placeCaret(wrapper, 1, 4)
      await click(wrapper, 'Split here')
      expect(wrapper.text()).toContain('In use by 1 guidance. Remove the guidance on the Review tab first.')
      expect(calls.some((c) => c.method === 'POST')).toBe(false)
    })

    it('does not offer Keep as guidance on a version that cannot be edited', async () => {
      const locked = { ...source([A, B]), result: { ...source([A, B]).result, editable: false } }
      const { wrapper } = await open({ 'GET /api/policy-uploads/1/source': () => json(200, locked) })
      await wrapper.findAll('.clause-head')[1]!.trigger('click')
      expect(button(wrapper, 'Keep as guidance')).toBeUndefined()
      expect(button(wrapper, 'Split here')).toBeTruthy()
    })

    it('shows the failure banner when keeping is refused', async () => {
      const { wrapper } = await open({
        'GET /api/policy-uploads/1/source': () => json(200, source([A, B])),
        'POST /api/policy-uploads/1/clauses/12/guidance': () => err(422, 'Validation', 'Only a draft or a version in review can be edited'),
        'GET /api/policy-uploads/1/rule-set': () => err(404, 'NotFound', 'x'),
      })
      await wrapper.findAll('.clause-head')[1]!.trigger('click')
      await click(wrapper, 'Keep as guidance')
      expect(wrapper.text()).toContain('Only a draft or a version in review can be edited')
    })
  })

})

import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import PrimeVue from 'primevue/config'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { parseFrames } from '@/api/chat'
import { primeVueOptions } from '@/theme/graphite'
import { json, stubApi } from '@/test-utils'

import ChatPanel from './ChatPanel.vue'

const mounted: VueWrapper[] = []
afterEach(() => {
  mounted.splice(0).forEach((w) => w.unmount())
  vi.unstubAllGlobals()
})

const QUESTION = { id: 'q1', text: 'Is the case swollen?', type: 'boolean', unit: null, help: null, options: [] }
const state = (over: Record<string, unknown> = {}) => ({
  inspection_id: '4', claim_id: '9', answer_seq: 0, editable: true, answered: [], done: false, current: QUESTION, ...over,
})
const PROPOSAL = {
  id: '11', inspection_id: '4', question_id: 'q1', question_text: 'Is the case swollen?', fact_id: 'swollen', value: false,
  unit: null, status: 'pending', normalized_value_hash: 'h1', answer_seq: 0,
}
const frame = (event: Record<string, unknown>, id?: number) =>
  `${id ? `id: ${id}\n` : ''}event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`
const agent = (id: string, text: string, role = 'agent') => ({ type: 'agent_message', message_id: id, role, text })

/** A stream the test feeds by hand. */
function liveStream() {
  const enc = new TextEncoder()
  let controller!: ReadableStreamDefaultController<Uint8Array>
  const body = new ReadableStream<Uint8Array>({ start: (c) => (controller = c) })
  return {
    response: () => new Response(body, { status: 200, headers: { 'content-type': 'text/event-stream' } }),
    push: async (text: string) => {
      controller.enqueue(enc.encode(text))
      await flushPromises()
      await new Promise((r) => setTimeout(r, 0))
      await flushPromises()
    },
  }
}

async function open(extra: Record<string, () => Response | Promise<Response>> = {}, stateBody = state()) {
  const stream = liveStream()
  const calls = stubApi({
    'GET /api/inspections/4/state': () => json(200, { ok: true, result: stateBody }),
    'POST /api/inspections/4/chat-token': () => json(200, { ok: true, result: { token: 'tok', expires_at: '' } }),
    'GET /chat/4/stream': stream.response,
    'POST /chat/4/messages': () => json(202, { message_id: 'x', duplicate: false }),
    'POST /chat/4/resume': () => json(202, { resumed: true }),
    'POST /chat/4/reject': () => json(202, { resumed: true }),
    ...extra,
  })
  const wrapper = mount(ChatPanel, { props: { inspectionId: '4' }, global: { plugins: [[PrimeVue, primeVueOptions]] } })
  mounted.push(wrapper as VueWrapper)
  await flushPromises()
  return { wrapper: wrapper as VueWrapper, stream, calls }
}
const button = (w: VueWrapper, label: string) => w.findAll('button').find((b) => b.text() === label)

describe('parseFrames', () => {
  it('splits complete frames and keeps the unfinished rest', () => {
    const { frames, rest } = parseFrames(`${frame(agent('a', 'Hi'), 1)}id: 2\nevent: typing\ndata: {"type":"typ`)
    expect(frames).toHaveLength(1)
    expect(frames[0]!.id).toBe(1)
    expect(rest).toContain('"type":"typ')
  })
})

describe('ChatPanel', () => {
  it('sends the token, shows the first question in an agent bubble, and the placeholder', async () => {
    const { wrapper, stream, calls } = await open()
    await stream.push(frame(agent('q-4-q1-0', 'Is the case swollen?'), 1))
    const request = calls.find((c) => c.url.endsWith('/chat/4/stream'))!
    expect(request.headers.get('Authorization')).toBe('Bearer tok')
    expect(wrapper.get('.bubble.agent').text()).toBe('Is the case swollen?')
    expect(wrapper.get('input').attributes('placeholder')).toBe('Type an answer...')
    expect(wrapper.text()).toContain('0 answered')
  })

  it('disables the input while the assistant replies and shows the technician bubble', async () => {
    const { wrapper, stream, calls } = await open()
    await stream.push(frame(agent('q-4-q1-0', 'Is the case swollen?'), 1))
    await wrapper.get('input').setValue('no')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const post = calls.find((c) => c.url.endsWith('/messages'))!
    expect(await post.clone().json()).toMatchObject({ text: 'no' })
    expect(wrapper.get('.bubble.technician').text()).toBe('no')
    expect(wrapper.get('input').attributes('disabled')).toBeDefined()
    await stream.push(frame(agent('reask-1', 'I need an answer to this question: Is the case swollen?'), 3))
    expect(wrapper.get('input').attributes('disabled')).toBeUndefined()
  })

  it('shows the stored value with Confirm and Reject, and confirms once', async () => {
    let confirmed = 0
    const { wrapper, stream, calls } = await open({
      'GET /api/proposals/11': () => json(200, { ok: true, result: PROPOSAL }),
      'POST /api/proposals/11/confirm': () => {
        confirmed += 1
        return json(200, { ok: true, result: { ...PROPOSAL, status: 'confirmed' } })
      },
    })
    await stream.push(frame({ type: 'proposal_created', proposal_id: '11', question_id: 'q1' }, 2))
    expect(wrapper.get('.proposal').text()).toContain('No')
    expect(wrapper.findAll('button').map((b) => b.text())).not.toContain('Confirm all')
    await button(wrapper, 'Confirm')!.trigger('click')
    await flushPromises()
    expect(confirmed).toBe(1)
    const confirm = calls.find((c) => c.url.endsWith('/confirm'))!
    expect(await confirm.clone().json()).toEqual({ normalized_value_hash: 'h1' })
    expect(confirm.headers.get('Idempotency-Key')).toBeTruthy()
    expect(wrapper.text()).toContain('Extracted: No confirmed by the technician')
    expect(wrapper.find('.proposal').exists()).toBe(false)
    expect(calls.some((c) => c.url.endsWith('/chat/4/resume'))).toBe(true)
  })

  it('finds a pending proposal again after a reload from the stored message id', async () => {
    const { wrapper, stream } = await open({ 'GET /api/proposals/11': () => json(200, { ok: true, result: PROPOSAL }) })
    await stream.push(frame(agent('prop-4-q1-0-11', 'I understood: No. Please confirm it on screen.'), 2))
    expect(wrapper.find('.proposal').exists()).toBe(true)
  })

  it('does not offer buttons for a proposal that is no longer pending', async () => {
    const { wrapper, stream } = await open({
      'GET /api/proposals/11': () => json(200, { ok: true, result: { ...PROPOSAL, status: 'expired' } }),
    })
    await stream.push(frame(agent('prop-4-q1-0-11', 'I understood: No.'), 2))
    expect(wrapper.find('.proposal').exists()).toBe(false)
  })

  it('reject discards the proposal in Django and asks the chat to ask again', async () => {
    const { wrapper, stream, calls } = await open({
      'GET /api/proposals/11': () => json(200, { ok: true, result: PROPOSAL }),
      'POST /api/proposals/11/reject': () => json(200, { ok: true, result: { ...PROPOSAL, status: 'expired' } }),
    })
    await stream.push(frame({ type: 'proposal_created', proposal_id: '11', question_id: 'q1' }, 2))
    await button(wrapper, 'Reject')!.trigger('click')
    await flushPromises()
    expect(calls.some((c) => c.url.endsWith('/api/proposals/11/reject'))).toBe(true)
    expect(calls.some((c) => c.url.endsWith('/chat/4/reject'))).toBe(true)
    expect(calls.some((c) => c.url.endsWith('/confirm'))).toBe(false)
    expect(wrapper.find('.proposal').exists()).toBe(false)
  })

  it('a stale confirmation drops the buttons and reloads the state', async () => {
    const { wrapper, stream, calls } = await open({
      'GET /api/proposals/11': () => json(200, { ok: true, result: PROPOSAL }),
      'POST /api/proposals/11/confirm': () => json(409, { ok: false, error: { code: 'StaleClaimState', message: 'x', details: null } }),
    })
    await stream.push(frame({ type: 'proposal_created', proposal_id: '11', question_id: 'q1' }, 2))
    await button(wrapper, 'Confirm')!.trigger('click')
    await flushPromises()
    expect(wrapper.find('.proposal').exists()).toBe(false)
    expect(wrapper.text()).toContain('That answer is out of date.')
    expect(calls.filter((c) => c.url.endsWith('/state')).length).toBe(2)
    expect(calls.some((c) => c.url.endsWith('/chat/4/resume'))).toBe(false)
  })

  it('keeps the typed text and offers Retry when sending fails', async () => {
    let n = 0
    const { wrapper, calls } = await open({
      'POST /chat/4/messages': () => (++n === 1 ? json(503, { type: 'error', code: 'unavailable', message: 'Chat is not available right now.' }) : json(202, { message_id: 'x', duplicate: false })),
    })
    await wrapper.get('input').setValue('no')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('Chat is not available right now.')
    await button(wrapper, 'Retry')!.trigger('click')
    await flushPromises()
    const ids = calls.filter((c) => c.url.endsWith('/messages')).map((c) => c.clone().json())
    const bodies = await Promise.all(ids)
    expect(bodies[0].message_id).toBe(bodies[1].message_id)
  })

  it('shows a Retry line under the last message after a failed reply and resends the same id', async () => {
    const { wrapper, stream, calls } = await open()
    await stream.push(frame(agent('q-4-q1-0', 'Is the case swollen?'), 1))
    await wrapper.get('input').setValue('no')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    await stream.push(frame({ type: 'error', code: 'failed', message: 'The assistant could not reply. Try again.' }))
    expect(wrapper.get('.log').text()).toContain('The assistant could not reply. Try again.')
    expect(wrapper.get('input').attributes('disabled')).toBeUndefined()
    expect(wrapper.get('.bubble.technician').text()).toBe('no')
    await button(wrapper, 'Retry')!.trigger('click')
    await flushPromises()
    const bodies = await Promise.all(calls.filter((c) => c.url.endsWith('/messages')).map((c) => c.clone().json()))
    expect(bodies).toHaveLength(2)
    expect(bodies[0].message_id).toBe(bodies[1].message_id)
    expect(wrapper.findAll('.bubble.technician')).toHaveLength(1)
  })

  it('shows the info banner and turns the input off once chat is degraded', async () => {
    const { wrapper, stream } = await open()
    await stream.push(frame(agent('q-4-q1-0', 'Is the case swollen?'), 1))
    await stream.push(frame({ type: 'degraded', message: 'Chat is unavailable. Use the Questions tab.' }))
    expect(wrapper.text()).toContain('Chat is unavailable. Use the Questions tab.')
    expect(wrapper.text()).toContain('Is the case swollen?')
    expect(wrapper.get('input').attributes('disabled')).toBeDefined()
    expect(button(wrapper, 'Retry')).toBeUndefined()
  })

  it('treats a refused send with code degraded as degraded, not as a retryable failure', async () => {
    const { wrapper } = await open({
      'POST /chat/4/messages': () => json(409, { type: 'error', code: 'degraded', message: 'Chat is unavailable. Use the Questions tab.' }),
    })
    await wrapper.get('input').setValue('no')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('Chat is unavailable. Use the Questions tab.')
    expect(button(wrapper, 'Retry')).toBeUndefined()
    expect(wrapper.get('input').attributes('disabled')).toBeDefined()
  })

  it('answered rows have no Edit link and Submit shows once everything is answered', async () => {
    const done = state({
      done: true, current: null,
      answered: [{ answer_id: '1', question_id: 'q1', text: 'Is the case swollen?', type: 'boolean', value: false, unit: null, options: [], file: null }],
    })
    const { wrapper } = await open({}, done)
    expect(wrapper.text()).toContain('Is the case swollen?')
    expect(wrapper.text()).not.toContain('Edit')
    expect(button(wrapper, 'Submit inspection')).toBeDefined()
  })

  it('shows no input and opens no stream for someone who may not use this chat', async () => {
    const { wrapper, calls } = await open({
      'POST /api/inspections/4/chat-token': () => json(403, { ok: false, error: { code: 'ForbiddenPrincipal', message: 'no', details: null } }),
    })
    expect(wrapper.text()).toContain('You do not have access.')
    expect(wrapper.find('input').exists()).toBe(false)
    expect(calls.some((c) => c.url.endsWith('/stream'))).toBe(false)
  })
})

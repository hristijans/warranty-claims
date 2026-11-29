import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import PrimeVue from 'primevue/config'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { primeVueOptions } from '@/theme/graphite'
import { json, stubApi, type Handler } from '@/test-utils'

import QuestionsPanel from './QuestionsPanel.vue'

const yesNo = { id: 'q1', text: 'Is the case swollen?', type: 'boolean', unit: null, help: null, options: [] }
const volts = { id: 'q2', text: 'Resting voltage?', type: 'number', unit: 'V', help: 'Enter a value between 10.0 and 16.0 V.', options: [] }
const state = (over: object = {}) => ({
  inspection_id: '1', claim_id: '9', answer_seq: 0, editable: true, answered: [], done: false, current: yesNo, ...over,
})
const ok = (over: object = {}) => () => json(200, { ok: true, result: state(over) })
const fail = (status: number, code: string, message: string, details: unknown = null) => () =>
  json(status, { ok: false, error: { code, message, details } })
const mounted: VueWrapper[] = []
async function open(handlers: Record<string, Handler>) {
  const calls = stubApi(handlers)
  const wrapper = mount(QuestionsPanel, { props: { inspectionId: '1' }, global: { plugins: [[PrimeVue, primeVueOptions]] } })
  mounted.push(wrapper)
  await flushPromises()
  return { wrapper, calls }
}
const next = (w: VueWrapper) => w.findAll('button').find((b) => b.text() === 'Next question')!
beforeEach(() => {
  document.cookie = 'csrftoken=tok'
})
afterEach(() => {
  mounted.splice(0).forEach((w) => w.unmount())
  vi.unstubAllGlobals()
})

describe('QuestionsPanel', () => {
  it('shows one card with Yes and No chips; Next stays disabled until one is chosen', async () => {
    const { wrapper } = await open({ 'GET /api/inspections/1/state': ok() })
    expect(wrapper.findAll('.active-question-card')).toHaveLength(1)
    expect(wrapper.get('.active-question-card').text()).toContain('Is the case swollen?')
    expect(wrapper.text()).toContain('0 answered')
    expect(next(wrapper).attributes('disabled')).toBeDefined()
    await wrapper.findAll('[role=radio]')[1]!.trigger('click')
    expect(next(wrapper).attributes('disabled')).toBeUndefined()
  })

  it('sends the answer with the expected sequence and a key, then shows the next question and the row', async () => {
    let seq = 0
    const { wrapper, calls } = await open({
      'GET /api/inspections/1/state': ok(),
      'POST /api/inspections/1/answers': async () => {
        seq += 1
        return json(200, {
          ok: true,
          result: state({ answer_seq: 1, current: volts, answered: [{ answer_id: '5', question_id: 'q1', text: yesNo.text, type: 'boolean', value: false, unit: null }] }),
        })
      },
    })
    await wrapper.findAll('[role=radio]')[1]!.trigger('click')
    await next(wrapper).trigger('click')
    await flushPromises()
    const post = calls.find((c) => c.method === 'POST')!
    expect(await post.clone().json()).toEqual({ question_id: 'q1', value: false, expected_answer_seq: 0 })
    expect(post.headers.get('Idempotency-Key')).toBeTruthy()
    expect(seq).toBe(1)
    expect(wrapper.text()).toContain('1 answered')
    const row = wrapper.get('.question-row')
    expect(row.text()).toContain('Is the case swollen?')
    expect(row.get('strong').text()).toBe('No')
    expect(wrapper.get('.active-question-card').text()).toContain('Resting voltage?')
    expect(wrapper.get('.unit').text()).toBe('V')
    expect(wrapper.get('.help').text()).toBe('Enter a value between 10.0 and 16.0 V.')
    expect(wrapper.emitted('answered')!.at(-1)).toEqual([1])
  })

  it('keeps the typed text and shows the inline message for a refused number', async () => {
    const message = 'Enter a value between 10.0 and 16.0 V.'
    const { wrapper } = await open({
      'GET /api/inspections/1/state': ok({ current: volts }),
      'POST /api/inspections/1/answers': fail(422, 'Validation', message, [{ field: 'value', message }]),
    })
    const input = wrapper.get('input')
    await input.setValue('1e2')
    await next(wrapper).trigger('click')
    await flushPromises()
    expect(wrapper.get('[role=alert]').text()).toBe(message)
    expect((wrapper.get('input').element as HTMLInputElement).value).toBe('1e2')
    expect(wrapper.text()).not.toContain('1 answered')
  })

  it('shows Saving... and does not double submit', async () => {
    let release!: () => void
    const gate = new Promise<void>((r) => (release = r))
    const { wrapper, calls } = await open({
      'GET /api/inspections/1/state': ok(),
      'POST /api/inspections/1/answers': async () => {
        await gate
        return json(200, { ok: true, result: state({ answer_seq: 1, done: true, current: null }) })
      },
    })
    await wrapper.findAll('[role=radio]')[0]!.trigger('click')
    await next(wrapper).trigger('click')
    await wrapper.findAll('button').find((b) => b.text() === 'Saving...')!.trigger('click')
    expect(wrapper.findAll('button').find((b) => b.text() === 'Saving...')!.attributes('disabled')).toBeDefined()
    release()
    await flushPromises()
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1)
  })

  it('replaces the card with "All questions answered." and shows no outcome', async () => {
    const { wrapper } = await open({ 'GET /api/inspections/1/state': ok({ done: true, current: null, answer_seq: 2 }) })
    expect(wrapper.text()).toContain('All questions answered.')
    expect(wrapper.find('.active-question-card').exists()).toBe(false)
    expect(wrapper.text()).not.toMatch(/replace|repair|reject|submit/i)
  })

  it('reloads the current question when the client is stale', async () => {
    let loads = 0
    const { wrapper } = await open({
      'GET /api/inspections/1/state': () => {
        loads += 1
        return json(200, { ok: true, result: state({ answer_seq: loads > 1 ? 3 : 0, current: loads > 1 ? volts : yesNo }) })
      },
      'POST /api/inspections/1/answers': fail(409, 'StaleClaimState', 'The inspection changed. Reload the question.'),
    })
    await wrapper.findAll('[role=radio]')[0]!.trigger('click')
    await next(wrapper).trigger('click')
    await flushPromises()
    expect(loads).toBe(2)
    expect(wrapper.get('.active-question-card').text()).toContain('Resting voltage?')
    expect(wrapper.text()).toContain('The inspection changed.')
  })

  it('offers a retry when the state cannot be loaded', async () => {
    const { wrapper } = await open({ 'GET /api/inspections/1/state': fail(503, 'Transient', 'Could not load. Try again.') })
    expect(wrapper.text()).toContain('Could not load')
    expect(wrapper.findAll('button').some((b) => b.text() === 'Retry')).toBe(true)
  })
})

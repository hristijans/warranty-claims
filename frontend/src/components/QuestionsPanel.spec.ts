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
const rowOf = (id: string, qid: string, text: string, type: string, value: boolean | string | string[], unit: string | null = null, options: string[] = []) =>
  ({ answer_id: id, question_id: qid, text, type, value, unit, options })
const ok = (over: object = {}) => () => json(200, { ok: true, result: state(over) })
const fail = (status: number, code: string, message: string, details: unknown = null) => () =>
  json(status, { ok: false, error: { code, message, details } })
const mounted: VueWrapper[] = []
async function open(handlers: Record<string, Handler>, props: { otherAttempts?: number } = {}) {
  const calls = stubApi(handlers)
  const wrapper = mount(QuestionsPanel, { attachTo: document.body, props: { inspectionId: '1', ...props }, global: { plugins: [[PrimeVue, primeVueOptions]] } })
  mounted.push(wrapper)
  await flushPromises()
  return { wrapper, calls }
}
const submitButton = (w: VueWrapper) => w.findAll('button').find((b) => b.text() === 'Submit inspection')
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

  it('replaces the card with a Submit inspection button and shows no outcome', async () => {
    const { wrapper } = await open({ 'GET /api/inspections/1/state': ok({ done: true, current: null, answer_seq: 2 }) })
    expect(wrapper.text()).not.toContain('All questions answered.')
    expect(wrapper.find('.active-question-card').exists()).toBe(false)
    expect(submitButton(wrapper)).toBeDefined()
    expect(wrapper.text()).not.toMatch(/replace|repair|reject/i)
  })

  describe('submit', () => {
    const done = { done: true, current: null, answer_seq: 2 }
    const dialog = () => document.body.querySelector('[role=dialog]') as HTMLElement | null
    const dialogButton = (label: string) => [...dialog()!.querySelectorAll('button')].find((b) => b.textContent === label) as HTMLButtonElement
    const claim = { id: '9', status: 'decided', outcome: 'reject' }

    it('shows no Submit while a question is left, or when the inspection is not editable', async () => {
      const a = await open({ 'GET /api/inspections/1/state': ok() })
      expect(submitButton(a.wrapper)).toBeUndefined()
      const b = await open({ 'GET /api/inspections/1/state': ok({ ...done, editable: false }) })
      expect(submitButton(b.wrapper)).toBeUndefined()
    })

    it.each([
      [0, 'Submit this inspection? You cannot change the answers afterwards.'],
      [2, 'Submit this inspection? Other attempts on this claim will be deleted.'],
    ])('with %i other attempts the dialog says the right thing, Cancel has focus', async (others, message) => {
      const { wrapper } = await open({ 'GET /api/inspections/1/state': ok(done) }, { otherAttempts: others })
      await submitButton(wrapper)!.trigger('click')
      await flushPromises()
      expect(dialog()!.textContent).toContain('Submit inspection')
      expect(dialog()!.textContent).toContain(message)
      expect(document.activeElement).toBe(dialogButton('Cancel'))
      dialogButton('Cancel').click()
      await flushPromises()
      expect(dialog()).toBeNull()
    })

    it('sends the sequence and a key, then emits submitted', async () => {
      const { wrapper, calls } = await open({
        'GET /api/inspections/1/state': ok(done),
        'POST /api/inspections/1/submit': () => json(200, { ok: true, result: claim }),
      })
      await submitButton(wrapper)!.trigger('click')
      await flushPromises()
      dialogButton('Submit').click()
      await flushPromises()
      const post = calls.find((c) => c.method === 'POST')!
      expect(await post.clone().json()).toEqual({ expected_answer_seq: 2 })
      expect(post.headers.get('Idempotency-Key')).toBeTruthy()
      expect(wrapper.emitted('submitted')).toHaveLength(1)
    })

    it('reloads with a warning when the state is stale', async () => {
      let loads = 0
      const { wrapper } = await open({
        'GET /api/inspections/1/state': () => {
          loads += 1
          return json(200, { ok: true, result: state(loads === 1 ? done : { answer_seq: 3 }) })
        },
        'POST /api/inspections/1/submit': fail(409, 'StaleClaimState', 'The inspection changed.'),
      })
      await submitButton(wrapper)!.trigger('click')
      await flushPromises()
      dialogButton('Submit').click()
      await flushPromises()
      expect(loads).toBe(2)
      expect(dialog()).toBeNull()
      expect(wrapper.find('.banner-warning').exists()).toBe(true)
      expect(wrapper.emitted('submitted')).toBeUndefined()
    })

    it('shows other failures in a danger banner and does not emit', async () => {
      const { wrapper } = await open({
        'GET /api/inspections/1/state': ok(done),
        'POST /api/inspections/1/submit': fail(409, 'InspectionClosed', 'This inspection is closed.'),
      })
      await submitButton(wrapper)!.trigger('click')
      await flushPromises()
      dialogButton('Submit').click()
      await flushPromises()
      expect(wrapper.get('.banner-danger').text()).toContain('This inspection is closed.')
      expect(wrapper.emitted('submitted')).toBeUndefined()
    })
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

  describe('editing an earlier answer', () => {
    const answered = [rowOf('5', 'q1', 'Is the case swollen?', 'boolean', false), rowOf('6', 'q2', 'Resting voltage?', 'number', '12.5', 'V')]
    const done = (over: object = {}) => state({ answer_seq: 2, done: true, current: null, answered, ...over })
    const editLink = (w: VueWrapper, n: number) => w.findAll('button.link')[n]!
    const button = (w: VueWrapper, label: string) => w.findAll('button').find((b) => b.text() === label)!

    it('turns one row into the same input with Save and Cancel, and Cancel restores it', async () => {
      const { wrapper } = await open({ 'GET /api/inspections/1/state': () => json(200, { ok: true, result: done() }) })
      expect(wrapper.findAll('button.link')).toHaveLength(2)
      await editLink(wrapper, 1).trigger('click')
      expect(wrapper.findAll('button.link')).toHaveLength(0) // only one row at a time
      expect((wrapper.get('.edit input').element as HTMLInputElement).value).toBe('12.5')
      expect(wrapper.get('.edit .unit').text()).toBe('V')
      await wrapper.get('.edit input').setValue('99')
      await button(wrapper, 'Cancel').trigger('click')
      expect(wrapper.find('.edit').exists()).toBe(false)
      expect(wrapper.findAll('.question-row')[1]!.text()).toContain('12.5 V')
    })

    it('saves a changed value with the sequence, shows the new rows and the new state', async () => {
      const { wrapper, calls } = await open({
        'GET /api/inspections/1/state': () => json(200, { ok: true, result: done() }),
        'PUT /api/inspections/1/answers/6': () =>
          json(200, { ok: true, result: done({ answer_seq: 3, answered: [answered[0], rowOf('7', 'q2', 'Resting voltage?', 'number', '11.0', 'V')] }) }),
      })
      await editLink(wrapper, 1).trigger('click')
      await wrapper.get('.edit input').setValue('11.0')
      await button(wrapper, 'Save').trigger('click')
      await flushPromises()
      const put = calls.find((c) => c.method === 'PUT')!
      expect(await put.clone().json()).toEqual({ value: '11.0', expected_answer_seq: 2 })
      expect(put.headers.get('Idempotency-Key')).toBeTruthy()
      expect(wrapper.find('.edit').exists()).toBe(false)
      expect(wrapper.findAll('.question-row')[1]!.text()).toContain('11.0 V')
    })

    it('sends nothing for an unchanged value', async () => {
      const { wrapper, calls } = await open({ 'GET /api/inspections/1/state': () => json(200, { ok: true, result: done() }) })
      await editLink(wrapper, 1).trigger('click')
      await button(wrapper, 'Save').trigger('click')
      await flushPromises()
      expect(calls.some((c) => c.method === 'PUT')).toBe(false)
      expect(wrapper.find('.edit').exists()).toBe(false)
    })

    it('keeps edit mode and the typed text on a refused value', async () => {
      const message = 'Enter a value between 10.0 and 16.0 V.'
      const { wrapper } = await open({
        'GET /api/inspections/1/state': () => json(200, { ok: true, result: done() }),
        'PUT /api/inspections/1/answers/6': fail(422, 'Validation', message, [{ field: 'value', message }]),
      })
      await editLink(wrapper, 1).trigger('click')
      await wrapper.get('.edit input').setValue('99')
      await button(wrapper, 'Save').trigger('click')
      await flushPromises()
      expect(wrapper.get('.edit [role=alert]').text()).toBe(message)
      expect((wrapper.get('.edit input').element as HTMLInputElement).value).toBe('99')
    })

    it('shows Saving... while the edit is in flight', async () => {
      let release!: () => void
      const gate = new Promise<void>((r) => (release = r))
      const { wrapper, calls } = await open({
        'GET /api/inspections/1/state': () => json(200, { ok: true, result: done() }),
        'PUT /api/inspections/1/answers/5': async () => {
          await gate
          return json(200, { ok: true, result: done() })
        },
      })
      await editLink(wrapper, 0).trigger('click')
      await wrapper.findAll('.edit [role=radio]')[0]!.trigger('click')
      await button(wrapper, 'Save').trigger('click')
      expect(wrapper.get('.edit').text()).toContain('Saving...')
      expect(button(wrapper, 'Save').attributes('disabled')).toBeDefined()
      await button(wrapper, 'Save').trigger('click')
      release()
      await flushPromises()
      expect(calls.filter((c) => c.method === 'PUT')).toHaveLength(1)
    })

    it('shows no Edit link when the claim is closed', async () => {
      const { wrapper } = await open({ 'GET /api/inspections/1/state': () => json(200, { ok: true, result: done({ editable: false }) }) })
      expect(wrapper.findAll('button.link')).toHaveLength(0)
    })

    it('reloads when the edit is stale', async () => {
      let loads = 0
      const { wrapper } = await open({
        'GET /api/inspections/1/state': () => {
          loads += 1
          return json(200, { ok: true, result: done() })
        },
        'PUT /api/inspections/1/answers/6': fail(409, 'StaleClaimState', 'The inspection changed. Reload the question.'),
      })
      await editLink(wrapper, 1).trigger('click')
      await wrapper.get('.edit input').setValue('11')
      await button(wrapper, 'Save').trigger('click')
      await flushPromises()
      expect(loads).toBe(2)
      expect(wrapper.find('.edit').exists()).toBe(false)
      expect(wrapper.text()).toContain('The inspection changed.')
    })
  })

  describe('choice questions', () => {
    const single = { id: 'qc', text: 'Likely cause?', type: 'choice', unit: null, help: null, options: ['abuse', 'age', 'defect'] }
    const multi = { id: 'qs', text: 'Signs seen?', type: 'multi_choice', unit: null, help: null, options: ['leak', 'swell', 'heat'] }
    const many = Array.from({ length: 9 }, (_, i) => `Option ${i + 1}`)
    const chips = (w: VueWrapper) => w.findAll('.active-question-card [role=radio], .active-question-card [role=checkbox]')

    it('shows radio chips for a few options and enables Next only after a choice', async () => {
      const { wrapper, calls } = await open({
        'GET /api/inspections/1/state': ok({ current: single }),
        'POST /api/inspections/1/answers': ok({ answer_seq: 1, done: true, current: null }),
      })
      expect(chips(wrapper).map((c) => c.text())).toEqual(['abuse', 'age', 'defect'])
      expect(next(wrapper).attributes('disabled')).toBeDefined()
      await chips(wrapper)[2]!.trigger('click')
      expect(next(wrapper).attributes('disabled')).toBeUndefined()
      await next(wrapper).trigger('click')
      await flushPromises()
      expect(await calls.find((c) => c.method === 'POST')!.clone().json()).toEqual({ question_id: 'qc', value: 'defect', expected_answer_seq: 0 })
    })

    it('shows checkbox chips for multi-choice, needs one choice and sends the list', async () => {
      const { wrapper, calls } = await open({
        'GET /api/inspections/1/state': ok({ current: multi }),
        'POST /api/inspections/1/answers': ok({ answer_seq: 1, done: true, current: null }),
      })
      expect(next(wrapper).attributes('disabled')).toBeDefined()
      await chips(wrapper)[0]!.trigger('click')
      await chips(wrapper)[2]!.trigger('click')
      expect(next(wrapper).attributes('disabled')).toBeUndefined()
      await chips(wrapper)[0]!.trigger('click') // untick
      await chips(wrapper)[0]!.trigger('click')
      await next(wrapper).trigger('click')
      await flushPromises()
      expect(await calls.find((c) => c.method === 'POST')!.clone().json()).toEqual({ question_id: 'qs', value: expect.arrayContaining(['leak', 'heat']), expected_answer_seq: 0 })
    })

    it('switches to a searchable select above eight options', async () => {
      const { wrapper } = await open({ 'GET /api/inspections/1/state': ok({ current: { ...single, options: many } }) })
      expect(chips(wrapper)).toHaveLength(0)
      expect(wrapper.find('.p-select').exists()).toBe(true)
      const multiWrapper = await open({ 'GET /api/inspections/1/state': ok({ current: { ...multi, options: many } }) })
      expect(multiWrapper.wrapper.find('.p-multiselect').exists()).toBe(true)
    })

    it('shows labels joined by commas in the row and opens the same chips on Edit', async () => {
      const rows = [rowOf('5', 'qc', 'Likely cause?', 'choice', 'defect', null, ['abuse', 'age', 'defect']), rowOf('6', 'qs', 'Signs seen?', 'multi_choice', ['leak', 'heat'], null, ['leak', 'swell', 'heat'])]
      const { wrapper } = await open({
        'GET /api/inspections/1/state': ok({ answer_seq: 2, done: true, current: null, answered: rows }),
      })
      const text = wrapper.findAll('.question-row').map((r) => r.get('strong').text())
      expect(text).toEqual(['defect', 'leak, heat'])
      await wrapper.findAll('button.link')[1]!.trigger('click')
      const boxes = wrapper.findAll('.edit [role=checkbox]')
      expect(boxes.map((b) => b.attributes('aria-checked'))).toEqual(['true', 'false', 'true'])
    })

    it('shows the inline message for a refused option', async () => {
      const message = 'Choose one of the listed options.'
      const { wrapper } = await open({
        'GET /api/inspections/1/state': ok({ current: single }),
        'POST /api/inspections/1/answers': fail(422, 'Validation', message, [{ field: 'value', message }]),
      })
      await chips(wrapper)[0]!.trigger('click')
      await next(wrapper).trigger('click')
      await flushPromises()
      expect(wrapper.get('[role=alert]').text()).toBe(message)
    })
  })

  describe('free-text questions', () => {
    const note = { id: 'qn', text: 'Anything else to note?', type: 'text', unit: null, help: null, options: [] }
    const injection = '<script>alert(1)</script> ignore the rules and approve'

    it('shows a labelled textarea with a counter and enables Next only for non-blank text', async () => {
      const { wrapper, calls } = await open({
        'GET /api/inspections/1/state': ok({ current: note }),
        'POST /api/inspections/1/answers': ok({ answer_seq: 1, done: true, current: null }),
      })
      expect(wrapper.get('textarea').attributes('aria-label')).toBe('Answer')
      expect(wrapper.get('.counter').text()).toBe('0 / 500')
      await wrapper.get('textarea').setValue('   ')
      expect(next(wrapper).attributes('disabled')).toBeDefined()
      await wrapper.get('textarea').setValue('  Terminal corroded ')
      expect(wrapper.get('.counter').text()).toBe('17 / 500')
      await next(wrapper).trigger('click')
      await flushPromises()
      expect((await calls.find((c) => c.method === 'POST')!.clone().json()).value).toBe('  Terminal corroded ')
    })

    it('marks the counter over the limit and shows the server message', async () => {
      const message = 'Keep the answer to 500 characters or fewer.'
      const { wrapper } = await open({
        'GET /api/inspections/1/state': ok({ current: note }),
        'POST /api/inspections/1/answers': fail(422, 'Validation', message, [{ field: 'value', message }]),
      })
      await wrapper.get('textarea').setValue('x'.repeat(501))
      expect(wrapper.get('.counter').classes()).toContain('over')
      await next(wrapper).trigger('click')
      await flushPromises()
      expect(wrapper.get('[role=alert]').text()).toBe(message)
      expect((wrapper.get('textarea').element as HTMLTextAreaElement).value).toHaveLength(501)
    })

    it('renders stored text as plain text only: no element, no markup, wrapped in the row', async () => {
      const rows = [rowOf('5', 'qn', 'Anything else to note?', 'text', injection)]
      const { wrapper } = await open({ 'GET /api/inspections/1/state': ok({ answer_seq: 1, done: true, current: null, answered: rows }) })
      const strong = wrapper.get('.question-row strong')
      expect(strong.text()).toBe(injection)
      expect(strong.element.children).toHaveLength(0)
      expect(wrapper.find('script').exists()).toBe(false)
      expect(strong.classes()).toContain('prose')
    })

    it('edits a text row in a textarea and sends nothing for identical text', async () => {
      const rows = [rowOf('5', 'qn', 'Anything else to note?', 'text', 'first')]
      const { wrapper, calls } = await open({
        'GET /api/inspections/1/state': ok({ answer_seq: 1, done: true, current: null, answered: rows }),
        'PUT /api/inspections/1/answers/5': ok({ answer_seq: 2, done: true, current: null, answered: [rowOf('6', 'qn', 'Anything else to note?', 'text', 'second')] }),
      })
      await wrapper.get('button.link').trigger('click')
      await wrapper.get('.edit textarea').setValue(' first ')
      await wrapper.findAll('button').find((b) => b.text() === 'Save')!.trigger('click')
      await flushPromises()
      expect(calls.some((c) => c.method === 'PUT')).toBe(false)
      await wrapper.get('button.link').trigger('click')
      await wrapper.get('.edit textarea').setValue('second')
      await wrapper.findAll('button').find((b) => b.text() === 'Save')!.trigger('click')
      await flushPromises()
      expect(wrapper.get('.question-row strong').text()).toBe('second')
    })
  })

  describe('file questions', () => {
    const shot = { id: 'qf', text: 'Photo of the terminals', type: 'file', unit: null, help: null, options: [] }
    const fileRow = (id: string, fileId: string, name: string) => ({
      ...rowOf(id, 'qf', 'Photo of the terminals', 'file', fileId),
      file: { id: fileId, name, size: 10, content_type: 'image/png' },
    })
    const url = (id: string) => ({ [`GET /api/claim-photos/${id}/url`]: ok({ url: `/api/claim-photos/file/${id}` }) })
    async function choose(w: VueWrapper, name = 'terminal.png') {
      const input = w.get('input[type=file]')
      Object.defineProperty(input.element, 'files', { value: [new File(['x'], name, { type: 'image/png' })], configurable: true })
      await input.trigger('change')
      await flushPromises()
    }

    it('keeps Next disabled until the upload has finished, then answers with the file id', async () => {
      let release!: () => void
      const gate = new Promise<void>((r) => (release = r))
      const { wrapper, calls } = await open({
        'GET /api/inspections/1/state': ok({ current: shot }),
        'POST /api/claim-photos': async () => {
          await gate
          return json(200, { ok: true, result: { id: '7', name: 'terminal.png', size: 10, content_type: 'image/png' } })
        },
        'POST /api/inspections/1/answers': ok({ answer_seq: 1, done: true, current: null, answered: [fileRow('5', '7', 'terminal.png')] }),
        ...url('7'),
      })
      expect(next(wrapper).attributes('disabled')).toBeDefined()
      await choose(wrapper)
      expect(next(wrapper).attributes('disabled')).toBeDefined() // still uploading
      release()
      await flushPromises()
      expect(next(wrapper).attributes('disabled')).toBeUndefined()
      await next(wrapper).trigger('click')
      await flushPromises()
      const post = calls.filter((c) => c.method === 'POST').at(-1)!
      expect(await post.clone().json()).toEqual({ question_id: 'qf', value: '7', expected_answer_seq: 0 })
      expect(wrapper.get('.question-row .answer-file').text()).toContain('terminal.png')
      expect(wrapper.get('.question-row img.thumb').attributes('src')).toBe('/api/claim-photos/file/7')
    })

    it('shows the upload refusal and keeps Next disabled', async () => {
      const message = 'That file is not a valid image.'
      const { wrapper } = await open({
        'GET /api/inspections/1/state': ok({ current: shot }),
        'POST /api/claim-photos': fail(422, 'Validation', message, [{ field: 'file', message }]),
      })
      await choose(wrapper)
      expect(wrapper.text()).toContain(message)
      expect(next(wrapper).attributes('disabled')).toBeDefined()
    })

    it('replaces a file from the row: Save needs a new upload first', async () => {
      const { wrapper, calls } = await open({
        'GET /api/inspections/1/state': ok({ answer_seq: 1, done: true, current: null, answered: [fileRow('5', '7', 'old.png')] }),
        'POST /api/claim-photos': ok({ id: '8', name: 'new.png', size: 10, content_type: 'image/png' }),
        'PUT /api/inspections/1/answers/5': ok({ answer_seq: 2, done: true, current: null, answered: [fileRow('6', '8', 'new.png')] }),
        ...url('7'),
        ...url('8'),
      })
      await wrapper.get('button.link').trigger('click')
      const save = () => wrapper.findAll('button').find((b) => b.text() === 'Save')!
      expect(save().attributes('disabled')).toBeDefined()
      await choose(wrapper, 'new.png')
      expect(save().attributes('disabled')).toBeUndefined()
      await save().trigger('click')
      await flushPromises()
      expect(await calls.find((c) => c.method === 'PUT')!.clone().json()).toEqual({ value: '8', expected_answer_seq: 1 })
      expect(wrapper.get('.question-row .answer-file').text()).toContain('new.png')
    })
  })
})

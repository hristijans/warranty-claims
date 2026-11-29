// Real-Chromium checks: no horizontal page scroll at 1440x900, and the caret offset from a real selection.
import { createPinia, setActivePinia } from 'pinia'
import PrimeVue from 'primevue/config'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'

import '@/theme/graphite.css'
import { primeVueOptions } from '@/theme/graphite'
import PolicySourceView from './PolicySourceView.vue'

document.documentElement.classList.add('graphite-dark')
let app: ReturnType<typeof createApp> | undefined
let host: HTMLElement | undefined
afterEach(() => {
  app?.unmount()
  host?.remove()
  vi.unstubAllGlobals()
})

const clause = (id: string, n: number, text: string, start: number) => ({
  id, label: `C${n}`, page: 1, char_start: start, char_end: start + text.length, text, link_count: 0, linked: [],
})

describe('PolicySourceView in a real browser', () => {
  it('has no horizontal page scroll with a very long unbroken word, and splits at the caret', async () => {
    const long = 'x'.repeat(400)
    const clauses = [clause('1', 1, `Alpha ${long}`, 100), clause('2', 2, 'Beta two.', 600)]
    let body: { offset?: number } = {}
    vi.stubGlobal(
      'fetch',
      vi.fn(async (req: Request) => {
        if (new URL(req.url).pathname.endsWith('/approval-check')) {
          const ac = { upload_id: '1', version_status: 'draft', ready: true, gates: [], rule_set_hash: 'a'.repeat(64), coverage_token: '1/1:0', question_diffs: [], brand: 'Yuasa', battery_types: ['N40'], replaces_active: false }
          return new Response(JSON.stringify({ ok: true, result: ac }), { status: 200, headers: { 'content-type': 'application/json' } })
        }
        if (new URL(req.url).pathname.endsWith('/range-findings')) {
          return new Response(JSON.stringify({ ok: true, result: { upload_id: '1', findings: [], not_fully_analyzed: [], flags: { ambiguities: [], findings: [], clear: true } } }), { status: 200, headers: { 'content-type': 'application/json' } })
        }
        if (new URL(req.url).pathname.endsWith('/rule-set')) {
          const rs = { upload_id: '1', version_id: '9', version_status: 'draft', editable: true, facts: [], rules: [], questions: [], review: { reviewed: 0, total: 0 } }
          return new Response(JSON.stringify({ ok: true, result: rs }), { status: 200, headers: { 'content-type': 'application/json' } })
        }
        if (req.method === 'POST') body = await req.json()
        const result = { document_id: '5', editable: true, clauses, upload: { id: '1', brand: { id: '1', name: 'Yuasa' }, battery_types: [{ id: '1', name: 'N40' }], status: 'ready_for_review' } }
        return new Response(JSON.stringify({ ok: true, result }), { status: 200, headers: { 'content-type': 'application/json' } })
      }),
    )
    setActivePinia(createPinia())
    const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/policies/:id', component: PolicySourceView }] })
    await router.push('/policies/1')
    host = document.createElement('div')
    document.body.appendChild(host)
    app = createApp(PolicySourceView)
    app.use(PrimeVue, primeVueOptions).use(router).mount(host)
    await vi.waitFor(() => expect(host!.querySelectorAll('.clause').length).toBe(2))
    const page = document.scrollingElement!
    expect(page.scrollWidth).toBeLessThanOrEqual(page.clientWidth)

    ;(host.querySelector('.clause-head') as HTMLElement).click()
    await vi.waitFor(() => expect(host!.querySelector('.tools')).toBeTruthy())
    const text = host.querySelector('.clause-text') as HTMLElement
    const range = document.createRange()
    range.setStart(text.firstChild!, 6)
    range.collapse(true)
    getSelection()!.removeAllRanges()
    getSelection()!.addRange(range)
    text.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }))
    await vi.waitFor(() => expect((host!.querySelectorAll('.tools button')[0] as HTMLButtonElement).disabled).toBe(false))
    ;(host.querySelectorAll('.tools button')[0] as HTMLButtonElement).click()
    await vi.waitFor(() => expect(body.offset).toBe(106))
  })
})

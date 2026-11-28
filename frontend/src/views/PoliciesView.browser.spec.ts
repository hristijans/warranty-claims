// Real-Chromium checks: row height with a failed row, and the real multipart body of an upload.
import { createPinia, setActivePinia } from 'pinia'
import PrimeVue from 'primevue/config'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick } from 'vue'

import { createUpload } from '@/api/policies'
import '@/theme/graphite.css'
import { primeVueOptions } from '@/theme/graphite'
import PoliciesView from './PoliciesView.vue'

document.documentElement.classList.add('graphite-dark')
let app: ReturnType<typeof createApp> | undefined
let host: HTMLElement | undefined
afterEach(() => {
  app?.unmount()
  host?.remove()
  vi.unstubAllGlobals()
})

const upload = (id: string, status: string) => ({
  id,
  brand: { id: '1', name: 'Yuasa' },
  battery_types: [{ id: '1', name: 'N40' }],
  file_name: 'policy.pdf',
  size: 10,
  status,
  failure_reason: status === 'ingestion_failed' ? 'empty' : null,
  failure_message: status === 'ingestion_failed' ? 'No text found. Scanned PDFs are not supported.' : null,
  openable: false,
  created_at: new Date(2026, 0, Number(id)).toISOString(),
  attempts: [],
})
const ok = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })

describe('Policies in a real browser', () => {
  it('rows measure 32-36px, the failed row included', async () => {
    const result = [upload('1', 'ingesting'), upload('2', 'ingestion_failed'), upload('3', 'ready_for_review')]
    vi.stubGlobal('fetch', vi.fn(async () => ok({ ok: true, result })))
    setActivePinia(createPinia())
    host = document.createElement('div')
    document.body.appendChild(host)
    app = createApp(PoliciesView)
    app.use(PrimeVue, primeVueOptions)
    app.use((await import('vue-router')).createRouter({ history: (await import('vue-router')).createMemoryHistory(), routes: [] }))
    app.mount(host)
    await vi.waitFor(() => expect(host!.querySelectorAll('tbody tr').length).toBe(3))
    await nextTick()
    for (const tr of host.querySelectorAll('tbody tr')) {
      const h = (tr as HTMLElement).getBoundingClientRect().height
      expect(h).toBeGreaterThanOrEqual(32)
      expect(h).toBeLessThanOrEqual(36)
    }
  })

  it('sends a real multipart body with the brand, each type and the file', async () => {
    let form: FormData | undefined
    vi.stubGlobal(
      'fetch',
      vi.fn(async (req: Request) => {
        expect(req.headers.get('content-type')).toContain('multipart/form-data')
        form = await req.formData()
        return ok({ ok: true, result: upload('1', 'ingesting') })
      }),
    )
    const file = new File(['%PDF-1.7 hello'], 'policy.pdf', { type: 'application/pdf' })
    await createUpload('7', ['3', '4'], file, 'key-1')
    expect(form?.get('brand_id')).toBe('7')
    expect(form?.getAll('battery_type_ids')).toEqual(['3', '4'])
    expect((form?.get('file') as File).name).toBe('policy.pdf')
  })
})

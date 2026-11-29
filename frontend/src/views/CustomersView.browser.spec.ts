// Real-Chromium check: customer rows stay on the row-height tokens and the page never scrolls sideways.
import { createPinia, setActivePinia } from 'pinia'
import PrimeVue from 'primevue/config'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'

import '@/theme/graphite.css'
import { primeVueOptions } from '@/theme/graphite'
import CustomersView from './CustomersView.vue'

document.documentElement.classList.add('graphite-dark')
let app: ReturnType<typeof createApp> | undefined
let host: HTMLElement | undefined
afterEach(() => {
  app?.unmount()
  host?.remove()
  vi.unstubAllGlobals()
})

describe('CustomersView in a real browser', () => {
  it('rows measure 32-36px and long contact values do not scroll the page sideways', async () => {
    const items = Array.from({ length: 25 }, (_, i) => ({
      id: String(i + 1), kind: i % 2 ? 'company' : 'person', name: `Customer ${i}`, contact_person: '', phone: '+44 7700 900123',
      email: `${'long'.repeat(8)}${i}@example-company-domain.example`, address: '', created_at: '2026-01-01T00:00:00Z',
    }))
    const result = { items, total: 60, page: 1, page_size: 25 }
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ ok: true, result }), { status: 200, headers: { 'content-type': 'application/json' } })))
    setActivePinia(createPinia())
    const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/customers', component: CustomersView }] })
    await router.push('/customers')
    host = document.createElement('div')
    document.body.appendChild(host)
    app = createApp(CustomersView)
    app.use(PrimeVue, primeVueOptions).use(router).mount(host)
    await vi.waitFor(() => expect(host!.querySelectorAll('tbody tr').length).toBe(25))
    for (const tr of host.querySelectorAll('tbody tr')) {
      const h = (tr as HTMLElement).getBoundingClientRect().height
      expect(h).toBeGreaterThanOrEqual(32)
      expect(h).toBeLessThanOrEqual(36.5)
    }
    const page = document.scrollingElement!
    expect(page.scrollWidth).toBeLessThanOrEqual(page.clientWidth)
  })
})

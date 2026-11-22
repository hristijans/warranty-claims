// Real-Chromium check that Brands rows stay on the graphite row-height tokens (32-36px).
import { createPinia, setActivePinia } from 'pinia'
import PrimeVue from 'primevue/config'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick } from 'vue'

import '@/theme/graphite.css'
import { primeVueOptions } from '@/theme/graphite'
import BrandsView from './BrandsView.vue'

document.documentElement.classList.add('graphite-dark')
let app: ReturnType<typeof createApp> | undefined
let host: HTMLElement | undefined
afterEach(() => {
  app?.unmount()
  host?.remove()
  vi.unstubAllGlobals()
})

describe('BrandsView in a real browser', () => {
  it('body rows measure 32-36px, delete buttons included', async () => {
    const result = Array.from({ length: 5 }, (_, i) => ({
      id: String(i + 1),
      name: `Brand ${i}`,
      created_at: new Date(2026, 0, i + 1).toISOString(),
      in_use_count: 0,
    }))
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(JSON.stringify({ ok: true, result }), { status: 200, headers: { 'content-type': 'application/json' } })),
    )
    setActivePinia(createPinia())
    host = document.createElement('div')
    document.body.appendChild(host)
    app = createApp(BrandsView)
    app.use(PrimeVue, primeVueOptions).mount(host)
    await vi.waitFor(() => expect(host!.querySelectorAll('tbody tr').length).toBe(5))
    await nextTick()
    for (const tr of host.querySelectorAll('tbody tr')) {
      const h = (tr as HTMLElement).getBoundingClientRect().height
      expect(h).toBeGreaterThanOrEqual(32)
      expect(h).toBeLessThanOrEqual(36)
    }
  })
})

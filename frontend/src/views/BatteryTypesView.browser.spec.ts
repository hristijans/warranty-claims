// Real-Chromium check that Battery types rows and Select options stay on the row-height tokens (32-36px).
import { createPinia, setActivePinia } from 'pinia'
import PrimeVue from 'primevue/config'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick } from 'vue'

import '@/theme/graphite.css'
import { primeVueOptions } from '@/theme/graphite'
import BatteryTypesPanel from './BatteryTypesPanel.vue'

document.documentElement.classList.add('graphite-dark')
let app: ReturnType<typeof createApp> | undefined
let host: HTMLElement | undefined
afterEach(() => {
  app?.unmount()
  host?.remove()
  vi.unstubAllGlobals()
})

const reply = (result: unknown) =>
  new Response(JSON.stringify({ ok: true, result }), { status: 200, headers: { 'content-type': 'application/json' } })

describe('BatteryTypesPanel in a real browser', () => {
  it('body rows and Select options measure 32-36px', async () => {
    const brands = [{ id: '1', name: 'Yuasa', created_at: '2026-01-01T00:00:00Z', in_use_count: 0 }]
    const categories = [{ id: '10', name: 'Car' }, { id: '11', name: 'Truck' }]
    const types = Array.from({ length: 5 }, (_, i) => ({
      id: String(i + 1),
      name: `Type ${i}`,
      brand_id: '1',
      category_id: '10',
      created_at: new Date(2026, 0, i + 1).toISOString(),
      in_use_count: 0,
    }))
    vi.stubGlobal(
      'fetch',
      vi.fn(async (req: Request) => {
        const path = new URL(req.url).pathname
        return reply(path.endsWith('/brands') ? brands : path.endsWith('/categories') ? categories : types)
      }),
    )
    setActivePinia(createPinia())
    host = document.createElement('div')
    document.body.appendChild(host)
    app = createApp(BatteryTypesPanel)
    app.use(PrimeVue, primeVueOptions).mount(host)
    await vi.waitFor(() => expect(host!.querySelectorAll('tbody tr').length).toBe(5))
    await nextTick()
    for (const tr of host.querySelectorAll('tbody tr')) {
      const h = (tr as HTMLElement).getBoundingClientRect().height
      expect(h).toBeGreaterThanOrEqual(32)
      expect(h).toBeLessThanOrEqual(36)
    }
    ;(host.querySelector('tbody tr') as HTMLElement).click()
    await nextTick()
    ;(host.querySelector('.p-select') as HTMLElement).click()
    await vi.waitFor(() => expect(document.body.querySelectorAll('.p-select-option').length).toBeGreaterThan(0))
    await new Promise((r) => setTimeout(r, 400))
    for (const o of document.body.querySelectorAll('.p-select-option')) {
      const h = (o as HTMLElement).getBoundingClientRect().height
      expect(h).toBeGreaterThanOrEqual(32)
      expect(h).toBeLessThanOrEqual(36)
    }
  })
})

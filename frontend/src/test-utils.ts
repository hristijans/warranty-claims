import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import PrimeVue from 'primevue/config'
import { vi } from 'vitest'
import { createMemoryHistory } from 'vue-router'

import App from './App.vue'
import { createAppRouter } from './router'
import { primeVueOptions } from './theme/graphite'

export type Handler = (req: Request) => Response | Promise<Response>

export function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })
}

/** Stubs fetch with "METHOD /path" handlers; records every request. */
export function stubApi(handlers: Record<string, Handler>) {
  const calls: Request[] = []
  const fn = vi.fn(async (req: Request) => {
    calls.push(req)
    const key = `${req.method} ${new URL(req.url).pathname}`
    const handler = handlers[key]
    if (!handler) throw new Error(`Unexpected request ${key}`)
    return handler(req)
  })
  vi.stubGlobal('fetch', fn)
  return calls
}

export async function mountApp(path: string, attachTo?: HTMLElement) {
  const pinia = createPinia()
  setActivePinia(pinia)
  const router = createAppRouter(createMemoryHistory())
  await router.push(path)
  const wrapper = mount(App, { attachTo, global: { plugins: [pinia, router, [PrimeVue, primeVueOptions]] } })
  await router.isReady()
  await flushPromises()
  return { wrapper, router, pinia }
}

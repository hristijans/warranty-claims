// Real-browser layout checks for the real AppShell at 1440x900.
import { createPinia, setActivePinia } from 'pinia'
import PrimeVue from 'primevue/config'
import { afterEach, describe, expect, it } from 'vitest'
import { createApp, defineComponent, h, nextTick } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'

import AppShell from '@/components/AppShell.vue'
import { useAuthStore } from '@/stores/auth'
import '@/theme/graphite.css'
import { primeVueOptions } from '@/theme/graphite'

document.documentElement.classList.add('graphite-dark')

let host: HTMLElement | undefined
let app: ReturnType<typeof createApp> | undefined

async function mountShell(role: string, slotHeight: string) {
  const pinia = createPinia()
  setActivePinia(pinia)
  useAuthStore().user = { username: 'u', role }
  const stub = defineComponent({ render: () => h('div') })
  const router = createRouter({
    history: createMemoryHistory(),
    routes: ['/claims/new', '/claims', '/customers', '/policies', '/brands', '/review', '/all-claims'].map((path) => ({
      path,
      component: stub,
    })),
  })
  await router.push('/customers')
  host = document.createElement('div')
  document.body.appendChild(host)
  app = createApp(defineComponent({ render: () => h(AppShell, null, { default: () => h('div', { style: `height: ${slotHeight}` }) }) }))
  app.use(pinia).use(router).use(PrimeVue, primeVueOptions).mount(host)
  await nextTick()
  return host
}

afterEach(() => {
  app?.unmount()
  host?.remove()
})

describe('AppShell in a real browser', () => {
  it('nav is 210px wide and the page has no horizontal scroll', async () => {
    const el = await mountShell('technician', '100px')
    expect(el.querySelector('.shell-nav')!.getBoundingClientRect().width).toBe(210)
    expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(document.documentElement.clientWidth)
  })

  it('main scrolls while the nav stays put', async () => {
    const el = await mountShell('admin', '3000px')
    const nav = el.querySelector('.shell-nav') as HTMLElement
    const main = el.querySelector('.shell-main') as HTMLElement
    const top = nav.getBoundingClientRect().top
    expect(main.scrollHeight).toBeGreaterThan(main.clientHeight)
    main.scrollTop = 500
    expect(main.scrollTop).toBeGreaterThan(0)
    expect(nav.getBoundingClientRect().top).toBe(top)
  })

  it('real nav items measure 34px', async () => {
    const el = await mountShell('admin', '100px')
    const items = [...el.querySelectorAll('.nav-item')]
    expect(items.length).toBeGreaterThan(5)
    items.forEach((i) => expect(i.getBoundingClientRect().height).toBe(34))
  })
})

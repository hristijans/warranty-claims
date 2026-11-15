// UX-DR8 guard: themed PrimeVue rows must measure 32-36px from preset tokens alone (no per-component overrides).
import PrimeVue from 'primevue/config'
import Column from 'primevue/column'
import DataTable from 'primevue/datatable'
import Select from 'primevue/select'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, defineComponent, h, nextTick } from 'vue'

import '@/theme/graphite.css'
import { primeVueOptions } from '@/theme/graphite'

document.documentElement.classList.add('graphite-dark')

const SIZES = [
  { name: 'compact', size: 'small', nav: 'row-height-compact', px: 32 },
  { name: 'default', size: undefined, nav: 'row-height', px: 34 },
  { name: 'comfortable', size: 'large', nav: 'row-height-comfortable', px: 36 },
] as const

const rows = [{ a: 'one' }, { a: 'two' }, { a: 'three' }]
const options = ['alpha', 'beta', 'gamma']
const measured: Record<string, number[]> = {}
let host: HTMLElement | undefined
let app: ReturnType<typeof createApp> | undefined

function mountView(render: () => ReturnType<typeof h>) {
  host = document.createElement('div')
  document.body.appendChild(host)
  app = createApp(defineComponent({ render }))
  app.use(PrimeVue, primeVueOptions)
  app.mount(host)
  return host
}

afterEach(() => {
  app?.unmount()
  host?.remove()
})

/** Polls until the option heights stop changing (the panel animates in). */
async function settledHeights(root: ParentNode, selector: string) {
  let prev: number[] = []
  let stable = 0
  await vi.waitFor(() => {
    const cur = heights(root.querySelectorAll(selector))
    stable = cur.length > 0 && cur.join() === prev.join() ? stable + 1 : 0
    prev = cur
    if (stable < 3) throw new Error('not settled')
  }, { timeout: 3000, interval: 50 })
  return prev
}

const heights = (els: Iterable<Element>) => [...els].map((e) => e.getBoundingClientRect().height)

describe('row-height spike', () => {
  for (const { name, size, nav, px } of SIZES) {
    it(`DataTable body rows at ${name} are ${px}px`, async () => {
      const el = mountView(() =>
        h(DataTable, { value: rows, size }, { default: () => h(Column, { field: 'a', header: 'A' }) }),
      )
      await nextTick()
      const hs = heights(el.querySelectorAll('tbody > tr'))
      measured[`DataTable ${name}`] = hs
      expect(hs).toHaveLength(3)
      hs.forEach((x) => expect(x).toBe(px))
    })

    it(`Select options at ${name} are ${px}px`, async () => {
      const el = mountView(() => h(Select, { options, size, appendTo: 'self', modelValue: null }))
      await nextTick()
      ;(el.querySelector('.p-select') as HTMLElement).click()
      const hs = await settledHeights(el, '.p-select-option')
      measured[`Select ${name}`] = hs
      expect(hs).toHaveLength(3)
      hs.forEach((x) => expect(x).toBe(px))
    })

    it(`nav list items at ${name} are ${px}px`, async () => {
      const el = mountView(() =>
        h('nav', { class: 'shell-nav', style: `--nav-row: var(--p-graphite-spacing-${nav})` }, [
          h('ul', { class: 'nav-list' }, ['a', 'b', 'c'].map((t) => h('li', [h('a', { class: 'nav-item', href: '#' }, t)]))),
        ]),
      )
      await nextTick()
      const hs = heights(el.querySelectorAll('.nav-item'))
      measured[`Nav ${name}`] = hs
      hs.forEach((x) => expect(x).toBe(px))
    })
  }

  it('Select options with the default body-appended overlay are 34px', async () => {
    const el = mountView(() => h(Select, { options, modelValue: null }))
    await nextTick()
    ;(el.querySelector('.p-select') as HTMLElement).click()
    const hs = await settledHeights(document.body, '.p-select-option')
    measured['Select default (body overlay)'] = hs
    expect(hs).toHaveLength(3)
    hs.forEach((x) => expect(x).toBe(34))
  })

  it('focused nav item shows a 2px accent ring', async () => {
    const el = mountView(() => h('nav', { class: 'shell-nav' }, [h('a', { class: 'nav-item', href: '#' }, 'x')]))
    await nextTick()
    const a = el.querySelector('a') as HTMLElement
    a.focus()
    const cs = getComputedStyle(a)
    const accent = getComputedStyle(document.documentElement).getPropertyValue('--p-graphite-accent').trim()
    expect(a.matches(':focus-visible')).toBe(true)
    expect(cs.outlineWidth).toBe('2px')
    expect(cs.outlineStyle).toBe('solid')
    const probe = document.createElement('div')
    probe.style.color = accent
    document.body.appendChild(probe)
    const resolved = getComputedStyle(probe).color
    probe.remove()
    expect(resolved).not.toBe('')
    expect(cs.outlineColor).toBe(resolved)
  })

  it('records measurements', () => {
    console.log('ROW-HEIGHT MEASUREMENTS', JSON.stringify(measured))
  })
})

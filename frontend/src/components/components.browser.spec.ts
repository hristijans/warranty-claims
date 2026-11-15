// Real-browser checks: dialog geometry and focus, badge not focusable.
import PrimeVue from 'primevue/config'
import { afterEach, describe, expect, it } from 'vitest'
import { createApp, defineComponent, h, nextTick, ref } from 'vue'

import '@/theme/graphite.css'
import { primeVueOptions } from '@/theme/graphite'
import DataTable from './DataTable.vue'
import ConfirmDialog from './ConfirmDialog.vue'
import StatusBadge from './StatusBadge.vue'

document.documentElement.classList.add('graphite-dark')
let app: ReturnType<typeof createApp> | undefined
let host: HTMLElement | undefined
afterEach(() => {
  app?.unmount()
  host?.remove()
})

function mountIt(root: ReturnType<typeof defineComponent>) {
  host = document.createElement('div')
  document.body.appendChild(host)
  app = createApp(root)
  app.use(PrimeVue, primeVueOptions).mount(host)
  return host
}

describe('shared components in a real browser', () => {
  it('confirm dialog is 420px wide, centered, Cancel focused', async () => {
    const open = ref(true)
    const el = mountIt(
      defineComponent({
        render: () => h(ConfirmDialog, { open: open.value, title: 'T', message: 'M', actionLabel: 'Delete' }),
      }),
    )
    await nextTick()
    await nextTick()
    const dialog = el.querySelector('.dialog') as HTMLElement
    const r = dialog.getBoundingClientRect()
    expect(r.width).toBe(420)
    expect(Math.abs(r.left + r.width / 2 - window.innerWidth / 2)).toBeLessThanOrEqual(1)
    expect(document.activeElement?.textContent).toBe('Cancel')
    expect(getComputedStyle(dialog).boxShadow).not.toBe('none')
  })

  it('status badge is a pill with the full radius and is not focusable', async () => {
    const el = mountIt(defineComponent({ render: () => h(StatusBadge, { status: 'Archived' }) }))
    await nextTick()
    const badge = el.querySelector('.status-badge') as HTMLElement
    expect(parseFloat(getComputedStyle(badge).borderTopLeftRadius)).toBeGreaterThan(100)
    expect(badge.tabIndex).toBe(-1)
  })

  const columns = [{ key: 'id', header: 'ID', mono: true }, { key: 'name', header: 'Name' }]
  const rows = Array.from({ length: 30 }, (_, i) => ({ id: `R${i}`, name: `N${i}`, at: new Date(2026, 0, i + 1).toISOString() }))

  it('data-table body rows measure 34px (within 32-36)', async () => {
    const el = mountIt(defineComponent({ render: () => h(DataTable, { columns, rows, sortKey: 'at' }) }))
    await nextTick()
    const trs = [...el.querySelectorAll('tbody tr')] as HTMLElement[]
    expect(trs).toHaveLength(25)
    for (const tr of trs) {
      const hgt = tr.getBoundingClientRect().height
      expect(hgt).toBeGreaterThanOrEqual(32)
      expect(hgt).toBeLessThanOrEqual(36)
    }
    expect(trs[0].getBoundingClientRect().height).toBe(34)
  })

  it('data-table skeleton rows measure 32-36px', async () => {
    const el = mountIt(defineComponent({ render: () => h(DataTable, { columns, rows, sortKey: 'at', loading: true }) }))
    await nextTick()
    const trs = [...el.querySelectorAll('tbody tr')] as HTMLElement[]
    expect(trs.length).toBeGreaterThan(0)
    for (const tr of trs) {
      const hgt = tr.getBoundingClientRect().height
      expect(hgt).toBeGreaterThanOrEqual(32)
      expect(hgt).toBeLessThanOrEqual(36)
    }
  })
})

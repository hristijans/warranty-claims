import { mount } from '@vue/test-utils'
import PrimeVue from 'primevue/config'
import { afterEach, describe, expect, it } from 'vitest'
import { h, nextTick, ref } from 'vue'

import { primeVueOptions } from '@/theme/graphite'
import Banner from './Banner.vue'
import ConfirmDialog from './ConfirmDialog.vue'
import DataTable from './DataTable.vue'
import EmptyState from './EmptyState.vue'
import OutcomeBadge from './OutcomeBadge.vue'
import StatusBadge from './StatusBadge.vue'
import { CLAIM_STATUSES, EMPTY_STATES, POLICY_STATUSES, STATUS_TONE, type EmptyStateProps, type Status } from './types'

const global = { plugins: [[PrimeVue, primeVueOptions]] as never }
const attach = () => {
  const el = document.createElement('div')
  document.body.appendChild(el)
  return el
}
afterEach(() => {
  document.body.innerHTML = ''
})

describe('status-badge', () => {
  const tones: Record<Status, string> = {
    'In progress': 'info',
    Ingesting: 'info',
    'In review': 'info',
    'Ready for review': 'warning',
    Completed: 'success',
    Active: 'success',
    'Ingestion failed': 'danger',
    Archived: 'muted',
  }
  it.each([...CLAIM_STATUSES, ...POLICY_STATUSES])('renders %s with its pair, text and not focusable', (status) => {
    const w = mount(StatusBadge, { props: { status } })
    expect(w.text()).toBe(status)
    expect(w.classes()).toContain(`status-badge-${tones[status]}`)
    expect(STATUS_TONE[status]).toBe(tones[status])
    expect(w.element.tagName).toBe('SPAN')
    expect(w.attributes('tabindex')).toBeUndefined()
  })

  it('rejects an unknown status at compile time', () => {
    // @ts-expect-error unknown status
    const bad: InstanceType<typeof StatusBadge>['$props'] = { status: 'Pending' }
    expect(bad).toBeDefined()
  })
})

describe('outcome-badge', () => {
  it.each([
    ['replace', 'Replace', 'accent'],
    ['repair', 'Repair', 'success'],
    ['reject', 'Reject', 'danger'],
    ['awaiting_review', 'Awaiting review', 'warning'],
    [null, '–', 'muted'],
  ])('renders %s as %s in the %s tone, as text', (outcome, text, tone) => {
    const w = mount(OutcomeBadge, { props: { outcome } })
    expect(w.text()).toBe(text)
    expect(w.classes()).toContain(`outcome-badge-${tone}`)
    expect(w.element.tagName).toBe('SPAN')
    expect(w.attributes('tabindex')).toBeUndefined()
  })
})

describe('banner', () => {
  it.each(['info', 'warning', 'danger'] as const)('%s shows a text label beside the message', (variant) => {
    const w = mount(Banner, { props: { variant, message: 'Something happened.' }, global })
    expect(w.classes()).toContain(`banner-${variant}`)
    expect(w.text()).toContain('Something happened.')
    expect(w.find('.banner-label').text().length).toBeGreaterThan(0)
    expect(w.find('button').exists()).toBe(false)
  })

  it('emits action when clicked and stays; has no dismiss control', async () => {
    const w = mount(Banner, { props: { variant: 'danger', message: 'Saving failed.', action: { label: 'Retry' } }, global })
    expect(w.findAll('button')).toHaveLength(1)
    await w.find('button').trigger('click')
    expect(w.emitted('action')).toHaveLength(1)
    expect(w.find('.banner').exists()).toBe(true)
  })

  it('a saving-failed banner leaves entered form values untouched', async () => {
    const value = ref('typed value')
    const failed = ref(false)
    const Form = {
      setup: () => () => h('form', [h('input', { value: value.value }), failed.value ? h(Banner, { variant: 'danger', message: 'Saving failed.' }) : null]),
    }
    const w = mount(Form, { global, attachTo: attach() })
    failed.value = true
    await nextTick()
    expect(w.find('.banner').exists()).toBe(true)
    expect((w.find('input').element as HTMLInputElement).value).toBe('typed value')
  })

  it('rejects an unknown variant at compile time', () => {
    // @ts-expect-error unknown variant
    const bad: InstanceType<typeof Banner>['$props'] = { variant: 'success', message: 'x' }
    expect(bad).toBeDefined()
  })
})

describe('empty-state', () => {
  it.each([
    ['claims', 'No claims yet.', 'New claim'],
    ['review', 'Nothing awaiting review.', undefined],
    ['policies', 'No policies uploaded.', 'Upload policy'],
  ] as const)('%s renders exact strings', async (key, title, action) => {
    const w = mount(EmptyState, { props: EMPTY_STATES[key] as EmptyStateProps, global })
    expect(w.find('.empty-title').text()).toBe(title)
    const buttons = w.findAll('button')
    if (!action) return expect(buttons).toHaveLength(0)
    expect(buttons).toHaveLength(1)
    expect(buttons[0].text()).toBe(action)
    await buttons[0].trigger('click')
    expect(w.emitted('action')).toHaveLength(1)
  })

  it('shows one muted sentence when given', () => {
    const w = mount(EmptyState, { props: { title: 'T', message: 'A sentence.' }, global })
    expect(w.find('.empty-message').text()).toBe('A sentence.')
  })

  it('rejects a second action at compile time', () => {
    const a = { label: 'One' }
    // @ts-expect-error only one action allowed
    const two: InstanceType<typeof EmptyState>['$props'] = { title: 'T', action: [a, a] }
    // @ts-expect-error no second action prop
    const extra: InstanceType<typeof EmptyState>['$props'] = { title: 'T', action: a, secondAction: a }
    expect([two, extra]).toBeDefined()
  })
})

describe('confirm-dialog', () => {
  function mountDialog(extra: Record<string, unknown> = {}) {
    const trigger = document.createElement('button')
    document.body.appendChild(trigger)
    trigger.focus()
    const w = mount(ConfirmDialog, {
      props: { open: false, title: 'Delete brand', message: 'This cannot be undone.', actionLabel: 'Delete', destructive: true, ...extra },
      global,
      attachTo: attach(),
    })
    return { w, trigger }
  }
  const buttons = (w: ReturnType<typeof mountDialog>['w']) => w.findAll('button')

  it('opens with Cancel focused, title, sentence, two buttons, destructive action repeating the verb', async () => {
    const { w } = mountDialog()
    expect(w.find('.dialog').exists()).toBe(false)
    await w.setProps({ open: true })
    await nextTick()
    const [cancel, action] = buttons(w)
    expect(w.find('.dialog-title').text()).toBe('Delete brand')
    expect(cancel.text()).toBe('Cancel')
    expect(action.text()).toBe('Delete')
    expect(action.classes()).toContain('p-button-danger')
    expect(cancel.classes()).toContain('p-button-secondary')
    expect(document.activeElement).toBe(cancel.element)
    w.unmount()
  })

  it('Esc closes and focus returns to the trigger', async () => {
    const { w, trigger } = mountDialog()
    await w.setProps({ open: true })
    await nextTick()
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    expect(w.emitted('update:open')?.at(-1)).toEqual([false])
    await w.setProps({ open: false })
    await nextTick()
    expect(document.activeElement).toBe(trigger)
    w.unmount()
  })

  it('traps Tab focus inside', async () => {
    const { w } = mountDialog()
    await w.setProps({ open: true })
    await nextTick()
    const [cancel, action] = buttons(w)
    ;(action.element as HTMLElement).focus()
    const tab = new KeyboardEvent('keydown', { key: 'Tab', cancelable: true })
    window.dispatchEvent(tab)
    expect(tab.defaultPrevented).toBe(true)
    expect(document.activeElement).toBe(cancel.element)
    const back = new KeyboardEvent('keydown', { key: 'Tab', shiftKey: true, cancelable: true })
    window.dispatchEvent(back)
    expect(document.activeElement).toBe(action.element)
    ;(document.activeElement as HTMLElement).blur()
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', cancelable: true }))
    expect(document.activeElement).toBe(cancel.element)
    w.unmount()
  })

  it('refuses a second dialog while one is open', async () => {
    const a = mountDialog()
    const b = mountDialog({ title: 'Second' })
    await a.w.setProps({ open: true })
    await b.w.setProps({ open: true })
    await nextTick()
    expect(b.w.emitted('refused')).toHaveLength(1)
    expect(b.w.emitted('update:open')?.at(-1)).toEqual([false])
    expect(a.w.find('.dialog').exists()).toBe(true)
    expect(b.w.find('.dialog').exists()).toBe(false)
    await a.w.setProps({ open: false })
    await b.w.setProps({ open: false })
    await b.w.setProps({ open: true })
    await nextTick()
    expect(b.w.emitted('refused')).toHaveLength(1)
    expect(b.w.find('.dialog').exists()).toBe(true)
    a.w.unmount()
    b.w.unmount()
  })

  it('action is busy and disabled until its call returns, then closes', async () => {
    let finish!: () => void
    const { w } = mountDialog({ action: () => new Promise<void>((r) => (finish = r)) })
    await w.setProps({ open: true })
    await nextTick()
    await buttons(w)[1].trigger('click')
    expect(buttons(w)[1].text()).toBe('Saving...')
    expect(buttons(w)[1].attributes('disabled')).toBeDefined()
    finish()
    await new Promise((r) => setTimeout(r))
    expect(w.emitted('update:open')?.at(-1)).toEqual([false])
    await w.setProps({ open: false })
    w.unmount()
  })

  it('Esc and Cancel do nothing while the action is busy', async () => {
    let finish!: () => void
    const { w } = mountDialog({ action: () => new Promise<void>((r) => (finish = r)) })
    await w.setProps({ open: true })
    await nextTick()
    await buttons(w)[1].trigger('click')
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    expect(buttons(w)[0].attributes('disabled')).toBeDefined()
    await buttons(w)[0].trigger('click')
    expect(w.emitted('update:open')).toBeUndefined()
    finish()
    await new Promise((r) => setTimeout(r))
    expect(w.emitted('update:open')).toEqual([[false]])
    await w.setProps({ open: false })
    w.unmount()
  })

  it('does not close again after the action settles if already closed', async () => {
    let finish!: () => void
    const { w } = mountDialog({ action: () => new Promise<void>((r) => (finish = r)) })
    await w.setProps({ open: true })
    await nextTick()
    await buttons(w)[1].trigger('click')
    await w.setProps({ open: false })
    finish()
    await new Promise((r) => setTimeout(r))
    expect(w.emitted('update:open')).toBeUndefined()
    w.unmount()
  })

  it('a failing action re-enables the button and keeps the dialog open', async () => {
    const { w } = mountDialog({ action: () => Promise.reject(new Error('x')) })
    await w.setProps({ open: true })
    await nextTick()
    await buttons(w)[1].trigger('click')
    await new Promise((r) => setTimeout(r))
    expect(w.emitted('failed')).toHaveLength(1)
    expect(buttons(w)[1].text()).toBe('Delete')
    expect(buttons(w)[1].attributes('disabled')).toBeUndefined()
    expect(w.emitted('update:open')).toBeUndefined()
    await w.setProps({ open: false })
    w.unmount()
  })
})

describe('data-table', () => {
  const columns = [
    { key: 'id', header: 'ID', searchable: true, mono: true },
    { key: 'name', header: 'Name', searchable: true },
    { key: 'note', header: 'Note' },
  ]
  const mk = (n: number) =>
    Array.from({ length: n }, (_, i) => ({
      id: `R${i + 1}`,
      name: i === 2 ? 'AbCdef' : `Item ${i + 1}`,
      note: 'zzz',
      at: new Date(Date.UTC(2026, 0, 1 + i)).toISOString(),
    }))
  const m = (props: Record<string, unknown> = {}, slots: Record<string, unknown> = {}) =>
    mount(DataTable, { props: { columns, rows: mk(3), sortKey: 'at', ...props }, slots: slots as never, global })
  const ids = (w: ReturnType<typeof m>) => w.findAll('tbody tr').map((r) => r.find('td').text())

  it('renders header, mono ID and slotted cell', () => {
    const seen: unknown[] = []
    const w = mount(DataTable, {
      props: { columns, rows: mk(3), sortKey: 'at' },
      slots: {
        'cell-note': (p: { row: { id: string }; value: unknown }) => {
          seen.push({ row: p.row.id, value: p.value })
          return h('b', { class: 'x' }, `${p.row.id}!`)
        },
      },
      global,
    })
    expect(w.findAll('th').map((t) => t.text())).toEqual(['ID', 'Name', 'Note'])
    expect(w.find('td .dt-mono').exists()).toBe(true)
    expect(w.findAll('.x').map((x) => x.text())).toEqual(['R3!', 'R2!', 'R1!'])
    expect(seen[0]).toEqual({ row: 'R3', value: 'zzz' })
  })
  it('emits row-click with id', async () => {
    const w = m()
    await w.findAll('tbody tr')[0].trigger('click')
    expect(w.emitted('row-click')![0]).toEqual(['R3'])
  })
  it('row Enter and Space emit row-click', async () => {
    const w = m()
    const tr = w.findAll('tbody tr')[1]
    expect(tr.attributes('tabindex')).toBe('0')
    await tr.trigger('keydown', { key: 'Enter' })
    await tr.trigger('keydown', { key: ' ' })
    expect(w.emitted('row-click')).toEqual([['R2'], ['R2']])
  })
  it('hides search and count while loading or failed', () => {
    expect(m({ loading: true }).find('.dt-search').exists()).toBe(false)
    expect(m({ error: 'x' }).find('.dt-search').exists()).toBe(false)
    expect(m().find('.dt-search').exists()).toBe(true)
  })
  it('search resets to page 1', async () => {
    const w = m({ rows: mk(60) })
    await w.findAll('.dt-pager button').find((b) => b.text() === '2')!.trigger('click')
    expect(w.find('.dt-range').text()).toBe('Rows 26-50 of 60')
    await w.find('input').setValue('item')
    expect(w.find('.dt-range').text()).toBe('Rows 1-25 of 59')
  })
  it('shows plural counts', async () => {
    const w = m()
    expect(w.find('.dt-count').text()).toBe('3 results')
    await w.find('input').setValue('nomatch')
    expect(w.find('.dt-count').text()).toBe('0 results')
  })
  it('searches case-insensitively, shows count, resets page', async () => {
    const w = m({ rows: mk(60) })
    await w.findAll('.dt-pager button').at(-1)!.trigger('click')
    await w.find('input').setValue('abc')
    expect(ids(w)).toEqual(['R3'])
    expect(w.find('.dt-count').text()).toBe('1 result')
    expect(w.find('.dt-pager').exists()).toBe(false)
  })
  it('hides search when no column is searchable', () => {
    expect(m({ columns: [{ key: 'id', header: 'ID' }] }).find('input').exists()).toBe(false)
  })
  it('shows the empty slot when nothing matches', async () => {
    const w = m({}, { empty: '<p class="none">None</p>' })
    await w.find('input').setValue('nomatch')
    expect(w.find('.none').exists()).toBe(true)
    expect(w.find('table').exists()).toBe(false)
  })
  it('sorts newest first, asc overrides', () => {
    expect(ids(m())).toEqual(['R3', 'R2', 'R1'])
    expect(ids(m({ sortDirection: 'asc' }))).toEqual(['R1', 'R2', 'R3'])
  })
  it('pages at 25', async () => {
    const w = m({ rows: mk(60) })
    expect(w.find('.dt-range').text()).toBe('Rows 1-25 of 60')
    const btn = (l: string) => w.findAll('.dt-pager button').find((b) => b.text() === l)!
    expect(btn('Previous').attributes('disabled')).toBeDefined()
    await btn('3').trigger('click')
    expect(w.find('.dt-range').text()).toBe('Rows 51-60 of 60')
    expect(btn('Next').attributes('disabled')).toBeDefined()
    expect(btn('3').classes()).toContain('dt-page-current')
    await btn('Previous').trigger('click')
    await btn('Previous').trigger('click')
    await btn('Next').trigger('click')
    expect(w.find('.dt-range').text()).toBe('Rows 26-50 of 60')
    await btn('Previous').trigger('click')
    expect(w.find('.dt-range').text()).toBe('Rows 1-25 of 60')
  })
  it('has no pagination for 25 rows', () => {
    expect(m({ rows: mk(25) }).find('.dt-pager').exists()).toBe(false)
  })
  it('loading shows skeleton rows with header', () => {
    const w = m({ loading: true })
    expect(w.findAll('th')).toHaveLength(3)
    expect(w.findAll('.dt-skeleton').length).toBeGreaterThan(0)
  })
  it('error shows danger banner with Retry', async () => {
    const w = m({ error: 'Could not load.' })
    expect(w.find('.banner-danger').text()).toContain('Could not load.')
    expect(w.findAll('tbody tr')).toHaveLength(1)
    expect(w.find('tbody tr .banner').exists()).toBe(true)
    await w.find('.banner button').trigger('click')
    expect(w.emitted('retry')).toHaveLength(1)
  })
})

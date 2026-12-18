import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { json, mountApp, stubApi, type Handler } from '@/test-utils'
import { noticePath, relativeTime } from '@/api/notifications'

const note = (id: string, kind: string, target: string, read = false) => ({
  id, kind, target_id: target, label: `label ${id}`, read, created_at: new Date().toISOString(),
})
const mounted: VueWrapper[] = []
let unread = 2
let calls: Request[] = []

async function open(extra: Record<string, Handler> = {}, items = [note('1', 'claim_escalated', '9'), note('2', 'claim_decided', '4', true)]) {
  calls = stubApi({
    'GET /api/auth/me': () => json(200, { username: 'a', role: 'admin' }),
    'GET /api/notifications/unread': () => json(200, { ok: true, result: { unread } }),
    'GET /api/notifications': () => json(200, { ok: true, result: { items, unread } }),
    'POST /api/notifications/1/read': () => json(200, { ok: true, result: { ...items[0], read: true } }),
    'GET /api/claims/9': () => json(404, { ok: false, error: { code: 'NotFound', message: 'x', details: null } }),
    'GET /api/claims/all': () => json(200, { ok: true, result: { items: [], total: 0, page: 1, page_size: 25 } }),
    ...extra,
  })
  const m = await mountApp('/all-claims', document.body)
  mounted.push(m.wrapper as VueWrapper)
  await flushPromises()
  return m
}

beforeEach(() => {
  document.cookie = 'csrftoken=tok'
  unread = 2
  vi.useFakeTimers({ shouldAdvanceTime: true })
})
afterEach(() => {
  mounted.splice(0).forEach((w) => w.unmount())
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('NotificationBell', () => {
  it('shows the unread count and hides it at zero', async () => {
    unread = 0
    const { wrapper } = await open()
    expect(wrapper.find('[data-testid=unread-count]').exists()).toBe(false)
    unread = 3
    const again = await open()
    expect(again.wrapper.get('[data-testid=unread-count]').text()).toBe('3')
  })

  it('polls every 30 seconds while visible', async () => {
    await open()
    const before = calls.filter((c) => c.url.endsWith('/api/notifications/unread')).length
    await vi.advanceTimersByTimeAsync(30_000)
    expect(calls.filter((c) => c.url.endsWith('/api/notifications/unread')).length).toBe(before + 1)
  })

  it('lists notifications and returns focus to the bell on Escape', async () => {
    const { wrapper } = await open()
    const bell = wrapper.get('button.bell')
    await bell.trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.item')).toHaveLength(2)
    expect(wrapper.findAll('.dot.on')).toHaveLength(1)
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    await flushPromises()
    expect(wrapper.find('.panel').exists()).toBe(false)
    expect(document.activeElement).toBe(bell.element)
  })

  it('says "No notifications." when empty', async () => {
    const { wrapper } = await open({}, [])
    await wrapper.get('button.bell').trigger('click')
    await flushPromises()
    expect(wrapper.get('.panel').text()).toBe('No notifications.')
  })

  it('opening one marks it read, drops the count and navigates; a gone claim does not break the bell', async () => {
    const { wrapper, router } = await open()
    await wrapper.get('button.bell').trigger('click')
    await flushPromises()
    await wrapper.findAll('.item')[0]!.trigger('click')
    await flushPromises()
    expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/api/notifications/1/read'))).toBe(true)
    expect(wrapper.get('[data-testid=unread-count]').text()).toBe('1')
    await vi.waitFor(() => expect(router.currentRoute.value.path).toBe('/claims/9'))
    await flushPromises()
    expect(wrapper.text()).toContain('This claim no longer exists.')
    expect(wrapper.find('button.bell').exists()).toBe(true)
  })
})

describe('notice helpers', () => {
  it('routes each kind to its target', () => {
    expect(noticePath({ kind: 'claim_decided', target_id: '4' })).toBe('/claims/4/outcome')
    expect(noticePath({ kind: 'claim_escalated', target_id: '9' })).toBe('/claims/9')
    expect(noticePath({ kind: 'policy_ready', target_id: '7' })).toBe('/policies/7/view')
  })
  it('words relative time', () => {
    const now = Date.parse('2026-12-18T12:00:00Z')
    expect(relativeTime('2026-12-18T11:59:30Z', now)).toBe('just now')
    expect(relativeTime('2026-12-18T11:15:00Z', now)).toBe('45 min ago')
    expect(relativeTime('2026-12-18T09:00:00Z', now)).toBe('3 h ago')
    expect(relativeTime('2026-12-16T12:00:00Z', now)).toBe('2 d ago')
  })
})

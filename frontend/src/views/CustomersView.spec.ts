import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { json, mountApp, stubApi, type Handler } from '@/test-utils'

const me = (role: string) => ({ 'GET /api/auth/me': () => json(200, { username: 'u', role }) })
const cust = (id: string, name: string, over: Record<string, unknown> = {}) => ({
  id, kind: 'person', name, contact_person: '', phone: '555123', email: `${name.toLowerCase().replace(/ /g, '')}@x.co`, address: '1 Road', created_at: '2026-01-01T00:00:00Z', ...over,
})
const page = (items: unknown[], total = items.length, p = 1) => () => json(200, { ok: true, result: { items, total, page: p, page_size: 25 } })
const mounted: VueWrapper[] = []
async function open(path: string, handlers: Record<string, Handler>, role = 'technician') {
  const calls = stubApi({ ...me(role), ...handlers })
  const m = await mountApp(path)
  mounted.push(m.wrapper as VueWrapper)
  return { ...m, calls }
}
const names = (w: VueWrapper) => w.findAll('tbody tr td:first-child').map((e) => e.text())
const click = async (w: VueWrapper, text: string) => {
  await w.findAll('button').find((x) => x.text() === text)!.trigger('click')
  await flushPromises()
}

beforeEach(() => {
  document.cookie = 'csrftoken=tok'
})
afterEach(() => {
  mounted.splice(0).forEach((w) => w.unmount())
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('CustomersView', () => {
  it('lists name, type tag, phone and email from the backend page', async () => {
    const { wrapper } = await open('/customers', {
      'GET /api/customers': page([cust('1', 'Ada Lovelace'), cust('2', 'Engine Co', { kind: 'company' })]),
    })
    expect(names(wrapper)).toEqual(['Ada Lovelace', 'Engine Co'])
    expect(wrapper.text()).toContain('Company')
    expect(wrapper.text()).toContain('2 customers')
  })

  it('shows the empty state with New customer, and the form opens', async () => {
    const { wrapper } = await open('/customers', { 'GET /api/customers': page([]) })
    expect(wrapper.get('.empty-title').text()).toBe('No customers yet.')
    await click(wrapper, 'New customer')
    expect(wrapper.find('form[aria-label="Customer"]').exists()).toBe(true)
  })

  it('searches on the backend after a pause, resets to page 1 and says when nothing matches', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const urls: string[] = []
    const { wrapper } = await open('/customers', {
      'GET /api/customers': (req) => {
        urls.push(new URL(req.url).search)
        return new URL(req.url).searchParams.get('q') === 'zzz' ? page([])() : page([cust('1', 'Ada')], 40)()
      },
    })
    await wrapper.get('input[aria-label="Search customers"]').setValue('zzz')
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    expect(urls.at(-1)).toContain('q=zzz')
    expect(urls.at(-1)).toContain('page=1')
    expect(wrapper.get('.empty-title').text()).toBe('No customers match.')
  })

  it('pages through the backend', async () => {
    const { wrapper, calls } = await open('/customers', {
      'GET /api/customers': (req) => {
        const p = Number(new URL(req.url).searchParams.get('page'))
        return page([cust(String(p), `Page ${p}`)], 30, p)()
      },
    })
    expect(wrapper.text()).toContain('Rows 1-25 of 30')
    await click(wrapper, 'Next')
    expect(names(wrapper)).toEqual(['Page 2'])
    expect(new URL(calls.at(-1)!.url).searchParams.get('page')).toBe('2')
  })

  it('creating a customer returns to the list with the new row', async () => {
    let created = false
    const { wrapper } = await open('/customers', {
      'GET /api/customers': () => page(created ? [cust('9', 'New One')] : [])(),
      'POST /api/customers': () => {
        created = true
        return json(200, { ok: true, result: cust('9', 'New One') })
      },
    })
    await click(wrapper, 'New customer')
    await wrapper.get('input[aria-label="Name"]').setValue('New One')
    await wrapper.get('input[aria-label="Phone"]').setValue('555123')
    await wrapper.get('input[aria-label="Email"]').setValue('n@x.co')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(names(wrapper)).toEqual(['New One'])
    expect(wrapper.find('form').exists()).toBe(false)
  })

  it('shows a danger banner with Retry when loading fails', async () => {
    let n = 0
    const { wrapper } = await open('/customers', {
      'GET /api/customers': () => (n++ === 0 ? json(503, { ok: false, error: { code: 'Transient', message: 'Down', details: null } }) : page([cust('1', 'Ada')])()),
    })
    expect(wrapper.get('[role=alert]').text()).toContain('Down')
    await click(wrapper, 'Retry')
    expect(names(wrapper)).toEqual(['Ada'])
  })

  it('opens the detail: technician sees no Edit, admin does and can save', async () => {
    const handlers = {
      'GET /api/customers': page([cust('1', 'Ada')]),
      'GET /api/customers/1': () => json(200, { ok: true, result: cust('1', 'Ada') }),
      'PATCH /api/customers/1': () => json(200, { ok: true, result: cust('1', 'Ada B') }),
    }
    const tech = await open('/customers', handlers)
    await tech.wrapper.get('tbody tr').trigger('click')
    await vi.waitFor(() => expect(tech.router.currentRoute.value.path).toBe('/customers/1'))
    await flushPromises()
    expect(tech.wrapper.text()).toContain('555123')
    expect(tech.wrapper.findAll('button').map((b) => b.text())).not.toContain('Edit')

    const admin = await open('/customers/1', handlers, 'admin')
    await click(admin.wrapper, 'Edit')
    await admin.wrapper.get('input[aria-label="Name"]').setValue('Ada B')
    await admin.wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(admin.wrapper.get('h1').text()).toBe('Ada B')
    expect(admin.wrapper.find('form').exists()).toBe(false)
  })
})

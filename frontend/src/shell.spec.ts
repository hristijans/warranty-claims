import { flushPromises } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { json, mountApp, stubApi } from './test-utils'

const as = (role: string) => ({ 'GET /api/auth/me': () => json(200, { username: 'u', role }) })
const navLabels = (w: { findAll: (s: string) => { map: <T>(f: (e: { text: () => string }) => T) => T[] } }) =>
  w.findAll('.nav-item').map((e) => e.text())

afterEach(() => vi.unstubAllGlobals())

describe('app shell', () => {
  it('technician sees New claim, My claims, Customers only', async () => {
    stubApi(as('technician'))
    const { wrapper } = await mountApp('/claims/new')
    expect(navLabels(wrapper)).toEqual(['New claim', 'My claims', 'Customers', 'Sign out'])
    expect(wrapper.find('.nav-label').exists()).toBe(false)
    expect(wrapper.get('.shell-brand').text()).toBe('Warranty Claims')
  })

  it('admin sees Customers, an Admin label and four admin items', async () => {
    stubApi(as('admin'))
    const { wrapper } = await mountApp('/customers')
    expect(navLabels(wrapper)).toEqual([
      'Customers',
      'Policies',
      'Brands and types',
      'Awaiting review',
      'All claims',
      'Sign out',
    ])
    expect(wrapper.get('.nav-label').text()).toBe('Admin')
  })

  it('forbidden direct URL shows the message inside the shell, item absent', async () => {
    stubApi(as('technician'))
    const { wrapper, router } = await mountApp('/policies')
    expect(router.currentRoute.value.name).toBe('forbidden')
    expect(wrapper.get('.shell main h1').text()).toBe('You do not have access.')
    expect(navLabels(wrapper)).not.toContain('Policies')
  })

  it('Builder gets the access page with only Sign out in the nav', async () => {
    stubApi(as('builder'))
    const { wrapper } = await mountApp('/')
    expect(wrapper.get('h1').text()).toBe('You do not have access.')
    expect(navLabels(wrapper)).toEqual(['Sign out'])
  })

  it('technician can open /customers', async () => {
    stubApi(as('technician'))
    const { wrapper, router } = await mountApp('/customers')
    expect(router.currentRoute.value.name).toBe('customers')
    expect(wrapper.get('h1').text()).toBe('Customers')
  })

  it('admin opening /claims/new gets the access message inside the shell', async () => {
    stubApi(as('admin'))
    const { wrapper, router } = await mountApp('/claims/new')
    expect(router.currentRoute.value.name).toBe('forbidden')
    expect(wrapper.get('.shell main h1').text()).toBe('You do not have access.')
  })

  it('store_manager nav contains only Sign out', async () => {
    stubApi(as('store_manager'))
    const { wrapper } = await mountApp('/')
    expect(navLabels(wrapper)).toEqual(['Sign out'])
  })

  it('every admin route renders its title as the placeholder', async () => {
    stubApi(as('admin'))
    for (const [path, title] of [
      ['/policies', 'Policies'],
      ['/brands', 'Brands and types'],
      ['/review', 'Awaiting review'],
      ['/all-claims', 'All claims'],
    ]) {
      const { wrapper } = await mountApp(path)
      expect(wrapper.get('h1').text()).toBe(title)
      wrapper.unmount()
    }
  })

  it('only the current item is active and it follows navigation', async () => {
    stubApi(as('technician'))
    const { wrapper, router } = await mountApp('/claims/new')
    const active = () => wrapper.findAll('.nav-item-active').map((e) => e.text())
    expect(active()).toEqual(['New claim'])
    await router.push('/claims')
    await flushPromises()
    expect(active()).toEqual(['My claims'])
    await router.push('/customers')
    await flushPromises()
    expect(active()).toEqual(['Customers'])
  })

  it('Sign out in the nav signs out and returns to Login outside the shell', async () => {
    const calls = stubApi({
      ...as('technician'),
      'GET /api/auth/csrf': () => new Response(null, { status: 204 }),
      'POST /api/auth/logout': () => new Response(null, { status: 204 }),
    })
    const { wrapper, router } = await mountApp('/claims/new')
    await wrapper.get('.nav-signout').trigger('click')
    await flushPromises()
    await flushPromises()
    expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/api/auth/logout'))).toBe(true)
    await vi.waitFor(() => expect(router.currentRoute.value.name).toBe('login'))
    await flushPromises()
    expect(wrapper.find('.shell').exists()).toBe(false)
  })

  it('Login is outside the shell', async () => {
    stubApi({ 'GET /api/auth/me': () => json(401, {}) })
    const { wrapper } = await mountApp('/login')
    expect(wrapper.find('.shell').exists()).toBe(false)
  })
})

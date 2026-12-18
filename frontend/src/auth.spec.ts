import { flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useAuthStore } from './stores/auth'
import { json, mountApp, stubApi } from './test-utils'

const tech = { username: 'tina', role: 'technician' }
const admin = { username: 'ada', role: 'admin' }
const builder = { username: 'bob', role: 'builder' }

const signedOut = { 'GET /api/auth/me': () => json(401, { detail: 'Unauthorized' }) }
const loginOk = (user: object) => ({
  ...signedOut,
  'GET /api/auth/csrf': () => new Response(null, { status: 204 }),
  'POST /api/auth/login': () => json(200, user),
  'GET /api/customers': () => json(200, { ok: true, result: { items: [], total: 0, page: 1, page_size: 25 } }),
})

async function signIn(wrapper: Awaited<ReturnType<typeof mountApp>>['wrapper'], pw = 'pw') {
  await wrapper.get('#username').setValue('tina')
  await wrapper.get('#password').setValue(pw)
  await wrapper.get('form').trigger('submit')
  await settle()
}

// lazy route components resolve across macrotasks, so flushPromises alone is not enough
async function settle() {
  await new Promise((r) => setTimeout(r, 400))
  await flushPromises()
}

beforeEach(() => {
  document.cookie = 'csrftoken=tok123'
})
afterEach(() => {
  vi.unstubAllGlobals()
  document.cookie = 'csrftoken=; expires=Thu, 01 Jan 1970 00:00:00 GMT'
})

describe('login', () => {
  it('signs in, stores user, fetches csrf first, sends X-CSRFToken, lands by role', async () => {
    const calls = stubApi(loginOk(tech))
    const { wrapper, router } = await mountApp('/login')
    expect(wrapper.get('label[for=username]').text()).toBe('Username')
    expect(wrapper.get('label[for=password]').text()).toBe('Password')
    await signIn(wrapper)
    expect(useAuthStore().user).toEqual(tech)
    // the lazily loaded claim form is heavy on a cold start
    await vi.waitFor(() => expect(router.currentRoute.value.fullPath).toBe('/claims/new'), { timeout: 5000 })
    const paths = calls.map((c) => `${c.method} ${new URL(c.url).pathname}`)
    expect(paths.indexOf('GET /api/auth/csrf')).toBeLessThan(paths.indexOf('POST /api/auth/login'))
    const post = calls.find((c) => c.method === 'POST')!
    expect(post.headers.get('X-CSRFToken')).toBe('tok123')
    expect(await post.clone().json()).toEqual({ username: 'tina', password: 'pw' })
  })

  it('admin lands on /customers', async () => {
    stubApi(loginOk(admin))
    const { wrapper, router } = await mountApp('/login')
    await signIn(wrapper)
    expect(router.currentRoute.value.fullPath).toBe('/customers')
  })

  it('returns to the requested URL after deep-link sign-in', async () => {
    stubApi(loginOk(admin))
    const { wrapper, router } = await mountApp('/customers')
    expect(router.currentRoute.value.fullPath).toBe('/login?redirect=/customers')
    await signIn(wrapper)
    expect(router.currentRoute.value.fullPath).toBe('/customers')
  })

  it('ignores an off-site redirect target', async () => {
    stubApi(loginOk(admin))
    const { wrapper, router } = await mountApp('/login?redirect=//evil.example')
    await signIn(wrapper)
    expect(router.currentRoute.value.fullPath).toBe('/customers')
  })

  it('shows a generic inline error on 401, keeps username, clears password', async () => {
    stubApi({
      ...loginOk(tech),
      'POST /api/auth/login': () => json(401, { detail: 'Invalid credentials' }),
    })
    const { wrapper, router } = await mountApp('/login')
    await signIn(wrapper, 'wrong')
    expect(wrapper.get('[role=alert]').text()).toBe('Invalid credentials')
    expect((wrapper.get('#username').element as HTMLInputElement).value).toBe('tina')
    expect((wrapper.get('#password').element as HTMLInputElement).value).toBe('')
    expect(useAuthStore().user).toBeNull()
    expect(router.currentRoute.value.name).toBe('login')
  })

  it('shows Saving..., disables the button and does not double submit', async () => {
    let release!: () => void
    const gate = new Promise<void>((r) => (release = r))
    const calls = stubApi({
      ...loginOk(tech),
      'POST /api/auth/login': async () => {
        await gate
        return json(200, tech)
      },
    })
    const { wrapper } = await mountApp('/login')
    await wrapper.get('#username').setValue('tina')
    await wrapper.get('#password').setValue('pw')
    await wrapper.get('form').trigger('submit')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const button = wrapper.get('button[type=submit]')
    expect(button.text()).toBe('Saving...')
    expect(button.attributes('disabled')).toBeDefined()
    release()
    await flushPromises()
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1)
  })
})

describe('routing and roles', () => {
  it('shows the access page for a wrong role without looping', async () => {
    stubApi({ 'GET /api/auth/me': () => json(200, tech) })
    const { wrapper, router } = await mountApp('/policies')
    expect(router.currentRoute.value.name).toBe('forbidden')
    expect(wrapper.text()).toContain('You do not have access.')
  })

  it('Builder lands on the access page with a Sign out control', async () => {
    stubApi({ 'GET /api/auth/me': () => json(200, builder) })
    const { wrapper, router } = await mountApp('/')
    expect(router.currentRoute.value.name).toBe('forbidden')
    expect(wrapper.text()).toContain('You do not have access.')
    expect(wrapper.text()).toContain('Sign out')
  })

  it('restores the session from /me on reload and stays on the page', async () => {
    stubApi({ 'GET /api/auth/me': () => json(200, admin) })
    const { wrapper, router } = await mountApp('/customers')
    expect(router.currentRoute.value.fullPath).toBe('/customers')
    expect(wrapper.get('h1').text()).toBe('Customers')
    expect(useAuthStore().user).toEqual(admin)
  })

  it('goes to Login when /me returns 401', async () => {
    stubApi(signedOut)
    const { router } = await mountApp('/claims/new')
    expect(router.currentRoute.value.name).toBe('login')
  })

  it('clears the store and returns to Login when any request returns 401', async () => {
    stubApi({ 'GET /api/auth/me': () => json(200, tech), 'POST /api/auth/logout': () => json(401, {}) })
    const { router } = await mountApp('/claims/new')
    const { client } = await import('./api/client')
    await client.POST('/api/auth/logout')
    await flushPromises()
    expect(useAuthStore().user).toBeNull()
    expect(router.currentRoute.value.name).toBe('login')
  })
})

describe('landing and unknown paths', () => {
  it.each([
    ['/', tech, '/claims/new'],
    ['/login', tech, '/claims/new'],
    ['/', admin, '/customers'],
    ['/login', admin, '/customers'],
    ['/nope/missing', tech, '/claims/new'],
    ['/nope/missing', admin, '/customers'],
  ])('%s signed in as %o ends on %s', async (path, user, expected) => {
    stubApi({ 'GET /api/auth/me': () => json(200, user) })
    const { router } = await mountApp(path)
    await settle()
    expect(router.currentRoute.value.fullPath).toBe(expected)
  })

  it.each(['/', '/nope/missing'])('%s signed out ends on login', async (path) => {
    stubApi(signedOut)
    const { router } = await mountApp(path)
    await settle()
    expect(router.currentRoute.value.name).toBe('login')
  })

  it('shows a retry message when login returns 500 and re-enables the button', async () => {
    stubApi({ ...loginOk(tech), 'POST /api/auth/login': () => json(500, { detail: 'boom' }) })
    const { wrapper } = await mountApp('/login')
    await signIn(wrapper)
    expect(wrapper.get('[role=alert]').text()).toBe('Could not sign in. Try again.')
    const button = wrapper.get('button[type=submit]')
    expect(button.text()).not.toBe('Saving...')
    expect(button.attributes('disabled')).toBeUndefined()
    expect(useAuthStore().user).toBeNull()
  })
})

describe('sign out', () => {
  it('posts logout with CSRF, clears state, replaces to Login; Back cannot reach protected page', async () => {
    const calls = stubApi({
      'GET /api/auth/me': () => json(200, tech),
      'GET /api/auth/csrf': () => new Response(null, { status: 204 }),
      'POST /api/auth/logout': () => new Response(null, { status: 204 }),
    })
    const { wrapper, router } = await mountApp('/claims/new')
    await wrapper.get('.nav-signout').trigger('click')
    await flushPromises()
    const logout = calls.find((c) => c.method === 'POST')!
    expect(logout.headers.get('X-CSRFToken')).toBe('tok123')
    expect(useAuthStore().user).toBeNull()
    expect(router.currentRoute.value.name).toBe('login')
    router.back()
    await flushPromises()
    expect(router.currentRoute.value.name).toBe('login')
  })

  it('still clears local state when logout fails', async () => {
    stubApi({
      'GET /api/auth/me': () => json(200, tech),
      'GET /api/auth/csrf': () => new Response(null, { status: 204 }),
      'POST /api/auth/logout': () => {
        throw new Error('network')
      },
    })
    const { wrapper, router } = await mountApp('/claims/new')
    await wrapper.get('.nav-signout').trigger('click')
    await flushPromises()
    expect(useAuthStore().user).toBeNull()
    expect(router.currentRoute.value.name).toBe('login')
  })
})

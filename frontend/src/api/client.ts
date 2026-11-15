import createClient, { type Middleware } from 'openapi-fetch'

import type { paths } from './generated/schema'

const NO_UNAUTHORIZED_HOOK = ['/api/auth/login', '/api/auth/me']

let onUnauthorized: () => void = () => {}

/** Registers the handler called when any request other than login/me returns 401. */
export function setUnauthorizedHandler(handler: () => void): void {
  onUnauthorized = handler
}

export function readCsrfToken(): string {
  const match = document.cookie.split('; ').find((c) => c.startsWith('csrftoken='))
  return match ? decodeURIComponent(match.slice('csrftoken='.length)) : ''
}

const middleware: Middleware = {
  onRequest({ request }) {
    if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method)) {
      request.headers.set('X-CSRFToken', readCsrfToken())
    }
    return request
  },
  onResponse({ request, response }) {
    if (response.status === 401) {
      const { pathname } = new URL(request.url)
      if (!NO_UNAUTHORIZED_HOOK.includes(pathname)) onUnauthorized()
    }
    return response
  },
}

// fetch is resolved per call so tests can stub globalThis.fetch.
export const client = createClient<paths>({
  baseUrl: window.location.origin,
  credentials: 'same-origin',
  fetch: (request) => globalThis.fetch(request),
})
client.use(middleware)

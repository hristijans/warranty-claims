import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { json, mountApp, stubApi, type Handler } from '@/test-utils'

const me = (role: string) => ({ 'GET /api/auth/me': () => json(200, { username: 'u', role }) })
const upload = (id: string, status: string, over: Record<string, unknown> = {}) => ({
  id,
  brand: { id: '1', name: 'Yuasa' },
  battery_types: [{ id: '1', name: 'N40' }, { id: '2', name: 'N50' }],
  file_name: 'policy.pdf',
  size: 1000,
  status,
  failure_reason: status === 'ingestion_failed' ? 'empty' : null,
  failure_message: status === 'ingestion_failed' ? 'No text found. Scanned PDFs are not supported.' : null,
  openable: status === 'ready_for_review',
  created_at: '2026-01-01T00:00:00Z',
  attempts: [],
  ...over,
})
const list = (...items: unknown[]) => () => json(200, { ok: true, result: items })

const mounted: VueWrapper[] = []
async function open(handlers: Record<string, Handler>, role = 'admin') {
  const calls = stubApi({ ...me(role), ...handlers })
  const m = await mountApp('/policies')
  mounted.push(m.wrapper as VueWrapper)
  return { ...m, calls }
}
const click = async (w: VueWrapper, text: string) => {
  const b = w.findAll('button').find((x) => x.text() === text)
  if (!b) throw new Error(`no button ${text}`)
  await b.trigger('click')
  await flushPromises()
}

beforeEach(() => {
  document.cookie = 'csrftoken=tok'
  // The upload screen (reached from here) mounts a PrimeVue Select, which needs matchMedia.
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }))
})
afterEach(() => {
  mounted.splice(0).forEach((w) => w.unmount())
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('PoliciesView', () => {
  it('shows the empty state with Upload policy', async () => {
    const { wrapper, router } = await open({ 'GET /api/policy-uploads': list() })
    expect(wrapper.get('.empty-title').text()).toBe('No policies uploaded.')
    await wrapper.get('.empty-state button').trigger('click')
    await vi.waitFor(() => expect(router.currentRoute.value.path).toBe('/policies/upload'))
  })

  it('lists status badges and the failure message with Upload the file again', async () => {
    const { wrapper } = await open({
      'GET /api/policy-uploads': list(
        upload('1', 'ingesting', { created_at: '2026-01-03T00:00:00Z' }),
        upload('2', 'ingestion_failed', { created_at: '2026-01-02T00:00:00Z' }),
        upload('3', 'ready_for_review'),
      ),
    })
    const badges = wrapper.findAll('.status-badge').map((b) => b.text())
    expect(badges).toEqual(['Ingesting', 'Ingestion failed', 'Ready for review'])
    expect(wrapper.get('[role=alert]').text()).toContain('No text found. Scanned PDFs are not supported.')
    expect(wrapper.findAll('button').filter((b) => b.text() === 'Upload the file again')).toHaveLength(1)
    expect(wrapper.text()).toContain('N40, N50')
  })

  it('shows an error banner with Retry when loading fails', async () => {
    let n = 0
    const { wrapper } = await open({
      'GET /api/policy-uploads': () =>
        n++ === 0
          ? json(503, { ok: false, error: { code: 'Transient', message: 'Down', details: null } })
          : json(200, { ok: true, result: [upload('1', 'ready_for_review')] }),
    })
    expect(wrapper.get('[role=alert]').text()).toContain('Down')
    await click(wrapper, 'Retry')
    expect(wrapper.findAll('.status-badge').map((b) => b.text())).toEqual(['Ready for review'])
  })

  it('polls while a row is ingesting and stops when none is', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
    let status = 'ingesting'
    const calls = stubApi({
      ...me('admin'),
      'GET /api/policy-uploads': () => json(200, { ok: true, result: [upload('1', status)] }),
    })
    const m = await mountApp('/policies')
    mounted.push(m.wrapper as VueWrapper)
    const listCalls = () => calls.filter((c) => c.url.endsWith('/api/policy-uploads')).length
    expect(listCalls()).toBe(1)
    status = 'ready_for_review'
    await vi.advanceTimersByTimeAsync(3100)
    expect(listCalls()).toBe(2)
    expect(m.wrapper.find('.status-badge').text()).toBe('Ready for review')
    await vi.advanceTimersByTimeAsync(10000)
    expect(listCalls()).toBe(2)
  })

  it('upload again: sends the file and swaps the row to Ingesting', async () => {
    // jsdom's FormData is not the fetch implementation's, so record what the client puts in it.
    const entries: [string, unknown][] = []
    vi.spyOn(FormData.prototype, 'set').mockImplementation((k, v) => void entries.push([k, v]))
    const { wrapper, calls } = await open({
      'GET /api/policy-uploads': list(upload('2', 'ingestion_failed')),
      'POST /api/policy-uploads/2/reupload': async () => {
        return json(200, { ok: true, result: upload('2', 'ingesting') })
      },
    })
    await click(wrapper, 'Upload the file again')
    const input = wrapper.get('input[type=file]')
    const file = new File(['%PDF-1.7 x'], 'again.pdf', { type: 'application/pdf' })
    Object.defineProperty(input.element, 'files', { value: [file], configurable: true })
    await input.trigger('change')
    await click(wrapper, 'Upload')
    const post = calls.find((c) => c.method === 'POST')!
    expect(post.headers.get('Idempotency-Key')).toBeTruthy()
    expect(post.headers.get('X-CSRFToken')).toBe('tok')
    expect(entries.map(([k]) => k)).toEqual(['file'])
    expect((entries[0]![1] as File).name).toBe('again.pdf')
    expect(wrapper.findAll('.status-badge').map((b) => b.text())).toEqual(['Ingesting'])
    expect(wrapper.find('section.reupload').exists()).toBe(false)
  })

  it('a technician is sent to Forbidden', async () => {
    const { router } = await open({}, 'technician')
    expect(router.currentRoute.value.name).toBe('forbidden')
  })

  it('stops polling when the view is unmounted', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
    const calls = stubApi({
      ...me('admin'),
      'GET /api/policy-uploads': () => json(200, { ok: true, result: [upload('1', 'ingesting')] }),
    })
    const m = await mountApp('/policies')
    const count = () => calls.filter((c) => c.url.endsWith('/api/policy-uploads')).length
    await vi.advanceTimersByTimeAsync(3100)
    expect(count()).toBe(2)
    m.wrapper.unmount()
    await vi.advanceTimersByTimeAsync(10000)
    expect(count()).toBe(2)
  })

  it('a failed poll keeps the list and shows no banner', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
    let n = 0
    stubApi({
      ...me('admin'),
      'GET /api/policy-uploads': () =>
        n++ === 0
          ? json(200, { ok: true, result: [upload('1', 'ingesting')] })
          : json(503, { ok: false, error: { code: 'Transient', message: 'Down', details: null } }),
    })
    const m = await mountApp('/policies')
    mounted.push(m.wrapper as VueWrapper)
    await vi.advanceTimersByTimeAsync(3100)
    expect(m.wrapper.findAll('.status-badge').map((b) => b.text())).toEqual(['Ingesting'])
    expect(m.wrapper.find('[role=alert]').exists()).toBe(false)
  })

  it('upload again names the brand, keeps the old key on Retry and can be cancelled', async () => {
    let n = 0
    const { wrapper, calls } = await open({
      'GET /api/policy-uploads': list(upload('2', 'ingestion_failed')),
      'POST /api/policy-uploads/2/reupload': () =>
        n++ === 0
          ? json(503, { ok: false, error: { code: 'Transient', message: 'Down', details: null } })
          : json(200, { ok: true, result: upload('2', 'ingesting') }),
    })
    await click(wrapper, 'Upload the file again')
    expect(wrapper.text()).toContain('Upload the file again for Yuasa. The failed file stays in the history.')
    const upload1 = wrapper.findAll('button').find((b) => b.text() === 'Upload')!
    expect(upload1.attributes('disabled')).toBeDefined()
    await click(wrapper, 'Cancel')
    expect(wrapper.find('section.reupload').exists()).toBe(false)
    await click(wrapper, 'Upload the file again')
    const input = wrapper.get('input[type=file]')
    const file = new File(['%PDF-1.7 x'], 'again.pdf', { type: 'application/pdf' })
    Object.defineProperty(input.element, 'files', { value: [file], configurable: true })
    await input.trigger('change')
    await click(wrapper, 'Upload')
    expect(wrapper.text()).toContain('Upload failed. Try again.')
    expect(wrapper.findAll('.status-badge').map((b) => b.text())).toEqual(['Ingestion failed'])
    await click(wrapper, 'Retry')
    const keys = calls.filter((c) => c.method === 'POST').map((c) => c.headers.get('Idempotency-Key'))
    expect(keys).toHaveLength(2)
    expect(keys[0]).toBe(keys[1])
    expect(wrapper.findAll('.status-badge').map((b) => b.text())).toEqual(['Ingesting'])
  })

  it('a stale list response does not undo a finished upload-again', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
    let releaseList!: () => void
    const gate = new Promise<void>((r) => (releaseList = r))
    let n = 0
    stubApi({
      ...me('admin'),
      'GET /api/policy-uploads': async () => {
        if (n++ === 0) return json(200, { ok: true, result: [upload('2', 'ingestion_failed'), upload('9', 'ingesting')] })
        await gate
        return json(200, { ok: true, result: [upload('2', 'ingestion_failed'), upload('9', 'ingesting')] })
      },
      'POST /api/policy-uploads/2/reupload': () => json(200, { ok: true, result: upload('2', 'ingesting') }),
    })
    const m = await mountApp('/policies')
    mounted.push(m.wrapper as VueWrapper)
    await vi.advanceTimersByTimeAsync(3100) // a poll starts and waits on the gate
    await click(m.wrapper as VueWrapper, 'Upload the file again')
    const input = m.wrapper.get('input[type=file]')
    Object.defineProperty(input.element, 'files', { value: [new File(['%PDF-1.7 x'], 'a.pdf', { type: 'application/pdf' })], configurable: true })
    await input.trigger('change')
    await click(m.wrapper as VueWrapper, 'Upload')
    releaseList()
    await flushPromises()
    expect(m.wrapper.findAll('.status-badge').map((b) => b.text())).toEqual(['Ingesting', 'Ingesting'])
  })

  it('shows the Upload policy header button on a populated list', async () => {
    const { wrapper, router } = await open({ 'GET /api/policy-uploads': list(upload('1', 'ready_for_review')) })
    await click(wrapper, 'Upload policy')
    await vi.waitFor(() => expect(router.currentRoute.value.path).toBe('/policies/upload'))
  })

  it('the upload form is admin only', async () => {
    stubApi(me('technician'))
    const m = await mountApp('/policies/upload')
    mounted.push(m.wrapper as VueWrapper)
    expect(m.router.currentRoute.value.name).toBe('forbidden')
  })

  it('shows In review for a saved draft and opens it like a Ready for review row', async () => {
    const { wrapper, router } = await open({
      'GET /api/policy-uploads': list(
        upload('1', 'ready_for_review', { version_status: 'draft' }),
        upload('2', 'ready_for_review', { version_status: 'in_review' }),
      ),
    })
    expect(wrapper.findAll('tbody .status-badge').map((b) => b.text()).sort()).toEqual(['In review', 'Ready for review'])
    await wrapper.findAll('tbody tr').find((r) => r.text().includes('In review'))!.trigger('click')
    await vi.waitFor(() => expect(router.currentRoute.value.path).toBe('/policies/2'))
  })

  it('labels approved and archived versions and opens each in the read-only view', async () => {
    const { wrapper, router } = await open({
      'GET /api/policy-uploads': list(
        upload('1', 'ready_for_review', { version_status: 'approved' }),
        upload('2', 'ready_for_review', { version_status: 'archived' }),
      ),
      'GET /api/policy-uploads/1/version-view': () => json(500, { ok: false, error: { code: 'Transient', message: 'x', details: null } }),
    })
    expect(wrapper.findAll('tbody .status-badge').map((b) => b.text()).sort()).toEqual(['Active', 'Archived'])
    await wrapper.findAll('tbody tr')[0]!.trigger('click')
    await vi.waitFor(() => expect(router.currentRoute.value.path).toMatch(/^\/policies\/[12]\/view$/))
  })

  it('opens a ready row and ignores ingesting and failed rows', async () => {
    const { wrapper, router } = await open({
      'GET /api/policy-uploads': list(upload('1', 'ingesting'), upload('2', 'ingestion_failed'), upload('3', 'ready_for_review')),
    })
    for (const status of ['Ingesting', 'Ingestion failed']) {
      const row = wrapper.findAll('tbody tr').find((r) => r.text().includes(status))!
      await row.trigger('click')
      await flushPromises()
      expect(router.currentRoute.value.path).toBe('/policies')
    }
    await wrapper.findAll('tbody tr').find((r) => r.text().includes('Ready for review'))!.trigger('click')
    await vi.waitFor(() => expect(router.currentRoute.value.path).toBe('/policies/3'))
  })
})

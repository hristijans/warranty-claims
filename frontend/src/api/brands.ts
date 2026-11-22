import type { components } from './generated/catalog'
import { catalogClient } from './client'

export type Brand = components['schemas']['BrandListItem']
export type ErrorBody = components['schemas']['ErrorBody']
export type Envelope<T> = { ok: true; result: T } | { ok: false; error: ErrorBody }

const TRANSIENT: Envelope<never> = {
  ok: false,
  error: { code: 'Transient', message: 'Could not reach the server. Try again.', details: null },
}

/** Normalizes any response (success, error envelope, network failure) into the envelope. */
export async function settle<T>(call: Promise<{ data?: unknown; error?: unknown; response: Response }>): Promise<Envelope<T>> {
  try {
    const { data, error, response } = await call
    const body = (data ?? error) as { ok?: boolean } | undefined
    if (body && typeof body.ok === 'boolean') return body as Envelope<T>
    return {
      ok: false,
      error: {
        code: 'Transient',
        message: `Unexpected response from the server (HTTP ${response.status}). Try again.`,
        details: null,
      },
    }
  } catch {
    return TRANSIENT
  }
}

/** A fresh key per command attempt; callers reuse it when retrying the same attempt. */
export function newIdempotencyKey(): string {
  return crypto.randomUUID()
}

export const listBrands = () => settle<Brand[]>(catalogClient.GET('/api/brands'))

export const createBrand = (name: string, key: string) =>
  settle<components['schemas']['BrandOut']>(
    catalogClient.POST('/api/brands', { body: { name }, params: { header: { 'Idempotency-Key': key } } }),
  )

export const updateBrand = (id: string, name: string, key: string) =>
  settle<components['schemas']['BrandOut']>(
    catalogClient.PATCH('/api/brands/{brand_id}', {
      body: { name },
      params: { path: { brand_id: id }, header: { 'Idempotency-Key': key } },
    }),
  )

export const deleteBrand = (id: string, key: string) =>
  settle<components['schemas']['BrandOut']>(
    catalogClient.DELETE('/api/brands/{brand_id}', {
      params: { path: { brand_id: id }, header: { 'Idempotency-Key': key } },
    }),
  )

/** Field message for `name`, or the whole-command message when none is field-scoped. */
export function fieldMessage(error: ErrorBody, field: string): string | undefined {
  const d = error.details
  if (!Array.isArray(d)) return undefined
  return d.find((f) => f.field === field)?.message
}

export function inUse(error: ErrorBody): { count: number; things: string } | undefined {
  const d = error.details
  if (error.code === 'InUse' && d && !Array.isArray(d)) return d
  return undefined
}

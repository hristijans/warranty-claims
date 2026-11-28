import { newIdempotencyKey, type ErrorBody } from '@/api/brands'

/** One Idempotency-Key per distinct save: a retry of the same request replays, an edited one does not. */
export function useAttempt() {
  let current: { sig: string; key: string } | null = null
  return {
    keyFor(signature: string): string {
      if (!current || current.sig !== signature) current = { sig: signature, key: newIdempotencyKey() }
      return current.key
    },
    clear() {
      current = null
    },
  }
}

/** Inline form messages keyed by input name; nested errors ("valid_range.lower") show under the whole field. */
export function fieldErrors(error: ErrorBody, fields: string[]): Record<string, string> {
  const details = error.details
  const out: Record<string, string> = {}
  if (!Array.isArray(details)) return out
  for (const field of fields) {
    const hit = details.find((e) => e.field === field || e.field?.startsWith(`${field}.`))
    if (hit) out[field] = hit.message
  }
  return out
}

/** The item changed since this screen read it (another tab or admin saved first). */
export const isStale = (error: ErrorBody) => error.code === 'StaleBase'

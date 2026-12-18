import type { components } from './generated/chat'

export type ChatEvent = components['schemas']['ChatEvent']
export type ChatErrorEvent = components['schemas']['ErrorEvent']

/** The AI service is reached on the same origin under /chat (dev proxy or reverse proxy). */
const base = (inspectionId: string) => `${window.location.origin}/chat/${inspectionId}`

const bearer = (token: string): Record<string, string> => ({ Authorization: `Bearer ${token}` })

/** How a stream ended: the server closed it, the token expired, or it was refused. */
export type StreamEnd =
  | { kind: 'closed' }
  | { kind: 'auth_expired' }
  | { kind: 'refused'; event: ChatErrorEvent | null; status: number }

/** Lets the owner stop a stream (the signal option is not used: it keeps the call simple to stub). */
export interface StreamHandle {
  stopped: boolean
  cancel?: () => void
}

export type StreamFrame = { id: number | null; event: ChatEvent }

/** Splits an SSE text buffer into complete frames and the unfinished rest. */
export function parseFrames(buffer: string): { frames: StreamFrame[]; rest: string } {
  const parts = buffer.split('\n\n')
  const rest = parts.pop() ?? ''
  const frames: StreamFrame[] = []
  for (const part of parts) {
    let id: number | null = null
    let data = ''
    for (const line of part.split('\n')) {
      if (line.startsWith('id:')) id = Number(line.slice(3).trim())
      else if (line.startsWith('data:')) data += line.slice(5).trim()
    }
    if (!data) continue
    try {
      frames.push({ id, event: JSON.parse(data) as ChatEvent })
    } catch {
      // A malformed frame is skipped; the next one carries on.
    }
  }
  return { frames, rest }
}

/**
 * Reads the chat stream with the Bearer token (EventSource cannot set headers).
 * Calls `onFrame` for each event and resolves when the stream ends.
 */
export async function readStream(
  inspectionId: string,
  token: string,
  lastEventId: number,
  onFrame: (frame: StreamFrame) => void,
  handle: StreamHandle,
): Promise<StreamEnd> {
  const headers = { ...bearer(token), Accept: 'text/event-stream', ...(lastEventId ? { 'Last-Event-ID': String(lastEventId) } : {}) }
  const response = await globalThis.fetch(new Request(`${base(inspectionId)}/stream`, { headers }))
  if (response.status === 401) {
    const body = (await response.json().catch(() => null)) as { type?: string } | null
    return body?.type === 'auth_expired' ? { kind: 'auth_expired' } : { kind: 'refused', event: body as ChatErrorEvent, status: 401 }
  }
  if (!response.ok || !response.body) {
    const event = (await response.json().catch(() => null)) as ChatErrorEvent | null
    return { kind: 'refused', event, status: response.status }
  }
  const reader = response.body.getReader()
  handle.cancel = () => void reader.cancel().catch(() => {})
  if (handle.stopped) handle.cancel()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) return { kind: 'closed' }
    buffer += decoder.decode(value, { stream: true })
    const { frames, rest } = parseFrames(buffer)
    buffer = rest
    for (const frame of frames) onFrame(frame)
  }
}

export type PostResult = { ok: true } | { ok: false; status: number; event: ChatErrorEvent | null }

async function post(inspectionId: string, token: string, path: string, body?: unknown): Promise<PostResult> {
  try {
    const response = await globalThis.fetch(
      new Request(`${base(inspectionId)}${path}`, {
        method: 'POST',
        headers: { ...bearer(token), ...(body ? { 'Content-Type': 'application/json' } : {}) },
        body: body ? JSON.stringify(body) : undefined,
      }),
    )
    if (response.ok) return { ok: true }
    return { ok: false, status: response.status, event: (await response.json().catch(() => null)) as ChatErrorEvent | null }
  } catch {
    return { ok: false, status: 0, event: null }
  }
}

export const sendMessage = (inspectionId: string, token: string, messageId: string, text: string) =>
  post(inspectionId, token, '/messages', { message_id: messageId, text })

/** A confirmation committed in Django: ids only, the graph re-reads state. */
export const resumeChat = (inspectionId: string, token: string) => post(inspectionId, token, '/resume')

/** The pending value was discarded in Django: the assistant asks the same Question again. */
export const rejectChat = (inspectionId: string, token: string) => post(inspectionId, token, '/reject')

/** How long the chooser waits for the status before treating chat as unavailable. */
export const STATUS_TIMEOUT_MS = 2000

/** Is chat worth offering? Any error or a slow answer counts as no. Never throws. */
export async function chatStatus(): Promise<boolean> {
  const timeout = new Promise<false>((resolve) => setTimeout(() => resolve(false), STATUS_TIMEOUT_MS))
  const ask = (async () => {
    try {
      const response = await globalThis.fetch(new Request(`${window.location.origin}/chat/status`))
      if (!response.ok) return false
      return ((await response.json()) as { available?: boolean }).available === true
    } catch {
      return false
    }
  })()
  return Promise.race([ask, timeout])
}

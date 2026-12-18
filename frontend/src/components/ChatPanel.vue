<script setup lang="ts">
import Button from 'primevue/button'
import InputText from 'primevue/inputtext'
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'

import {
  chatToken,
  confirmProposal,
  getProposal,
  inspectionState,
  newIdempotencyKey,
  rejectProposal,
  type InspectionState,
  type Proposal,
} from '@/api/claims'
import { readStream, rejectChat, resumeChat, sendMessage, type ChatEvent, type PostResult, type StreamHandle } from '@/api/chat'

import Banner from './Banner.vue'
import SubmitInspection from './SubmitInspection.vue'

const props = defineProps<{ inspectionId: string; otherAttempts?: number }>()
const emit = defineEmits<{ answered: [count: number]; submitted: [] }>()

type Line = { id: string; kind: 'agent' | 'technician' | 'note'; text: string }

const lines = ref<Line[]>([])
const state = ref<InspectionState>()
const forbidden = ref(false)
const problem = ref<string>()
const typing = ref(false)
const draft = ref('')
const failedSend = ref<{ id: string; text: string }>()
const degraded = ref(false)
const DEGRADED = 'Chat is unavailable. Use the Questions tab.'
const pending = ref<Proposal>()
const proposalFailure = ref<string>()
const acting = ref(false)
const scroller = ref<HTMLElement>()

let token = ''
let lastSent: { id: string; text: string } | undefined
let lastEventId = 0
let stopped = false
let streamHandle: StreamHandle = { stopped: false }
let retryTimer: ReturnType<typeof setTimeout> | undefined
let confirmKey = newIdempotencyKey()
let rejectKey = newIdempotencyKey()
const seenProposals = new Set<string>()

const display = (p: Proposal) =>
  typeof p.value === 'boolean' ? (p.value ? 'Yes' : 'No') : Array.isArray(p.value) ? p.value.join(', ') : p.unit ? `${p.value} ${p.unit}` : String(p.value)

async function loadState() {
  const res = await inspectionState(props.inspectionId)
  if (!res.ok) return
  state.value = res.result
  emit('answered', res.result.answered.length)
}

function scrollDown() {
  void nextTick(() => {
    if (scroller.value) scroller.value.scrollTop = scroller.value.scrollHeight
  })
}

function put(line: Line) {
  const at = lines.value.findIndex((l) => l.id === line.id)
  if (at >= 0) lines.value[at] = line
  else lines.value.push(line)
  scrollDown()
}

/** Reads the stored Proposal from Django; only a still-pending newest one gets buttons. */
async function track(proposalId: string) {
  if (seenProposals.has(proposalId)) return
  seenProposals.add(proposalId)
  const res = await getProposal(proposalId)
  if (!res.ok) {
    proposalFailure.value = res.error.message
    seenProposals.delete(proposalId)
    return
  }
  proposalFailure.value = undefined
  pending.value = res.result.status === 'pending' ? res.result : pending.value?.id === res.result.id ? undefined : pending.value
  confirmKey = newIdempotencyKey()
  rejectKey = newIdempotencyKey()
}

function handle(event: ChatEvent) {
  switch (event.type) {
    case 'agent_message': {
      const own = event.role === 'technician'
      put({ id: event.message_id, kind: own ? 'technician' : 'agent', text: event.text })
      if (!own) typing.value = false
      // The stored message id carries the Proposal id, so a reload finds a pending one too.
      if (!own && event.message_id.startsWith('prop-')) void track(event.message_id.slice(event.message_id.lastIndexOf('-') + 1))
      break
    }
    case 'proposal_created':
      void track(event.proposal_id)
      break
    case 'typing':
      typing.value = true
      break
    case 'recommendation_ready':
      typing.value = false
      void loadState()
      break
    case 'error':
      typing.value = false
      problem.value = event.message
      // A failed reply keeps the typed text and offers Retry with the same message id.
      if (event.code === 'failed') failedSend.value = lastSent
      else if (event.code === 'degraded') degrade()
      break
    case 'degraded':
      degrade()
      break
    case 'auth_expired':
      break
  }
}

function degrade() {
  degraded.value = true
  typing.value = false
  problem.value = undefined
  failedSend.value = undefined
}

async function freshToken(): Promise<boolean> {
  const res = await chatToken(props.inspectionId)
  if (!res.ok) {
    if (res.error.code === 'ForbiddenPrincipal') forbidden.value = true
    else problem.value = res.error.message
    return false
  }
  token = res.result.token
  return true
}

async function connect() {
  if (!(await freshToken())) return
  while (!stopped) {
    streamHandle = { stopped: false }
    try {
      const end = await readStream(
        props.inspectionId,
        token,
        lastEventId,
        ({ id, event }) => {
          if (id) lastEventId = id
          handle(event)
        },
        streamHandle,
      )
      if (end.kind === 'refused') {
        problem.value = end.event?.message ?? 'Chat is not available right now.'
        return
      }
      if (end.kind === 'auth_expired' && !(await freshToken())) return
    } catch {
      if (stopped) return
    }
    if (stopped) return
    await new Promise<void>((resolve) => (retryTimer = setTimeout(resolve, 1500)))
  }
}

onMounted(() => {
  void loadState()
  void connect()
})
onBeforeUnmount(() => {
  stopped = true
  streamHandle.stopped = true
  streamHandle.cancel?.()
  clearTimeout(retryTimer)
})

/** A POST with the current token; one fresh token on 401. */
async function authed(call: (t: string) => Promise<PostResult>): Promise<PostResult> {
  let result = await call(token)
  if (!result.ok && result.status === 401 && (await freshToken())) result = await call(token)
  return result
}

async function send(id: string, text: string) {
  problem.value = undefined
  failedSend.value = undefined
  typing.value = true
  lastSent = { id, text }
  put({ id, kind: 'technician', text })
  const result = await authed((t) => sendMessage(props.inspectionId, t, id, text))
  if (result.ok) {
    failedSend.value = undefined
    return
  }
  typing.value = false
  if (result.event?.code === 'degraded') {
    degrade()
    return
  }
  failedSend.value = { id, text }
  problem.value = result.event?.message ?? 'Could not send your message.'
}

function submitDraft() {
  const text = draft.value.trim()
  if (!text || typing.value || forbidden.value || degraded.value) return
  draft.value = ''
  void send(crypto.randomUUID(), text)
}

function retry() {
  if (failedSend.value) void send(failedSend.value.id, failedSend.value.text)
}

async function confirm() {
  const p = pending.value
  if (!p || acting.value) return
  acting.value = true
  proposalFailure.value = undefined
  const res = await confirmProposal(p.id, p.normalized_value_hash, confirmKey)
  if (res.ok) {
    pending.value = undefined
    put({ id: `done-${p.id}`, kind: 'note', text: `Extracted: ${display(p)} confirmed by the technician` })
    await loadState()
    typing.value = true
    const resumed = await authed((t) => resumeChat(props.inspectionId, t))
    if (!resumed.ok) {
      typing.value = false
      problem.value = 'Your answer is saved. Reload to continue the conversation.'
    }
    acting.value = false
    return
  }
  acting.value = false
  const code = res.error.code as string
  if (['StaleClaimState', 'NotAskable', 'Duplicate', 'InspectionClosed'].includes(code)) {
    pending.value = undefined
    proposalFailure.value = 'That answer is out of date.'
    await loadState()
    return
  }
  proposalFailure.value = res.error.message
  if (res.error.code !== 'Transient') confirmKey = newIdempotencyKey()
}

async function reject() {
  const p = pending.value
  if (!p || acting.value) return
  acting.value = true
  proposalFailure.value = undefined
  const res = await rejectProposal(p.id, rejectKey)
  if (!res.ok && !['StaleClaimState', 'Duplicate'].includes(res.error.code as string)) {
    acting.value = false
    proposalFailure.value = res.error.message
    if (res.error.code !== 'Transient') rejectKey = newIdempotencyKey()
    return
  }
  pending.value = undefined
  await authed((t) => rejectChat(props.inspectionId, t))
  acting.value = false
}

const current = computed(() => state.value?.current ?? null)
</script>

<template>
  <p v-if="forbidden" role="alert">You do not have access.</p>
  <div v-else class="chat">
    <aside class="progress-sidebar" aria-label="Progress">
      <p class="count"><strong>{{ state?.answered.length ?? 0 }} answered</strong></p>
      <ul v-if="state" class="topics">
        <li v-for="a in state.answered" :key="a.answer_id" class="topic done-topic"><span aria-hidden="true">✓</span> {{ a.text }}</li>
        <li v-if="current" class="topic current-topic" aria-current="step"><span class="dot" aria-hidden="true" /> {{ current.text }}</li>
      </ul>
    </aside>
    <section class="chat-panel" aria-label="Chat">
      <div ref="scroller" class="log" role="log" aria-live="polite">
        <p v-if="!lines.length && !problem" class="muted" aria-busy="true">Loading...</p>
        <template v-for="line in lines" :key="line.id">
          <p v-if="line.kind === 'note'" class="note">{{ line.text }}</p>
          <div v-else :class="['bubble', line.kind]">{{ line.text }}</div>
        </template>
        <div v-if="pending" class="proposal" role="group" aria-label="Proposed answer">
          <span class="proposed">{{ pending.question_text }}</span>
          <strong class="value">{{ display(pending) }}</strong>
          <div class="buttons">
            <Button label="Reject" severity="secondary" type="button" :disabled="acting" @click="reject" />
            <Button label="Confirm" type="button" :disabled="acting" @click="confirm" />
          </div>
        </div>
        <Banner v-if="proposalFailure" variant="warning" :message="proposalFailure" />
        <p v-if="typing" class="typing" aria-label="The assistant is typing">...</p>
        <Banner v-if="problem" variant="danger" :message="problem" :action="failedSend ? { label: 'Retry' } : undefined" @action="retry" />
      </div>
      <Banner v-if="degraded" variant="info" :message="DEGRADED" />
      <SubmitInspection
        v-if="state?.done && state.editable"
        :inspection-id="inspectionId"
        :answer-seq="state.answer_seq"
        :other-attempts="otherAttempts"
        @submitted="emit('submitted')"
        @stale="loadState"
      />
      <form class="composer" @submit.prevent="submitDraft">
        <InputText v-model="draft" type="text" placeholder="Type an answer..." aria-label="Type an answer" :disabled="typing || degraded" maxlength="1000" />
        <Button label="Send" type="submit" :disabled="typing || degraded || !draft.trim()" />
      </form>
    </section>
  </div>
</template>

<style scoped>
.chat {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 3fr);
  gap: var(--p-graphite-spacing-5);
}
.topics {
  list-style: none;
  margin: var(--p-graphite-spacing-3) 0 0;
  padding: 0;
}
.topic {
  display: flex;
  align-items: center;
  gap: var(--p-graphite-spacing-2);
  padding: var(--p-graphite-spacing-1) 0;
  color: var(--p-graphite-muted);
}
.current-topic {
  color: inherit;
}
.dot {
  width: var(--p-graphite-spacing-2);
  aspect-ratio: 1;
  border-radius: var(--p-graphite-radii-md);
  background: var(--p-graphite-accent);
}
.log {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-2);
  min-height: 12rem;
  max-height: 28rem;
  overflow-y: auto;
  padding: var(--p-graphite-spacing-3) 0;
}
.bubble {
  max-width: 80%;
  padding: var(--p-graphite-spacing-2) var(--p-graphite-spacing-3);
  border-radius: var(--p-graphite-radii-md);
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}
.bubble.agent {
  align-self: flex-start;
  background: var(--p-graphite-bg);
}
.bubble.technician {
  align-self: flex-end;
  background: var(--p-graphite-accent-tint);
}
.note {
  margin: 0;
  color: var(--p-graphite-success);
}
.proposal {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-2);
  padding: var(--p-graphite-spacing-3);
  border: 1px solid var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-md);
}
.buttons {
  display: flex;
  justify-content: flex-end;
  gap: var(--p-graphite-spacing-2);
}
.composer {
  display: flex;
  gap: var(--p-graphite-spacing-2);
  margin-top: var(--p-graphite-spacing-3);
}
.composer :deep(input) {
  flex: 1;
}
.typing,
.muted {
  margin: 0;
  color: var(--p-graphite-muted);
}
</style>

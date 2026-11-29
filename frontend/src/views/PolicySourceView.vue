<script setup lang="ts">
import Button from 'primevue/button'
import { computed, nextTick, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { getSource, inUse, keepGuidance, saveDraft, mergeWithNext, newIdempotencyKey, splitClause, type PolicySource } from '@/api/policies'
import Banner from '@/components/Banner.vue'
import EmptyState from '@/components/EmptyState.vue'
import StatusBadge from '@/components/StatusBadge.vue'

import { isStale } from './editorSave'
import RuleSetEditor from './RuleSetEditor.vue'

const route = useRoute()
const router = useRouter()
const uploadId = String(route.params.id)

const source = ref<PolicySource>()
const loading = ref(true)
const loadError = ref<string>()
const unavailable = ref(false)

async function load() {
  loading.value = true
  loadError.value = undefined
  unavailable.value = false
  const res = await getSource(uploadId)
  if (res.ok) {
    source.value = res.result
    const status = res.result.upload.version_status
    if ((status === 'approved' || status === 'archived') && typeof route.query.clause !== 'string') {
      void router.replace(`/policies/${uploadId}/view`)
      return
    }
    const wanted = typeof route.query.clause === 'string' ? route.query.clause : undefined
    if (wanted) await select(wanted)
  } else if (res.error.message.includes('HTTP 404')) {
    // The server answers 404 without an envelope when the policy is not ready: no clause view.
    unavailable.value = true
  } else loadError.value = res.error.message
  loading.value = false
}
onMounted(load)

// Save draft only moves the status (review work is saved row by row), then leaves for the list.
const saving = ref(false)
const saveError = ref<string>()
const saveStale = ref(false)
let saveKey = ''
let saveKeyFor = ''
const VERSION_LABEL = { in_review: 'In review', approved: 'Active', archived: 'Archived' } as const
const badge = computed(() => VERSION_LABEL[source.value?.upload.version_status as keyof typeof VERSION_LABEL] ?? 'Ready for review')
async function save() {
  if (saving.value || !source.value) return
  const expected = source.value.upload.version_status ?? 'draft'
  if (!saveKey || saveKeyFor !== expected) {
    saveKey = newIdempotencyKey()
    saveKeyFor = expected
  }
  saving.value = true
  saveError.value = undefined
  saveStale.value = false
  const res = await saveDraft(uploadId, expected, saveKey)
  saving.value = false
  if (res.ok) {
    saveKey = ''
    // The user may have moved on while the call was running: only leave if still on this policy.
    if (router.currentRoute.value.path === `/policies/${uploadId}`) void router.push('/policies')
    return
  }
  // A refused status (changed or no longer editable elsewhere) is fixed by reading it again.
  if (isStale(res.error) || res.error.code === 'Validation') {
    saveKey = ''
    saveStale.value = true
  }
  saveError.value = res.error.message
}
async function refreshAll() {
  saveError.value = undefined
  saveStale.value = false
  saveKey = ''
  await refreshSource()
}

// Rules add and remove links, so the clause list is read again without a loading state.
async function refreshSource() {
  const res = await getSource(uploadId)
  if (res.ok) {
    source.value = res.result
    attempt = null // an earlier key must not replay a stale answer for the new state
    caret.value = null
  }
}

const selectedId = ref<string>()
const caret = ref<number | null>(null)
const notice = ref<string>()
const busy = ref(false)
const failure = ref<string>()
const textEls = new Map<string, HTMLElement>()
const rowEls = new Map<string, HTMLElement>()

const clauses = computed(() => source.value?.clauses ?? [])
const selected = computed(() => clauses.value.find((c) => c.id === selectedId.value))
const selectedIndex = computed(() => clauses.value.findIndex((c) => c.id === selectedId.value))
const hasNext = computed(() => selectedIndex.value >= 0 && selectedIndex.value < clauses.value.length - 1)

async function select(id: string) {
  if (selectedId.value !== id) caret.value = null
  selectedId.value = id
  notice.value = undefined
  failure.value = undefined
  await nextTick()
  rowEls.get(id)?.scrollIntoView?.({ block: 'nearest' })
}

// The caret is the character offset inside the stored text, read from the user's selection.
function recordCaret(clauseId: string) {
  const el = textEls.get(clauseId)
  const sel = window.getSelection()
  const clause = clauses.value.find((c) => c.id === clauseId)
  const node = sel?.anchorNode
  // Only a caret inside the text node counts; the server counts code points, JS strings count UTF-16 units.
  if (!el || !clause || !sel || !node || !sel.isCollapsed || node.nodeType !== Node.TEXT_NODE || !el.contains(node)) return
  const range = document.createRange()
  range.setStart(el, 0)
  range.setEnd(node, sel.anchorOffset)
  caret.value = clause.char_start + Array.from(range.toString()).length
}

const KIND_PLURAL = { rule: 'rules', question: 'questions', guidance: 'guidance' } as const
// Names what is linked, in the same words the server uses.
function thingsOf(...clauses: { linked: { kind: keyof typeof KIND_PLURAL }[] }[]) {
  const kinds = (['rule', 'question', 'guidance'] as const).filter((k) => clauses.some((c) => c.linked.some((l) => l.kind === k)))
  const names = kinds.map((k) => KIND_PLURAL[k])
  return names.length > 2 ? `${names.slice(0, -1).join(', ')} and ${names.at(-1)}` : names.join(' and ')
}
const inUseMessage = (count: number, things = 'rules and questions') =>
  `In use by ${count} ${things || 'rules and questions'}. ${things === 'guidance' ? 'Remove the guidance on the Review tab first.' : 'Unlink them first.'}`
let attempt: { sig: string; key: string } | null = null

async function run(sig: string, call: (key: string) => ReturnType<typeof mergeWithNext>) {
  if (busy.value) return
  if (!attempt || attempt.sig !== sig) attempt = { sig, key: newIdempotencyKey() }
  busy.value = true
  notice.value = failure.value = undefined
  const res = await call(attempt.key)
  busy.value = false
  if (res.ok) {
    attempt = null
    source.value = res.result
    caret.value = null
    if (!clauses.value.some((c) => c.id === selectedId.value)) selectedId.value = undefined
    return
  }
  const used = inUse(res.error)
  if (used) {
    attempt = null
    notice.value = inUseMessage(used.count, used.things)
  } else {
    if (res.error.code !== 'Transient') attempt = null
    failure.value = res.error.message
    // A rejected id or offset means this list is stale: show the current clauses again.
    if (res.error.code === 'Validation') {
      const fresh = await getSource(uploadId)
      if (fresh.ok) {
        source.value = fresh.result
        selectedId.value = undefined
        caret.value = null
      }
    }
  }
}

function keep() {
  const clause = selected.value
  if (!clause || clause.guidance) return
  void run(`keep|${clause.id}`, (key) => keepGuidance(uploadId, clause.id, key))
}
function split() {
  const clause = selected.value
  const at = caret.value
  if (!clause || at === null) return
  // The count is known before the call, so a linked clause is refused without asking the server.
  if (clause.link_count > 0) return void (notice.value = inUseMessage(clause.link_count, thingsOf(clause)))
  void run(`split|${clause.id}|${at}`, (key) => splitClause(uploadId, clause.id, at, key))
}
function merge() {
  const clause = selected.value
  if (!clause || !hasNext.value) return
  const next = clauses.value[selectedIndex.value + 1]!
  const count = clause.link_count + next.link_count
  if (count > 0) return void (notice.value = inUseMessage(count, thingsOf(clause, next)))
  void run(`merge|${clause.id}`, (key) => mergeWithNext(uploadId, clause.id, key))
}
</script>

<template>
  <main class="screen">
    <p v-if="loading" class="muted" role="status">Loading...</p>
    <Banner v-else-if="loadError" variant="danger" :message="loadError" :action="{ label: 'Retry' }" @action="load" />
    <EmptyState v-else-if="unavailable || !source" title="This policy has no source text yet." :action="{ label: 'Back to policies' }" @action="router.push('/policies')" />
    <template v-else>
      <header class="head">
        <h1>{{ source.upload.brand.name }}</h1>
        <span class="types">{{ source.upload.battery_types.map((t) => t.name).join(', ') }}</span>
        <StatusBadge :status="badge" />
        <Button v-if="source.editable" class="save-draft" :label="saving ? 'Saving...' : 'Save draft'" severity="secondary" size="small" :disabled="saving" :aria-busy="saving" @click="save" />
      </header>

      <Banner v-if="saveError && saveStale" variant="warning" :message="saveError" :action="{ label: 'Refresh' }" @action="refreshAll" />
      <Banner v-else-if="saveError" variant="danger" :message="saveError" :action="{ label: 'Retry' }" @action="save" />

      <div class="split">
        <section class="panel" aria-label="Policy source">
          <Banner v-if="notice" variant="warning" :message="notice" />
          <Banner v-if="failure" variant="danger" :message="failure" />
          <EmptyState v-if="!clauses.length" title="No text found." />
          <ol class="clauses">
            <li
              v-for="c in clauses"
              :key="c.id"
              :ref="(el) => el && rowEls.set(c.id, el as HTMLElement)"
              :class="['clause', { 'clause-selected': c.id === selectedId }]"
              :aria-current="c.id === selectedId ? 'true' : undefined"
            >
              <button type="button" class="clause-head" @click="select(c.id)">
                <span class="mono">{{ c.label }}</span>
                <span class="mono">p. {{ c.page }}</span>
                <span v-if="c.guidance" class="tag">Guidance</span>
                <span v-if="c.link_count" class="links">{{ c.link_count }} linked</span>
              </button>
              <p
                :ref="(el) => el && textEls.set(c.id, el as HTMLElement)"
                class="clause-text"
                @mouseup="recordCaret(c.id)"
                @keyup="recordCaret(c.id)"
                @click="select(c.id)"
              >{{ c.text }}</p>
              <div v-if="c.id === selectedId" class="tools">
                <Button
                  v-if="source?.editable"
                  label="Split here"
                  severity="secondary"
                  size="small"
                  :disabled="busy || caret === null"
                  @mousedown.prevent
                  @click="split"
                />
                <Button v-if="source?.editable" label="Merge with next" severity="secondary" size="small" :disabled="busy || !hasNext" @click="merge" />
                <Button v-if="!c.guidance && source?.editable" label="Keep as guidance" severity="secondary" size="small" :disabled="busy" @click="keep" />
                <ul v-if="c.linked.length" class="linked" aria-label="Linked rules, questions and guidance">
                  <li v-for="l in c.linked" :key="`${l.kind}-${l.id}`">{{ l.kind === 'guidance' ? 'Guidance' : `${l.kind === 'rule' ? 'Rule' : 'Question'} ${l.id}` }}</li>
                </ul>
              </div>
            </li>
          </ol>
        </section>
        <section class="editor" aria-label="Editor">
          <RuleSetEditor :upload-id="uploadId" :clauses="clauses" @changed="refreshSource" @open-clause="select" @approved="router.push('/policies')" />
        </section>
      </div>
    </template>
  </main>
</template>

<style scoped>
.screen {
  padding: var(--p-graphite-spacing-6);
}
.head {
  display: flex;
  align-items: baseline;
  gap: var(--p-graphite-spacing-3);
}
.save-draft {
  margin-left: auto;
}
.types,
.muted {
  color: var(--p-graphite-muted);
}
.split {
  display: grid;
  grid-template-columns: minmax(0, 2fr) minmax(0, 3fr);
  gap: var(--p-graphite-spacing-4);
}
.panel {
  max-height: 70vh;
  overflow-y: auto;
  border: 1px solid var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-md);
}
.clauses {
  list-style: none;
  margin: 0;
  padding: 0;
}
.clause {
  padding: var(--p-graphite-spacing-2) var(--p-graphite-spacing-3);
  border-bottom: 1px solid var(--p-graphite-border);
}
.clause-selected {
  background: var(--p-graphite-info-tint);
}
.clause-head {
  display: flex;
  gap: var(--p-graphite-spacing-3);
  border: 0;
  background: none;
  padding: 0;
  color: inherit;
  cursor: pointer;
}
.mono {
  font-family: var(--p-graphite-typography-mono-font-family, ui-monospace, monospace);
}
.links {
  color: var(--p-graphite-info);
}
.clause-text {
  margin: var(--p-graphite-spacing-1) 0 0;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.tools {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--p-graphite-spacing-2);
  margin-top: var(--p-graphite-spacing-2);
}
.tag {
  padding: 0 var(--p-graphite-spacing-2);
  border: 1px solid var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-sm);
  color: var(--p-graphite-muted);
}
.linked {
  margin: 0;
  padding-left: var(--p-graphite-spacing-4);
}
.editor {
  border: 1px solid var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-md);
}
</style>

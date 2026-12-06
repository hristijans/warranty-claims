<script setup lang="ts">
import Button from 'primevue/button'
import { computed, onMounted, ref, watch } from 'vue'

import {
  editAnswer,
  fieldMessage,
  inspectionState,
  newIdempotencyKey,
  submitAnswer,
  submitInspection,
  type AnsweredRow,
  type InspectionState,
} from '@/api/claims'

import AnswerFile from './AnswerFile.vue'
import AnswerInput from './AnswerInput.vue'
import Banner from './Banner.vue'
import ConfirmDialog from './ConfirmDialog.vue'

const props = defineProps<{ inspectionId: string; otherAttempts?: number }>()
const emit = defineEmits<{ answered: [count: number]; submitted: [] }>()

const state = ref<InspectionState>()
const loadError = ref<string>()
const draft = ref<string | string[]>('')
const fieldError = ref<string>()
const failure = ref<string>()
const busy = ref(false)
const uploading = ref(false)
let key = newIdempotencyKey()

// One row at a time can be edited; it has its own draft so the active card is untouched.
const editing = ref<string>()
const editDraft = ref<string | string[]>('')
const editError = ref<string>()
const editFailure = ref<string>()
const saving = ref(false)
const editUploading = ref(false)
let editKey = newIdempotencyKey()

type Value = boolean | string | string[]
const isList = (type?: string) => type === 'choice' || type === 'multi_choice'
const emptyDraft = (type?: string): string | string[] => (isList(type) ? [] : '')
/** The text or list the input edits, from a stored value. */
const toDraft = (type: string, value: Value): string | string[] =>
  type === 'file' ? '' : typeof value === 'boolean' ? (value ? 'Yes' : 'No') : type === 'choice' ? [String(value)] : Array.isArray(value) ? [...value] : String(value)
/** The value to send. */
const toValue = (type: string, d: string | string[]): Value =>
  type === 'boolean' ? d === 'Yes' : type === 'choice' ? (d as string[])[0] ?? '' : type === 'multi_choice' ? (d as string[]) : (d as string)
const sameDraft = (a: string | string[], b: string | string[]) =>
  Array.isArray(a) && Array.isArray(b) ? a.length === b.length && [...a].sort().join('\n') === [...b].sort().join('\n') : String(a).trim() === String(b).trim()
const filled = (d: string | string[]) => (Array.isArray(d) ? d.length > 0 : d.trim().length > 0)

function apply(next: InspectionState) {
  state.value = next
  emit('answered', next.answered.length)
}
async function load() {
  loadError.value = undefined
  const res = await inspectionState(props.inspectionId)
  if (res.ok) apply(res.result)
  else loadError.value = res.error.message
}
onMounted(load)
watch(() => props.inspectionId, () => { state.value = undefined; reset(); cancel(); load() })

function reset() {
  draft.value = emptyDraft(current.value?.type)
  uploading.value = false
  fieldError.value = undefined
  failure.value = undefined
  key = newIdempotencyKey()
}

const current = computed(() => state.value?.current ?? null)
const supported = computed(() => ['boolean', 'number', 'choice', 'multi_choice', 'text', 'file'].includes(current.value?.type ?? ''))
const ready = computed(() => filled(draft.value) && !uploading.value)

/** Stale or not-askable means someone moved the inspection on: show where it really is. */
async function resync(set: (m: string) => void) {
  reset()
  cancel()
  await load()
  set('The inspection changed. Check the question and answer again.')
}

async function next() {
  const q = current.value
  const s = state.value
  if (!q || !s || busy.value || !ready.value) return
  busy.value = true
  fieldError.value = undefined
  failure.value = undefined
  const value = toValue(q.type, draft.value)
  const res = await submitAnswer(props.inspectionId, { question_id: q.id, value, expected_answer_seq: s.answer_seq }, key)
  busy.value = false
  if (res.ok) {
    apply(res.result)
    reset()
    return
  }
  const code = res.error.code as string
  if (code === 'StaleClaimState' || code === 'NotAskable') return resync((m) => (failure.value = m))
  const inline = res.error.code === 'Validation' ? fieldMessage(res.error, 'value') : undefined
  if (inline) {
    fieldError.value = inline
    key = newIdempotencyKey()
    return
  }
  failure.value = res.error.message
  if (res.error.code !== 'Transient') key = newIdempotencyKey()
}

const display = (value: Value, unit: string | null | undefined) =>
  typeof value === 'boolean' ? (value ? 'Yes' : 'No') : Array.isArray(value) ? value.join(', ') : unit ? `${value} ${unit}` : value

function edit(row: AnsweredRow) {
  editing.value = row.answer_id
  editDraft.value = toDraft(row.type, row.value)
  editError.value = undefined
  editFailure.value = undefined
  editKey = newIdempotencyKey()
}
function cancel() {
  editing.value = undefined
  editError.value = undefined
  editFailure.value = undefined
}
async function save(row: AnsweredRow) {
  const s = state.value
  if (!s || saving.value) return
  if (row.type !== 'file' && sameDraft(editDraft.value, toDraft(row.type, row.value))) return cancel() // unchanged: nothing to save
  saving.value = true
  editError.value = undefined
  editFailure.value = undefined
  const value = toValue(row.type, editDraft.value)
  const res = await editAnswer(props.inspectionId, row.answer_id, { value, expected_answer_seq: s.answer_seq }, editKey)
  saving.value = false
  if (res.ok) {
    apply(res.result)
    cancel()
    return
  }
  const code = res.error.code as string
  if (code === 'StaleClaimState' || code === 'NotAskable') return resync((m) => (failure.value = m))
  const inline = res.error.code === 'Validation' ? fieldMessage(res.error, 'value') : undefined
  if (inline) {
    editError.value = inline
    editKey = newIdempotencyKey()
    return
  }
  editFailure.value = res.error.message
  if (res.error.code !== 'Transient') editKey = newIdempotencyKey()
}

// Submit: one confirmed call. A transient failure keeps the key so a retry cannot submit twice.
const confirming = ref(false)
const submitFailure = ref<string>()
let submitKey = newIdempotencyKey()
const submitMessage = computed(() =>
  (props.otherAttempts ?? 0) > 0
    ? 'Submit this inspection? Other attempts on this claim will be deleted.'
    : 'Submit this inspection? You cannot change the answers afterwards.',
)
function askSubmit() {
  submitFailure.value = undefined
  confirming.value = true
}
async function runSubmit() {
  const s = state.value
  if (!s) return
  const res = await submitInspection(props.inspectionId, { expected_answer_seq: s.answer_seq }, submitKey)
  if (res.ok) {
    emit('submitted')
    return
  }
  confirming.value = false
  const code = res.error.code as string
  if (code === 'StaleClaimState') {
    submitKey = newIdempotencyKey()
    return resync((m) => (failure.value = m))
  }
  submitFailure.value = res.error.message
  if (res.error.code !== 'Transient') submitKey = newIdempotencyKey()
}
</script>

<template>
  <div class="questions">
    <p v-if="!state && !loadError" aria-busy="true">Loading...</p>
    <Banner v-else-if="loadError" variant="danger" :message="loadError" :action="{ label: 'Retry' }" @action="load" />
    <template v-else-if="state">
      <aside class="progress-sidebar" aria-label="Progress">
        <p class="count"><strong>{{ state.answered.length }} answered</strong></p>
        <div
          class="track"
          role="progressbar"
          :aria-valuenow="state.answered.length"
          aria-valuemin="0"
          :aria-label="`${state.answered.length} answered`"
        >
          <div class="fill" :style="{ width: state.done ? '100%' : `${Math.min(100, state.answered.length * 10)}%` }" />
        </div>
        <ul class="topics">
          <li v-for="a in state.answered" :key="a.answer_id" class="topic done-topic"><span aria-hidden="true">✓</span> {{ a.text }}</li>
          <li v-if="current" class="topic current-topic" aria-current="step"><span class="dot" aria-hidden="true" /> {{ current.text }}</li>
        </ul>
      </aside>
      <div class="main">
        <Banner v-if="failure" variant="warning" :message="failure" />
        <div v-for="a in state.answered" :key="a.answer_id" class="question-row">
          <template v-if="editing === a.answer_id">
            <div class="edit">
              <span class="q">{{ a.text }}</span>
              <AnswerInput
                v-model="editDraft"
                :type="a.type"
                :options="a.options"
                :unit="a.unit"
                v-model:uploading="editUploading"
                :error="editError"
                :disabled="saving"
                :label="`Edit answer: ${a.text}`"
                @enter="save(a)"
              />
              <Banner v-if="editFailure" variant="danger" :message="editFailure" />
              <div class="actions">
                <span v-if="saving" class="muted">Saving...</span>
                <Button label="Cancel" severity="secondary" type="button" :disabled="saving" @click="cancel" />
                <Button label="Save" type="button" :disabled="saving || editUploading || !filled(editDraft)" @click="save(a)" />
              </div>
            </div>
          </template>
          <template v-else>
            <span class="q">{{ a.text }}</span>
            <span class="right">
              <AnswerFile v-if="a.file" :file="a.file" />
              <strong v-else :class="['a', { mono: a.type === 'number', prose: a.type === 'text' }]">{{ display(a.value, a.unit) }}</strong>
              <button v-if="state.editable && !editing" type="button" class="link" :aria-label="`Edit answer: ${a.text}`" @click="edit(a)">Edit</button>
            </span>
          </template>
        </div>
        <Banner v-if="submitFailure" variant="danger" :message="submitFailure" />
        <div v-if="state.done && state.editable" class="actions">
          <Button label="Submit inspection" type="button" @click="askSubmit" />
        </div>
        <ConfirmDialog
          v-model:open="confirming"
          title="Submit inspection"
          :message="submitMessage"
          action-label="Submit"
          :action="runSubmit"
        />
        <p v-if="state.done && !state.editable" class="muted done">All questions answered.</p>
        <section v-if="!state.done && current" class="active-question-card" aria-label="Current question">
          <h2 class="question">{{ current.text }}</h2>
          <AnswerInput
            v-model="draft"
            :type="current.type"
            :options="current.options"
            :unit="current.unit"
            :help="current.help"
            :key="current.id"
            v-model:uploading="uploading"
            :error="fieldError"
            :disabled="busy"
            label="Answer"
            @enter="next"
          />
          <div class="actions">
            <Button
              :label="busy ? 'Saving...' : 'Next question'"
              type="button"
              :disabled="!supported || !ready || busy"
              :loading="busy"
              @click="next"
            />
          </div>
        </section>
      </div>
    </template>
  </div>
</template>

<style scoped>
.questions {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 3fr);
  gap: var(--p-graphite-spacing-5);
}
.track {
  height: var(--p-graphite-spacing-2);
  background: var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-md);
  overflow: hidden;
}
.fill {
  height: 100%;
  background: var(--p-graphite-accent);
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
.question-row {
  display: flex;
  justify-content: space-between;
  gap: var(--p-graphite-spacing-4);
  min-height: var(--p-graphite-spacing-row-height);
  align-items: center;
  border-bottom: 1px solid var(--p-graphite-border);
}
.prose {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  text-align: right;
  min-width: 0;
}
.mono {
  font-family: var(--p-graphite-typography-mono-strong-font-family);
}
.active-question-card {
  margin-top: var(--p-graphite-spacing-4);
  padding: var(--p-graphite-spacing-4);
  border: 1px solid var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-md);
}
.question {
  margin: 0 0 var(--p-graphite-spacing-3);
  font-size: inherit;
  font-weight: 600;
}
.right {
  display: flex;
  align-items: center;
  gap: var(--p-graphite-spacing-3);
}
.link {
  border: 0;
  background: none;
  padding: 0;
  color: var(--p-graphite-accent);
  font: inherit;
  cursor: pointer;
}
.edit {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-2);
  width: 100%;
  padding: var(--p-graphite-spacing-2) 0;
}
.edit .actions {
  align-items: center;
  gap: var(--p-graphite-spacing-2);
}
.muted {
  color: var(--p-graphite-muted);
}
.actions {
  display: flex;
  justify-content: flex-end;
  margin-top: var(--p-graphite-spacing-3);
}
</style>

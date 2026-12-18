<script setup lang="ts">
import Button from 'primevue/button'
import Checkbox from 'primevue/checkbox'
import InputText from 'primevue/inputtext'
import { computed, ref } from 'vue'

import {
  clearReviewed,
  flagItem,
  markReviewed,
  setFlagResolved,
  newIdempotencyKey,
  type Clause,
  type FactView,
  type QuestionView,
  type RuleSet,
  type RuleView,
} from '@/api/policies'
import Banner from '@/components/Banner.vue'

import { isStale } from './editorSave'
import FlagChip from './FlagChip.vue'
import QuestionForm from './QuestionForm.vue'
import RuleForm from './RuleForm.vue'
import { ANSWER_LABEL, fromCondition } from './ruleDraft'

/** One side-by-side pair: the source clause on the left, the Rule or Question on the right. */
const props = defineProps<{
  uploadId: string
  kind: 'rule' | 'question'
  item: RuleView | QuestionView
  facts: FactView[]
  questions: QuestionView[]
  clauses: Clause[]
  editable: boolean
  locked?: boolean
}>()
const emit = defineEmits<{ updated: [ruleSet: RuleSet]; stale: [message: string]; busy: [on: boolean] }>()

const clause = computed(() => props.clauses.find((c) => c.id === props.item.clause?.id))
const excerpt = computed(() => clause.value?.text ?? '')
const rule = computed(() => (props.kind === 'rule' ? (props.item as RuleView) : undefined))
const question = computed(() => (props.kind === 'question' ? (props.item as QuestionView) : undefined))
const inputId = computed(() => `reviewed-${props.item.id}`)
const canEdit = computed(() => (rule.value ? !!fromCondition(rule.value.condition) : true))

const editing = ref(false)
const pending = ref(false)
const error = ref<string>()
let key = ''
let keyFor = ''

async function toggle(on: boolean | undefined) {
  if (pending.value || props.locked) return
  pending.value = true
  emit('busy', true)
  error.value = undefined
  const sig = `${on ? 'mark' : 'clear'}:${props.item.content_hash}`
  if (sig !== keyFor) {
    key = newIdempotencyKey()
    keyFor = sig
  }
  const res = on
    ? await markReviewed(props.uploadId, props.item.id, props.item.content_hash, key)
    : await clearReviewed(props.uploadId, props.item.id, key)
  pending.value = false
  emit('busy', false)
  if (res.ok) {
    key = keyFor = ''
    emit('updated', res.result)
  } else if (isStale(res.error) || res.error.code === 'Validation') {
    key = keyFor = ''
    if (isStale(res.error)) emit('stale', res.error.message)
    else error.value = res.error.message
  } else {
    error.value = res.error.message
    pendingTarget = !!on
  }
}
let pendingTarget = false
let retryAction: () => unknown = () => toggle(pendingTarget)
const retry = () => retryAction()

const MAX_NOTE = 300
const flagging = ref(false)
const note = ref('')
const noteError = ref<string>()
const flags = computed(() => props.item.flags)
const keys = new Map<string, string>()

/** One flag action at a time across the list. The key stays with the same action until it succeeds or is refused. */
async function act(sig: string, call: (key: string) => ReturnType<typeof markReviewed>): Promise<boolean> {
  if (pending.value || props.locked) return false
  if (!keys.has(sig)) keys.set(sig, newIdempotencyKey())
  retryAction = () => act(sig, call)
  pending.value = true
  emit('busy', true)
  error.value = noteError.value = undefined
  const res = await call(keys.get(sig)!)
  pending.value = false
  emit('busy', false)
  if (res.ok) {
    keys.delete(sig)
    emit('updated', res.result)
    return true
  }
  if (res.error.code !== 'Transient') keys.delete(sig)
  if (isStale(res.error)) emit('stale', res.error.message)
  else {
    const onNote = flagging.value && res.error.code === 'Validation' && Array.isArray(res.error.details) && res.error.details.some((d) => d.field === 'note')
    if (onNote) noteError.value = res.error.message
    else if (res.error.code === 'Validation') emit('stale', res.error.message)
    else error.value = res.error.message
  }
  return false
}

function cancelFlag() {
  flagging.value = false
  keys.clear()
}
function startFlag() {
  keys.clear()
  note.value = ''
  noteError.value = undefined
  flagging.value = true
}
async function saveFlag() {
  const text = note.value.trim()
  if (!text) return void (noteError.value = 'Enter a note.')
  if (await act(`flag|${text}`, (key) => flagItem(props.uploadId, props.item.id, text, key))) flagging.value = false
}
const resolve = (id: string, resolved: boolean) => act(`${resolved ? 'resolve' : 'reopen'}|${id}`, (key) => setFlagResolved(props.uploadId, id, resolved, key))

function saved(next: RuleSet) {
  editing.value = false
  emit('updated', next)
}
function staleSave(message: string) {
  editing.value = false
  emit('stale', message)
}
</script>

<template>
  <article class="row" :aria-label="`${kind === 'rule' ? 'Rule' : 'Question'} ${item.id}`">
    <div class="source">
      <template v-if="clause">
        <p class="ref mono">{{ clause.label }} · page {{ clause.page }}</p>
        <p class="excerpt">{{ excerpt }}</p>
      </template>
      <p v-else class="muted">The source clause is no longer in the document.</p>
    </div>

    <div class="item">
      <template v-if="!editing">
        <template v-if="rule">
          <p class="summary">{{ rule.summary }}</p>
          <p class="meta"><strong>{{ rule.outcome }}</strong> · priority <span class="mono">{{ rule.priority }}</span></p>
        </template>
        <template v-else-if="question">
          <p class="summary">{{ question.text }}</p>
          <p class="meta">
            #<span class="mono">{{ question.order }}</span> · {{ question.fact_name }} · {{ ANSWER_LABEL[question.answer_type] }}
            <template v-if="question.trigger_summary"> · ask only when {{ question.trigger_summary }}</template>
          </p>
        </template>

        <div class="controls">
          <label v-if="editable" class="check" :for="inputId">
            <Checkbox :model-value="item.reviewed" binary :input-id="inputId" :disabled="pending || locked" :aria-label="`Mark ${kind} ${item.id} reviewed`" @update:model-value="toggle" />
            Mark reviewed
          </label>
          <span v-if="item.drafted_by_ai" class="mark mark-ai">Drafted by AI<template v-if="item.ai_edited"> · edited</template></span>
          <span v-if="item.reviewed" class="mark mark-ok">Reviewed</span>
          <span v-else-if="item.edited" class="mark mark-edited">Edited</span>
          <span v-if="editable && !canEdit" class="muted">The editor cannot show this condition.</span>
          <Button v-if="editable && !flagging" label="Flag as ambiguous" text size="small" :aria-label="`Flag ${kind} ${item.id} as ambiguous`" :disabled="pending || locked" @click="startFlag" />
          <Button v-if="editable && canEdit" label="Edit" text size="small" :aria-label="`Edit ${kind} ${item.id}`" @click="editing = true" />
        </div>
        <Banner v-if="error" variant="danger" :message="error" :action="{ label: 'Retry' }" @action="retry" />

        <ul v-if="flags.length" class="flags" aria-label="Flags">
          <li v-for="fl in flags" :key="fl.id" class="flag-line">
            <FlagChip :resolved="fl.resolved" />
            <span class="note">{{ fl.note }}</span>
            <Button
              v-if="editable"
              :label="fl.resolved ? 'Reopen' : 'Mark resolved'"
              text
              size="small"
              :disabled="pending || locked"
              :aria-label="`${fl.resolved ? 'Reopen' : 'Mark resolved'}: ${fl.note}`"
              @click="resolve(fl.id, !fl.resolved)"
            />
          </li>
        </ul>
        <form v-if="flagging" class="flag-form" novalidate @submit.prevent="saveFlag">
          <label class="field"><span>Note</span>
            <InputText v-model="note" aria-label="Flag note" :maxlength="MAX_NOTE" :invalid="!!noteError" />
            <small class="muted">{{ note.trim().length }} / {{ MAX_NOTE }}</small>
            <small v-if="noteError" class="err" role="alert">{{ noteError }}</small>
          </label>
          <div class="controls">
            <Button type="button" label="Cancel" severity="secondary" size="small" :disabled="pending" @click="cancelFlag" />
            <Button type="submit" :label="pending ? 'Saving...' : 'Save flag'" size="small" :disabled="pending || locked" :aria-busy="pending" />
          </div>
        </form>
      </template>

      <RuleForm
        v-else-if="rule"
        :upload-id="uploadId"
        :facts="facts"
        :clauses="clauses"
        :rule="rule"
        @saved="saved"
        @stale="staleSave"
        @cancel="editing = false"
      />
      <QuestionForm
        v-else-if="question"
        :upload-id="uploadId"
        :facts="facts"
        :questions="questions"
        :clauses="clauses"
        :question="question"
        @saved="saved"
        @stale="staleSave"
        @cancel="editing = false"
      />
    </div>
  </article>
</template>

<style scoped>
.row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  border: 1px solid var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-md);
  overflow: hidden;
}
.source {
  padding: var(--p-graphite-spacing-3);
  background: var(--p-graphite-bg);
  min-width: 0;
}
.item {
  padding: var(--p-graphite-spacing-3);
  background: var(--p-graphite-surface);
  min-width: 0;
}
.ref {
  margin: 0 0 var(--p-graphite-spacing-1);
  color: var(--p-graphite-muted);
}
.excerpt {
  max-height: 12rem;
  overflow-y: auto;
}
.excerpt,
.summary,
.meta {
  margin: 0 0 var(--p-graphite-spacing-1);
  overflow-wrap: anywhere;
}
.meta {
  color: var(--p-graphite-muted);
}
.controls {
  display: flex;
  align-items: center;
  gap: var(--p-graphite-spacing-3);
  margin-top: var(--p-graphite-spacing-2);
}
.check {
  display: inline-flex;
  align-items: center;
  gap: var(--p-graphite-spacing-1);
}
.mark {
  font-weight: 600;
}
.mark-ok {
  color: var(--p-graphite-success);
}
.mark-edited {
  color: var(--p-graphite-warning);
}
.mark-ai {
  color: var(--p-graphite-muted);
  font-weight: 400;
}
.flags {
  list-style: none;
  margin: var(--p-graphite-spacing-2) 0 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-1);
}
.flag-line {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--p-graphite-spacing-2);
}
.note {
  overflow-wrap: anywhere;
}
.flag-form {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-2);
  margin-top: var(--p-graphite-spacing-2);
}
.field {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-1);
}
.err {
  color: var(--p-graphite-danger);
}
.muted {
  margin: 0;
  color: var(--p-graphite-muted);
}
.mono {
  font-family: var(--p-graphite-typography-mono-font-family, ui-monospace, monospace);
}
@media (max-width: 720px) {
  .row {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

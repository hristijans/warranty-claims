<script setup lang="ts">
import Button from 'primevue/button'
import Checkbox from 'primevue/checkbox'
import InputText from 'primevue/inputtext'
import Select from 'primevue/select'
import { computed, ref } from 'vue'

import {
  createQuestion,
  deleteQuestion,
  inUse,
  moveQuestion,
  newIdempotencyKey,
  updateQuestion,
  type Clause,
  type FactView,
  type QuestionView,
  type RuleSet,
} from '@/api/policies'
import Banner from '@/components/Banner.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import EmptyState from '@/components/EmptyState.vue'

import ConditionBuilder from './ConditionBuilder.vue'
import { fieldErrors, isStale, useAttempt } from './editorSave'
import QuestionPreview from './QuestionPreview.vue'
import { clauseLabel, fromCondition, newTerm, toCondition, conditionFacts, type Group, type TermDraft } from './ruleDraft'

const props = defineProps<{ uploadId: string; facts: FactView[]; questions: QuestionView[]; clauses: Clause[]; editable: boolean }>()
const emit = defineEmits<{ updated: [ruleSet: RuleSet]; 'open-clause': [clauseId: string]; stale: [message: string] }>()

const MAX_TEXT = 300
const ANSWER_LABEL: Record<string, string> = {
  yes_no: 'Yes/No',
  numeric: 'Number',
  select: 'Select one',
  multi_select: 'Select several',
  free_text: 'Free text',
  file_upload: 'File upload',
}
const ANSWER_OF: Record<FactView['type'], string> = {
  boolean: 'yes_no',
  number: 'numeric',
  choice: 'select',
  multi_choice: 'multi_select',
  text: 'free_text',
  file: 'file_upload',
  date: 'free_text',
}

const clauseOptions = computed(() => props.clauses.map((c) => ({ id: c.id, label: clauseLabel(c.label, c.text) })))
const askedIds = computed(() => new Set(props.questions.map((q) => q.fact_id)))
const askable = computed(() => props.facts.filter((f) => !askedIds.value.has(f.id)))

const open = ref(false)
const editingId = ref<string | null>(null)
let editingHash = ''
const text = ref('')
const factId = ref<string>()
const clauseId = ref<string>()
const withTrigger = ref(false)
const group = ref<Group>('and')
const terms = ref<TermDraft[]>([])
const saving = ref(false)
const errors = ref<Record<string, string>>({})
const saveError = ref<string>()
const notice = ref<string>()
const attempt = useAttempt()

const fact = computed(() => props.facts.find((f) => f.id === factId.value))
const answerType = computed(() => (fact.value ? ANSWER_OF[fact.value.type] : ''))
const rangeText = computed(() => {
  const r = fact.value?.valid_range
  return r ? `${r.lower_closed ? '[' : '('}${r.lower}, ${r.upper}${r.upper_closed ? ']' : ')'}` : ''
})

function reset() {
  errors.value = {}
  saveError.value = undefined
  notice.value = undefined
  attempt.clear()
}
function startCreate() {
  notice.value = undefined
  editingId.value = null
  text.value = ''
  factId.value = undefined
  clauseId.value = undefined
  withTrigger.value = false
  group.value = 'and'
  terms.value = []
  reset()
  open.value = true
}
function startEdit(q: QuestionView) {
  editingId.value = q.id
  editingHash = q.content_hash
  text.value = q.text
  factId.value = q.fact_id
  clauseId.value = q.clause?.id
  group.value = 'and'
  terms.value = []
  withTrigger.value = false
  if (q.trigger) {
    const parsed = fromCondition(q.trigger)
    if (parsed) {
      group.value = parsed.group
      terms.value = parsed.terms
      withTrigger.value = true
    }
  }
  reset()
  if (q.trigger && !withTrigger.value) notice.value = 'The trigger shape cannot be shown here; saving removes it.'
  open.value = true
}
function onTrigger(on: boolean | undefined) {
  withTrigger.value = !!on
  if (on && !terms.value.length) {
    const first = conditionFacts(props.facts).find((f) => f.id !== factId.value)
    terms.value = [newTerm(first?.id)]
  }
}
function close() {
  if (!saving.value) open.value = false
}

async function save() {
  if (saving.value) return
  const trigger = withTrigger.value ? toCondition(group.value, terms.value, props.facts) : null
  const edit = { text: text.value, trigger, clause_id: clauseId.value ?? '' }
  const id = editingId.value
  const sig = JSON.stringify([id, factId.value, edit])
  const key = attempt.keyFor(sig)
  saving.value = true
  errors.value = {}
  saveError.value = undefined
  const res =
    id === null
      ? await createQuestion(props.uploadId, { ...edit, fact_id: factId.value ?? '' }, key)
      : await updateQuestion(props.uploadId, id, edit, editingHash, key)
  saving.value = false
  if (res.ok) {
    attempt.clear()
    open.value = false
    emit('updated', res.result)
    return
  }
  if (isStale(res.error)) {
    attempt.clear()
    open.value = false
    emit('stale', res.error.message)
  } else if (res.error.code === 'Validation') {
    attempt.clear()
    const next = fieldErrors(res.error, ['text', 'fact_id', 'clause_id', 'trigger'])
    errors.value = next
    if (!Object.keys(next).length) saveError.value = res.error.message
  } else saveError.value = res.error.message
}

const moving = ref(false)
async function move(q: QuestionView, direction: 'up' | 'down') {
  if (moving.value) return
  moving.value = true
  notice.value = undefined
  const res = await moveQuestion(props.uploadId, q.id, direction, q.content_hash, newIdempotencyKey())
  moving.value = false
  if (res.ok) emit('updated', res.result)
  else if (isStale(res.error)) emit('stale', res.error.message)
  else notice.value = res.error.message
}

const target = ref<QuestionView | null>(null)
let deleteKey = ''
function askDelete(q: QuestionView) {
  notice.value = undefined
  deleteKey = newIdempotencyKey()
  target.value = q
}
async function confirmDelete() {
  const q = target.value
  if (!q) return
  const res = await deleteQuestion(props.uploadId, q.id, q.content_hash, deleteKey)
  if (res.ok) {
    target.value = null
    emit('updated', res.result)
    return
  }
  if (isStale(res.error)) {
    target.value = null
    emit('stale', res.error.message)
    return
  }
  const used = inUse(res.error)
  if (used) {
    notice.value = `In use by ${used.count} ${used.count === 1 ? 'question' : 'questions'}. Archive or reassign first.`
    target.value = null
    return
  }
  notice.value = res.error.message
  target.value = null
}
const dialogOpen = computed({
  get: () => target.value !== null,
  set: (v: boolean) => {
    if (!v) target.value = null
  },
})
</script>

<template>
  <section class="questions" aria-label="Questions">
    <header class="head">
      <h3>Questions</h3>
      <Button v-if="editable && questions.length && facts.length" label="Add question" size="small" @click="startCreate" />
    </header>
    <Banner v-if="notice" variant="warning" :message="notice" />

    <form v-if="open" class="panel" novalidate @submit.prevent="save">
      <label class="field">
        <span>Question text</span>
        <InputText v-model="text" name="text" aria-label="Question text" :maxlength="MAX_TEXT" :invalid="!!errors.text" />
        <small class="muted">{{ text.trim().length }} / {{ MAX_TEXT }}</small>
        <small v-if="errors.text" class="error" role="alert">{{ errors.text }}</small>
      </label>
      <label class="field">
        <span>Fact</span>
        <span v-if="editingId !== null" class="static">{{ fact?.name }}</span>
        <Select v-else v-model="factId" :options="askable" option-label="name" option-value="id" placeholder="Choose a fact" aria-label="Question fact" />
        <small v-if="errors.fact_id" class="error" role="alert">{{ errors.fact_id }}</small>
      </label>
      <p v-if="fact" class="meta">
        Answer type: <strong>{{ ANSWER_LABEL[answerType] }}</strong>
        <span v-if="fact.type === 'number'" class="mono"> · {{ rangeText }}{{ fact.unit ? ` ${fact.unit}` : '' }}</span>
        <span v-else-if="fact.options.length"> · {{ fact.options.join(', ') }}</span>
      </p>
      <label class="field">
        <span>Source clause</span>
        <Select v-model="clauseId" :options="clauseOptions" option-label="label" option-value="id" filter placeholder="Choose a clause" aria-label="Source clause" />
        <small v-if="errors.clause_id" class="error" role="alert">{{ errors.clause_id }}</small>
      </label>
      <label class="check"><Checkbox :model-value="withTrigger" binary input-id="ask-only-when" @update:model-value="onTrigger" /> Ask only when</label>
      <ConditionBuilder v-if="withTrigger" v-model:group="group" :facts="facts" :terms="terms" :exclude-fact-id="factId" :error="errors.trigger" />
      <QuestionPreview v-if="fact" :text="text" :answer-type="answerType" :unit="fact.unit" :options="fact.options" />
      <Banner v-if="saveError" variant="danger" :message="saveError" :action="{ label: 'Retry' }" @action="save" />
      <div class="actions">
        <Button type="button" label="Cancel" severity="secondary" :disabled="saving" @click="close" />
        <Button type="submit" :label="saving ? 'Saving...' : 'Save question'" :disabled="saving" :aria-busy="saving" />
      </div>
    </form>

    <template v-if="!questions.length && !open">
      <EmptyState v-if="facts.length" title="No questions yet." :action="editable ? { label: 'Add question' } : undefined" @action="startCreate" />
      <template v-else>
        <EmptyState title="No questions yet." />
        <p class="muted">Add a fact on the Rules tab first.</p>
      </template>
    </template>
    <table v-if="questions.length" class="table">
      <thead>
        <tr><th class="num">#</th><th>Question</th><th>Fact</th><th>Answer</th><th>Ask only when</th><th>Clause</th><th /></tr>
      </thead>
      <tbody>
        <tr v-for="(q, i) in questions" :key="q.id">
          <td class="num mono">{{ i + 1 }}</td>
          <td class="cut" :title="q.text">{{ q.text }}</td>
          <td class="cut">{{ q.fact_name }}</td>
          <td>{{ ANSWER_LABEL[q.answer_type] }}</td>
          <td class="cut muted" :title="q.trigger_summary ?? ''">{{ q.trigger_summary ?? 'Always' }}</td>
          <td><button v-if="q.clause" type="button" class="link mono" @click="emit('open-clause', q.clause.id)">{{ q.clause.label }}</button></td>
          <td class="row-actions">
            <template v-if="editable">
              <Button label="Up" text size="small" :aria-label="`Move ${q.text} up`" :disabled="i === 0 || moving" @click="move(q, 'up')" />
              <Button label="Down" text size="small" :aria-label="`Move ${q.text} down`" :disabled="i === questions.length - 1 || moving" @click="move(q, 'down')" />
              <Button label="Edit" text size="small" :aria-label="`Edit question ${q.id}`" @click="startEdit(q)" />
              <Button label="Delete" text size="small" severity="danger" :aria-label="`Delete question ${q.id}`" @click="askDelete(q)" />
            </template>
          </td>
        </tr>
      </tbody>
    </table>

    <ConfirmDialog
      v-model:open="dialogOpen"
      :title="`Delete question ${target?.id ?? ''}?`"
      :message="`${target?.text ?? ''} Technicians will no longer be asked it.`"
      action-label="Delete"
      destructive
      :action="confirmDelete"
    />
  </section>
</template>

<style scoped>
.questions {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-2);
}
.head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
h3 {
  margin: 0;
}
.panel {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-3);
  padding: var(--p-graphite-spacing-3);
  border: 1px solid var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-md);
}
.field {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-1);
}
.meta {
  margin: 0;
}
.check {
  display: inline-flex;
  align-items: center;
  gap: var(--p-graphite-spacing-1);
}
.error {
  color: var(--p-graphite-danger);
}
.actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--p-graphite-spacing-2);
}
.table {
  width: 100%;
  border-collapse: collapse;
  table-layout: fixed;
}
.table th {
  text-align: left;
  color: var(--p-graphite-muted);
  font-weight: 500;
}
.table td {
  height: var(--p-graphite-spacing-row-height);
  padding: 0 var(--p-graphite-spacing-2);
  border-bottom: 1px solid var(--p-graphite-border);
}
.cut {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.num {
  width: 2.5rem;
  text-align: right;
}
.row-actions {
  width: 14rem;
  text-align: right;
  white-space: nowrap;
}
.link {
  background: none;
  border: 0;
  padding: 0;
  color: var(--p-graphite-accent);
  cursor: pointer;
}
.muted {
  color: var(--p-graphite-muted);
}
.mono {
  font-family: var(--p-graphite-typography-mono-font-family, ui-monospace, monospace);
}
</style>

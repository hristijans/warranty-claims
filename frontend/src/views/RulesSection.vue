<script setup lang="ts">
import Button from 'primevue/button'
import Checkbox from 'primevue/checkbox'
import InputText from 'primevue/inputtext'
import MultiSelect from 'primevue/multiselect'
import Select from 'primevue/select'
import { computed, ref } from 'vue'

import {
  createRule,
  deleteRule,
  fieldMessage,
  newIdempotencyKey,
  updateRule,
  type Clause,
  type FactView,
  type Outcome,
  type RuleInput,
  type RuleSet,
  type RuleView,
} from '@/api/policies'
import Banner from '@/components/Banner.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import EmptyState from '@/components/EmptyState.vue'

import {
  OPS,
  clauseLabel,
  conditionFacts,
  fromCondition,
  newTerm,
  resetTerm,
  toCondition,
  type BoundMode,
  type Group,
  type TermDraft,
} from './ruleDraft'

const props = defineProps<{ uploadId: string; facts: FactView[]; rules: RuleView[]; clauses: Clause[]; editable: boolean }>()
const emit = defineEmits<{ updated: [ruleSet: RuleSet]; 'open-clause': [clauseId: string] }>()

const OUTCOMES: { value: Outcome; label: string }[] = [
  { value: 'replace', label: 'Replace' },
  { value: 'repair', label: 'Repair' },
  { value: 'reject', label: 'Reject' },
  { value: 'escalate', label: 'Escalate' },
]
const outcomeLabel = (o: Outcome) => OUTCOMES.find((x) => x.value === o)?.label ?? o
const BOUND_MODES: { value: BoundMode; label: string }[] = [
  { value: 'closed', label: 'closed' },
  { value: 'open', label: 'open' },
  { value: 'unbounded', label: 'unbounded' },
]

const usable = computed(() => conditionFacts(props.facts))
const factOf = (id: string) => props.facts.find((f) => f.id === id)
const clauseOptions = computed(() => props.clauses.map((c) => ({ id: c.id, label: clauseLabel(c.label, c.text) })))

const open = ref(false)
const editingId = ref<string | null>(null)
const group = ref<Group>('and')
const terms = ref<TermDraft[]>([])
const outcome = ref<Outcome>('reject')
const priority = ref('0')
const clauseId = ref<string>()
const saving = ref(false)
const conditionError = ref<string>()
const clauseError = ref<string>()
const saveError = ref<string>()
const editNotice = ref<string>()
let attempt: { sig: string; key: string } | null = null

function startCreate() {
  editingId.value = null
  group.value = 'and'
  terms.value = [newTerm(usable.value[0]?.id)]
  outcome.value = 'reject'
  priority.value = '0'
  clauseId.value = undefined
  reset()
  open.value = true
}
function startEdit(r: RuleView) {
  const parsed = fromCondition(r.condition)
  if (!parsed) {
    editNotice.value = 'This rule uses a condition shape the editor cannot show.'
    return
  }
  editNotice.value = undefined
  editingId.value = r.id
  group.value = parsed.group
  terms.value = parsed.terms
  outcome.value = r.outcome
  priority.value = String(r.priority)
  clauseId.value = r.clause?.id
  reset()
  open.value = true
}
function reset() {
  conditionError.value = clauseError.value = saveError.value = undefined
  attempt = null
}
function close() {
  if (!saving.value) open.value = false
}

const addTerm = () => terms.value.push(newTerm(usable.value[0]?.id))
const removeTerm = (key: number) => (terms.value = terms.value.filter((t) => t.key !== key))
function onFact(t: TermDraft) {
  resetTerm(t)
}

const priorityError = ref<string>()
const PRIORITY = /^-?\d{1,7}$/

function input(): RuleInput {
  return {
    condition: toCondition(group.value, terms.value, props.facts),
    outcome: outcome.value,
    priority: Number(priority.value.trim()),
    clause_id: clauseId.value ?? '',
  }
}

async function save() {
  if (saving.value) return
  priorityError.value = PRIORITY.test(priority.value.trim()) ? undefined : 'Priority is a whole number.'
  if (priorityError.value) return
  const body = input()
  const sig = JSON.stringify([editingId.value, body])
  if (!attempt || attempt.sig !== sig) attempt = { sig, key: newIdempotencyKey() }
  saving.value = true
  conditionError.value = clauseError.value = saveError.value = undefined
  const id = editingId.value
  const res = id === null ? await createRule(props.uploadId, body, attempt.key) : await updateRule(props.uploadId, id, body, attempt.key)
  saving.value = false
  if (res.ok) {
    attempt = null
    open.value = false
    emit('updated', res.result)
    return
  }
  if (res.error.code === 'Validation') {
    attempt = null
    clauseError.value = fieldMessage(res.error, 'clause_id')
    const d = res.error.details
    const cond = Array.isArray(d) ? d.find((f) => f.field?.startsWith('condition')) : undefined
    conditionError.value = cond?.message
    if (!clauseError.value && !conditionError.value) saveError.value = res.error.message
  } else saveError.value = res.error.message
}

const target = ref<RuleView | null>(null)
let deleteKey = ''
function askDelete(r: RuleView) {
  deleteKey = newIdempotencyKey()
  target.value = r
}
async function confirmDelete() {
  const r = target.value
  if (!r) return
  const res = await deleteRule(props.uploadId, r.id, deleteKey)
  if (!res.ok) throw new Error(res.error.message)
  target.value = null
  emit('updated', res.result)
}
const dialogOpen = computed({
  get: () => target.value !== null,
  set: (v: boolean) => {
    if (!v) target.value = null
  },
})
const unitOf = (t: TermDraft) => factOf(t.factId)?.unit ?? ''
</script>

<template>
  <section class="rules" aria-label="Rules">
    <header class="head">
      <h3>Rules</h3>
      <Button v-if="editable && rules.length" label="Add rule" size="small" @click="startCreate" />
    </header>

    <Banner v-if="editNotice" variant="warning" :message="editNotice" />
    <form v-if="open" class="panel" novalidate @submit.prevent="save">
      <div class="line">
        <Select v-model="group" :options="[{ value: 'and', label: 'all of' }, { value: 'or', label: 'any of' }]" option-label="label" option-value="value" aria-label="Match" />
        <span class="muted">these terms hold</span>
      </div>
      <div v-for="(t, i) in terms" :key="t.key" class="term">
        <label class="check"><Checkbox v-model="t.negated" binary :input-id="`not-${t.key}`" /> not</label>
        <Select
          v-model="t.factId"
          :options="usable"
          option-label="name"
          option-value="id"
          placeholder="Choose a fact"
          :aria-label="`Fact ${i + 1}`"
          @change="onFact(t)"
        />
        <template v-if="factOf(t.factId)?.type === 'boolean'">
          <Select v-model="t.yes" :options="[{ value: true, label: 'Yes' }, { value: false, label: 'No' }]" option-label="label" option-value="value" :aria-label="`Answer ${i + 1}`" />
        </template>
        <template v-else-if="factOf(t.factId)?.type === 'number'">
          <Select v-model="t.mode" :options="[{ value: 'cmp', label: 'compare' }, { value: 'range', label: 'range' }]" option-label="label" option-value="value" :aria-label="`Number term ${i + 1}`" />
          <template v-if="t.mode === 'cmp'">
            <Select v-model="t.op" :options="OPS" option-label="label" option-value="value" :aria-label="`Comparison ${i + 1}`" />
            <InputText v-model="t.value" class="mono" :aria-label="`Value ${i + 1}`" />
          </template>
          <template v-else>
            <Select v-model="t.lower.mode" :options="BOUND_MODES" option-label="label" option-value="value" :aria-label="`Lower end ${i + 1}`" />
            <InputText v-model="t.lower.value" class="mono" :disabled="t.lower.mode === 'unbounded'" :aria-label="`Lower bound ${i + 1}`" />
            <Select v-model="t.upper.mode" :options="BOUND_MODES" option-label="label" option-value="value" :aria-label="`Upper end ${i + 1}`" />
            <InputText v-model="t.upper.value" class="mono" :disabled="t.upper.mode === 'unbounded'" :aria-label="`Upper bound ${i + 1}`" />
          </template>
          <span v-if="unitOf(t)" class="unit">{{ unitOf(t) }}</span>
        </template>
        <template v-else-if="factOf(t.factId)">
          <span class="muted">{{ factOf(t.factId)?.type === 'multi_choice' ? 'includes' : 'is' }}</span>
          <MultiSelect v-model="t.options" :options="factOf(t.factId)?.options ?? []" placeholder="Choose options" :aria-label="`Options ${i + 1}`" />
        </template>
        <Button type="button" label="Remove" text size="small" :aria-label="`Remove term ${i + 1}`" :disabled="terms.length <= 1" @click="removeTerm(t.key)" />
      </div>
      <Button type="button" label="Add term" text size="small" :disabled="!usable.length" @click="addTerm" />
      <small v-if="!usable.length" class="muted">Add a yes/no, number or choice fact first.</small>
      <small v-if="conditionError" class="error" role="alert">{{ conditionError }}</small>

      <div class="line">
        <label class="field"><span>Outcome</span>
          <Select v-model="outcome" :options="OUTCOMES" option-label="label" option-value="value" aria-label="Outcome" />
        </label>
        <label class="field"><span>Priority</span>
          <InputText v-model="priority" class="mono narrow" inputmode="numeric" aria-label="Priority" :invalid="!!priorityError" />
          <small v-if="priorityError" class="error" role="alert">{{ priorityError }}</small>
        </label>
        <label class="field grow"><span>Source clause</span>
          <Select v-model="clauseId" :options="clauseOptions" option-label="label" option-value="id" filter placeholder="Choose a clause" aria-label="Source clause" />
          <small v-if="clauseError" class="error" role="alert">{{ clauseError }}</small>
        </label>
      </div>
      <Banner v-if="saveError" variant="danger" :message="saveError" :action="{ label: 'Retry' }" @action="save" />
      <div class="actions">
        <Button type="button" label="Cancel" severity="secondary" :disabled="saving" @click="close" />
        <Button type="submit" :label="saving ? 'Saving...' : 'Save rule'" :disabled="saving" :aria-busy="saving" />
      </div>
    </form>

    <EmptyState v-if="!rules.length && !open" title="No rules yet." :action="editable ? { label: 'Add rule' } : undefined" @action="startCreate" />
    <table v-if="rules.length" class="table">
      <thead>
        <tr><th>Condition</th><th>Outcome</th><th class="num">Priority</th><th>Clause</th><th /></tr>
      </thead>
      <tbody>
        <tr v-for="r in rules" :key="r.id">
          <td class="summary" :title="r.summary">{{ r.summary }}</td>
          <td :class="['outcome', `outcome-${r.outcome}`]">{{ outcomeLabel(r.outcome) }}</td>
          <td class="num mono">{{ r.priority }}</td>
          <td>
            <button v-if="r.clause" type="button" class="link mono" @click="emit('open-clause', r.clause.id)">{{ r.clause.label }}</button>
          </td>
          <td class="row-actions">
            <template v-if="editable">
              <Button label="Edit" text size="small" :aria-label="`Edit rule ${r.id}`" @click="startEdit(r)" />
              <Button label="Delete" text size="small" severity="danger" :aria-label="`Delete rule ${r.id}`" @click="askDelete(r)" />
            </template>
          </td>
        </tr>
      </tbody>
    </table>

    <ConfirmDialog
      v-model:open="dialogOpen"
      :title="`Delete rule ${target?.id ?? ''}?`"
      :message="`${target?.summary ?? ''}. Claims will no longer be checked against it.`"
      action-label="Delete"
      destructive
      :action="confirmDelete"
    />
  </section>
</template>

<style scoped>
.rules {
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
.line,
.term {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: var(--p-graphite-spacing-2);
}
.term {
  align-items: center;
}
.field {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-1);
}
.grow {
  flex: 1;
  min-width: 12rem;
}
.narrow {
  width: 6rem;
}
.check {
  display: inline-flex;
  align-items: center;
  gap: var(--p-graphite-spacing-1);
}
.unit {
  color: var(--p-graphite-muted);
  text-align: right;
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
.summary {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.num {
  text-align: right;
  width: 5rem;
}
.row-actions {
  width: 9rem;
  text-align: right;
  white-space: nowrap;
}
.outcome {
  width: 6rem;
  font-weight: 600;
}
.outcome-reject {
  color: var(--p-graphite-danger);
}
.outcome-escalate {
  color: var(--p-graphite-warning);
}
.outcome-replace,
.outcome-repair {
  color: var(--p-graphite-info);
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

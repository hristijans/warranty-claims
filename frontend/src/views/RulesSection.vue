<script setup lang="ts">
import Button from 'primevue/button'
import InputText from 'primevue/inputtext'
import Select from 'primevue/select'
import { computed, ref, watch } from 'vue'

import {
  createRule,
  deleteRule,
  fieldMessage,
  newIdempotencyKey,
  updateRule,
  type Clause,
  type FactView,
  type Finding,
  type Outcome,
  type RuleInput,
  type RuleSet,
  type RuleView,
} from '@/api/policies'
import Banner from '@/components/Banner.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import EmptyState from '@/components/EmptyState.vue'

import ConditionBuilder from './ConditionBuilder.vue'
import { isStale, useAttempt } from './editorSave'
import { clauseLabel, conditionFacts, fromCondition, newTerm, toCondition, type Group, type TermDraft } from './ruleDraft'

const props = defineProps<{
  uploadId: string
  facts: FactView[]
  rules: RuleView[]
  clauses: Clause[]
  editable: boolean
  findings: Finding[]
  findingsState: 'loading' | 'ok' | 'failed'
  notAnalyzed: { fact_id: string; fact_name: string }[]
}>()
const emit = defineEmits<{ updated: [ruleSet: RuleSet]; 'open-clause': [clauseId: string]; 'retry-findings': []; stale: [message: string] }>()

const KIND_LABEL = { gap: 'Gap', overlap: 'Overlap' } as const
const findingsOf = (ruleId: string) => props.findingsState !== 'ok' ? [] : props.findings.filter((f) => f.rules.some((r) => r.id === ruleId))
const shownFinding = ref<string>()
watch(() => props.findings, () => (shownFinding.value = undefined))
const shown = computed(() => props.findingsState !== 'ok' ? undefined : props.findings.find((f) => f.finding_id === shownFinding.value))
const toggleFinding = (id: string) => (shownFinding.value = shownFinding.value === id ? undefined : id)
const intervalText = (f: Finding) => {
  const i = f.interval
  const lo = i.lower ?? '-∞'
  const hi = i.upper ?? '∞'
  return `${i.lower_closed ? '[' : '('}${lo}, ${hi}${i.upper_closed ? ']' : ')'}${f.unit ? ` ${f.unit}` : ''}`
}
const findingsCount = computed(() => props.findings.length)

const OUTCOMES: { value: Outcome; label: string }[] = [
  { value: 'replace', label: 'Replace' },
  { value: 'repair', label: 'Repair' },
  { value: 'reject', label: 'Reject' },
  { value: 'escalate', label: 'Escalate' },
]
const outcomeLabel = (o: Outcome) => OUTCOMES.find((x) => x.value === o)?.label ?? o

const clauseOptions = computed(() => props.clauses.map((c) => ({ id: c.id, label: clauseLabel(c.label, c.text) })))

const open = ref(false)
const editingId = ref<string | null>(null)
let editingHash = ''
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
const attempt = useAttempt()

function startCreate() {
  editingId.value = null
  group.value = 'and'
  terms.value = [newTerm(conditionFacts(props.facts)[0]?.id)]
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
  editingHash = r.content_hash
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
  attempt.clear()
}
function close() {
  if (!saving.value) open.value = false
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
  const key = attempt.keyFor(sig)
  saving.value = true
  conditionError.value = clauseError.value = saveError.value = undefined
  const id = editingId.value
  const res = id === null ? await createRule(props.uploadId, body, key) : await updateRule(props.uploadId, id, body, editingHash, key)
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
  const res = await deleteRule(props.uploadId, r.id, r.content_hash, deleteKey)
  if (!res.ok && isStale(res.error)) {
    target.value = null
    emit('stale', res.error.message)
    return
  }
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
</script>

<template>
  <section class="rules" aria-label="Rules">
    <header class="head">
      <h3>Rules</h3>
      <span v-if="findingsState === 'ok' && findingsCount" class="findings-count">{{ findingsCount }} range {{ findingsCount === 1 ? 'finding' : 'findings' }}</span>
      <Button v-if="editable && rules.length" label="Add rule" size="small" @click="startCreate" />
    </header>
    <Banner v-if="findingsState === 'failed'" variant="warning" message="Range findings could not be checked." :action="{ label: 'Retry' }" @action="emit('retry-findings')" />
    <Banner
      v-else-if="findingsState === 'ok' && notAnalyzed.length"
      variant="info"
      :message="`Range findings may be incomplete for ${notAnalyzed.map((f) => f.fact_name).join(', ')}: a rule on ${notAnalyzed.length === 1 ? 'it' : 'them'} could not be analysed, so a gap there would not be reported.`"
    />

    <Banner v-if="editNotice" variant="warning" :message="editNotice" />
    <form v-if="open" class="panel" novalidate @submit.prevent="save">
      <ConditionBuilder v-model:group="group" :facts="facts" :terms="terms" :error="conditionError" />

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
          <td class="summary" :title="r.summary">
            {{ r.summary }}
            <button v-for="f in findingsOf(r.id)" :key="f.finding_id" type="button" :class="['chip', `chip-${f.kind}`]" :aria-label="`${KIND_LABEL[f.kind]} in ${f.fact_name} ${intervalText(f)}`" :aria-expanded="shownFinding === f.finding_id" @click="toggleFinding(f.finding_id)">{{ KIND_LABEL[f.kind] }}</button>
          </td>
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

    <div v-if="shown" class="finding" role="status" aria-label="Range finding">
      <strong>{{ KIND_LABEL[shown.kind] }}</strong> in <strong>{{ shown.fact_name }}</strong>
      <span class="mono"> {{ intervalText(shown) }}</span>
      <p class="muted">
        {{ shown.kind === 'gap' ? 'No rule with the same other conditions covers this part. Rules compared:' : 'More than one rule covers this part:' }}
      </p>
      <ul>
        <li v-for="r in shown.rules" :key="r.id">{{ r.summary }}</li>
      </ul>
    </div>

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
.findings-count {
  margin-left: auto;
  margin-right: var(--p-graphite-spacing-2);
  color: var(--p-graphite-warning);
  font-weight: 600;
}
.chip {
  margin-left: var(--p-graphite-spacing-2);
  padding: 0 var(--p-graphite-spacing-2);
  border: 1px solid var(--p-graphite-warning);
  border-radius: var(--p-graphite-radii-sm);
  background: var(--p-graphite-warning-tint);
  color: var(--p-graphite-warning);
  font: inherit;
  cursor: pointer;
}
.finding {
  padding: var(--p-graphite-spacing-3);
  border: 1px solid var(--p-graphite-warning);
  border-radius: var(--p-graphite-radii-md);
}
.finding p,
.finding ul {
  margin: var(--p-graphite-spacing-1) 0;
}
.muted {
  color: var(--p-graphite-muted);
}
.mono {
  font-family: var(--p-graphite-typography-mono-font-family, ui-monospace, monospace);
}
</style>

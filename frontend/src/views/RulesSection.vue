<script setup lang="ts">
import Button from 'primevue/button'
import { computed, ref, watch } from 'vue'

import {
  acknowledgeFinding,
  deleteRule,
  newIdempotencyKey,
  type Clause,
  type FactView,
  type Finding,
  type FindingsResult,
  type Outcome,
  type RuleSet,
  type RuleView,
} from '@/api/policies'
import Banner from '@/components/Banner.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import EmptyState from '@/components/EmptyState.vue'

import { isStale } from './editorSave'
import FlagChip from './FlagChip.vue'
import RuleForm from './RuleForm.vue'
import { fromCondition } from './ruleDraft'

const props = defineProps<{
  uploadId: string
  facts: FactView[]
  rules: RuleView[]
  clauses: Clause[]
  editable: boolean
  findings: Finding[]
  findingsState: 'loading' | 'ok' | 'failed'
  openFindings?: number
  notAnalyzed: { fact_id: string; fact_name: string }[]
}>()
const emit = defineEmits<{ updated: [ruleSet: RuleSet]; 'open-clause': [clauseId: string]; 'retry-findings': []; stale: [message: string]; 'findings-updated': [result: FindingsResult] }>()

const KIND_LABEL = { gap: 'Gap', overlap: 'Overlap' } as const
const findingsOf = (ruleId: string) => props.findingsState !== 'ok' ? [] : props.findings.filter((f) => f.rules.some((r) => r.id === ruleId))
const shownFinding = ref<string>()
watch(() => props.findings, () => (shownFinding.value = undefined))
const shown = computed(() => props.findingsState !== 'ok' ? undefined : props.findings.find((f) => f.finding_id === shownFinding.value))
const toggleFinding = (id: string) => {
  ackError.value = undefined
  shownFinding.value = shownFinding.value === id ? undefined : id
}
const intervalText = (f: Finding) => {
  const i = f.interval
  const lo = i.lower ?? '-∞'
  const hi = i.upper ?? '∞'
  return `${i.lower_closed ? '[' : '('}${lo}, ${hi}${i.upper_closed ? ']' : ')'}${f.unit ? ` ${f.unit}` : ''}`
}
const findingsCount = computed(() => props.openFindings ?? 0)
const ackError = ref<string>()
const acking = ref(false)
let ackKey = ''
let ackFor = ''
async function acknowledge(f: Finding) {
  if (acking.value) return
  if (ackFor !== f.finding_id) {
    ackKey = newIdempotencyKey()
    ackFor = f.finding_id
  }
  acking.value = true
  ackError.value = undefined
  const res = await acknowledgeFinding(props.uploadId, f.finding_id, ackKey)
  acking.value = false
  if (res.ok) {
    ackFor = ''
    emit('findings-updated', res.result)
  } else {
    if (res.error.code === 'Validation') ackFor = ''
    ackError.value = res.error.message
  }
}

const OUTCOMES: { value: Outcome; label: string }[] = [
  { value: 'replace', label: 'Replace' },
  { value: 'repair', label: 'Repair' },
  { value: 'reject', label: 'Reject' },
  { value: 'escalate', label: 'Escalate' },
]
const outcomeLabel = (o: Outcome) => OUTCOMES.find((x) => x.value === o)?.label ?? o

const open = ref(false)
const editing = ref<RuleView>()
const editNotice = ref<string>()

function startCreate() {
  editing.value = undefined
  editNotice.value = undefined
  open.value = true
}
function startEdit(r: RuleView) {
  if (!fromCondition(r.condition)) {
    editNotice.value = 'This rule uses a condition shape the editor cannot show.'
    return
  }
  editNotice.value = undefined
  editing.value = r
  open.value = true
}
function saved(next: RuleSet) {
  open.value = false
  emit('updated', next)
}
function staleSave(message: string) {
  open.value = false
  emit('stale', message)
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
    <RuleForm
      v-if="open"
      :key="editing?.id ?? 'new'"
      :upload-id="uploadId"
      :facts="facts"
      :clauses="clauses"
      :rule="editing"
      @saved="saved"
      @stale="staleSave"
      @cancel="open = false"
    />

    <EmptyState v-if="!rules.length && !open" title="No rules yet." :action="editable ? { label: 'Add rule' } : undefined" @action="startCreate" />
    <table v-if="rules.length" class="table">
      <thead>
        <tr><th>Condition</th><th>Outcome</th><th class="num">Priority</th><th>Clause</th><th /></tr>
      </thead>
      <tbody>
        <tr v-for="r in rules" :key="r.id">
          <td class="summary" :title="r.summary">
            {{ r.summary }}
            <FlagChip v-for="fl in r.flags" :key="fl.id" :resolved="fl.resolved" class="flag" :title="fl.note" />
            <button v-for="f in findingsOf(r.id)" :key="f.finding_id" type="button" :class="['chip', `chip-${f.kind}`, { 'chip-done': f.acknowledged }]" :aria-label="`${KIND_LABEL[f.kind]} in ${f.fact_name} ${intervalText(f)}${f.acknowledged ? ', resolved' : ''}`" :aria-expanded="shownFinding === f.finding_id" @click="toggleFinding(f.finding_id)">{{ f.acknowledged ? 'Resolved' : KIND_LABEL[f.kind] }}</button>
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
      <Button v-if="editable && !shown.acknowledged" label="Mark resolved" size="small" severity="secondary" :disabled="acking" :aria-busy="acking" @click="acknowledge(shown)" />
      <Banner v-if="ackError" variant="danger" :message="ackError" :action="{ label: 'Retry' }" @action="acknowledge(shown)" />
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
.chip-done {
  border-color: var(--p-graphite-success);
  background: transparent;
  color: var(--p-graphite-success);
}
.flag {
  margin-left: var(--p-graphite-spacing-2);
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

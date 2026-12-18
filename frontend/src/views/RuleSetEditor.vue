<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'

import { getApprovalCheck, getRangeFindings, getRuleSet, type ApprovalCheck, type Clause, type Finding, type FindingsResult, type FlagState, type RuleSet } from '@/api/policies'
import Banner from '@/components/Banner.vue'

import FactsSection from './FactsSection.vue'
import QuestionsSection from './QuestionsSection.vue'
import ReviewView from './ReviewView.vue'
import RulesSection from './RulesSection.vue'

const props = defineProps<{ uploadId: string; clauses: Clause[] }>()
const emit = defineEmits<{ changed: []; 'open-clause': [clauseId: string]; approved: [] }>()

const ruleSet = ref<RuleSet>()
const loading = ref(true)
const loadError = ref<string>()
const tab = ref<'rules' | 'questions' | 'review'>('rules')

const findings = ref<Finding[]>([])
const notAnalyzed = ref<FindingsResult['not_fully_analyzed']>([])
const flags = ref<FlagState>()
const staleNotice = ref<string>()
const findingsState = ref<'loading' | 'ok' | 'failed'>('loading')
let findingsSeq = 0
/** Recomputed by the backend after every load and save; a failed check is never shown as "no findings". */
async function loadFindings() {
  const seq = ++findingsSeq
  if (findingsState.value !== 'ok') findingsState.value = 'loading'
  const res = await getRangeFindings(props.uploadId)
  if (seq !== findingsSeq) return
  if (res.ok) {
    findings.value = res.result.findings
    notAnalyzed.value = res.result.not_fully_analyzed
    flags.value = res.result.flags
    findingsState.value = 'ok'
  } else findingsState.value = 'failed'
}

const approval = ref<ApprovalCheck>()
const approvalState = ref<'loading' | 'ok' | 'failed'>('loading')
let approvalSeq = 0
/** The backend's one approval check; a failed call never reads as "Ready to approve." */
async function loadApproval() {
  const seq = ++approvalSeq
  if (approvalState.value !== 'ok') approvalState.value = 'loading'
  const res = await getApprovalCheck(props.uploadId)
  if (seq !== approvalSeq) return
  if (res.ok) {
    approval.value = res.result
    approvalState.value = 'ok'
  } else {
    approval.value = undefined
    approvalState.value = 'failed'
  }
}

/** Findings and the approval check both depend on every edit, mark, flag and acknowledgement. */
function refresh() {
  void loadFindings()
  void loadApproval()
}

async function load() {
  loading.value = true
  loadError.value = undefined
  const res = await getRuleSet(props.uploadId)
  if (res.ok) {
    ruleSet.value = res.result
    refresh()
  }
  else loadError.value = res.error.message
  loading.value = false
}
onMounted(load)

/** While the drafting agent runs, look again every few seconds; reload once when it ends. */
const POLL_MS = 4000
const timer = setInterval(async () => {
  if (ruleSet.value?.draft?.status !== 'running') return
  const res = await getRuleSet(props.uploadId)
  if (res.ok && res.result.draft?.status !== 'running') await reload()
}, POLL_MS)
onBeforeUnmount(() => clearInterval(timer))
async function reload() {
  await load()
  emit('changed')
}

/** Another tab or admin saved first: show why nothing was saved and reload what is current. */
async function stale(message: string) {
  staleNotice.value = message
  const res = await getRuleSet(props.uploadId)
  if (res.ok) {
    ruleSet.value = res.result
    refresh()
  }
}

/** An acknowledgement answers with the fresh findings and flag state: no second call needed. */
function findingsUpdated(result: FindingsResult) {
  findingsSeq++
  findings.value = result.findings
  notAnalyzed.value = result.not_fully_analyzed
  flags.value = result.flags
  findingsState.value = 'ok'
  void loadApproval()
}

/** Guidance changes leave the Rule Set alone but still belong in a refreshed check. */
function changed() {
  void loadApproval()
  emit('changed')
}

function updated(next: RuleSet) {
  staleNotice.value = undefined
  ruleSet.value = next
  refresh()
  emit('changed')
}
</script>

<template>
  <div class="editor">
    <p v-if="loading" class="muted" role="status">Loading...</p>
    <Banner v-else-if="loadError" variant="danger" :message="loadError" :action="{ label: 'Retry' }" @action="load" />
    <template v-else-if="ruleSet">
      <div class="tabs" role="tablist" aria-label="Rule set">
        <button type="button" role="tab" :class="['tab', { 'tab-active': tab === 'rules' }]" :aria-selected="tab === 'rules'" @click="tab = 'rules'">Rules</button>
        <button type="button" role="tab" :class="['tab', { 'tab-active': tab === 'questions' }]" :aria-selected="tab === 'questions'" @click="tab = 'questions'">Questions</button>
        <button type="button" role="tab" :class="['tab', { 'tab-active': tab === 'review' }]" :aria-selected="tab === 'review'" @click="tab = 'review'">Review</button>
      </div>
      <Banner v-if="ruleSet.draft?.status === 'running'" variant="info" message="Drafting is running. New items appear when it finishes." />
      <Banner v-else-if="ruleSet.draft?.status === 'failed'" variant="info" message="Drafting failed. Write the rules by hand." />
      <Banner v-if="!ruleSet.editable" variant="info" message="Only a draft or a version in review can be edited." />
      <Banner v-if="staleNotice" variant="warning" :message="`${staleNotice} Your change was not saved; the list now shows the latest.`" />
      <div v-show="tab === 'rules'" class="stack" role="tabpanel">
        <FactsSection :upload-id="uploadId" :facts="ruleSet.facts" :editable="ruleSet.editable" @updated="updated" @stale="stale" />
        <RulesSection
          :upload-id="uploadId"
          :facts="ruleSet.facts"
          :rules="ruleSet.rules"
          :findings="findings"
          :findings-state="findingsState"
          :not-analyzed="notAnalyzed"
          @stale="stale"
          @retry-findings="loadFindings"
          @findings-updated="findingsUpdated"
          :open-findings="flags?.findings.length"
          :clauses="clauses"
          :editable="ruleSet.editable"
          @updated="updated"
          @open-clause="emit('open-clause', $event)"
        />
      </div>
      <div v-show="tab === 'questions'" role="tabpanel">
        <QuestionsSection
          :upload-id="uploadId"
          :facts="ruleSet.facts"
          :questions="ruleSet.questions"
          :clauses="clauses"
          :editable="ruleSet.editable"
          @updated="updated"
          @stale="stale"
          @open-clause="emit('open-clause', $event)"
        />
      </div>
      <div v-show="tab === 'review'" role="tabpanel">
        <ReviewView
          :upload-id="uploadId"
          :rule-set="ruleSet"
          :clauses="clauses"
          :flags="flags"
          :findings-state="findingsState"
          :approval-state="approvalState"
          :approval="approval"
          @updated="updated"
          @stale="stale"
          @retry-findings="loadFindings"
          @retry-approval="loadApproval"
          @show-rules="tab = 'rules'"
          @approved="emit('approved')"
          @refresh="reload"
          @changed="changed"
        />
      </div>
    </template>
  </div>
</template>

<style scoped>
.editor {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-3);
  padding: var(--p-graphite-spacing-3);
  min-width: 0;
}
.stack {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-4);
}
.tabs {
  display: flex;
  gap: var(--p-graphite-spacing-4);
  border-bottom: 1px solid var(--p-graphite-border);
}
.tab {
  padding: var(--p-graphite-spacing-2) 0;
  background: none;
  border: 0;
  border-bottom: 2px solid transparent;
  margin-bottom: -1px;
  color: var(--p-graphite-muted);
  font: inherit;
  cursor: pointer;
}
.tab-active {
  color: var(--p-graphite-text);
  border-bottom-color: var(--p-graphite-accent);
}
.muted {
  color: var(--p-graphite-muted);
}
</style>

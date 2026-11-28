<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { getRangeFindings, getRuleSet, type Clause, type Finding, type FindingsResult, type FlagState, type RuleSet } from '@/api/policies'
import Banner from '@/components/Banner.vue'

import FactsSection from './FactsSection.vue'
import QuestionsSection from './QuestionsSection.vue'
import ReviewView from './ReviewView.vue'
import RulesSection from './RulesSection.vue'

const props = defineProps<{ uploadId: string; clauses: Clause[] }>()
const emit = defineEmits<{ changed: []; 'open-clause': [clauseId: string] }>()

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

async function load() {
  loading.value = true
  loadError.value = undefined
  const res = await getRuleSet(props.uploadId)
  if (res.ok) {
    ruleSet.value = res.result
    void loadFindings()
  }
  else loadError.value = res.error.message
  loading.value = false
}
onMounted(load)

/** Another tab or admin saved first: show why nothing was saved and reload what is current. */
async function stale(message: string) {
  staleNotice.value = message
  const res = await getRuleSet(props.uploadId)
  if (res.ok) {
    ruleSet.value = res.result
    void loadFindings()
  }
}

/** An acknowledgement answers with the fresh findings and flag state: no second call needed. */
function findingsUpdated(result: FindingsResult) {
  findingsSeq++
  findings.value = result.findings
  notAnalyzed.value = result.not_fully_analyzed
  flags.value = result.flags
  findingsState.value = 'ok'
}

function updated(next: RuleSet) {
  staleNotice.value = undefined
  ruleSet.value = next
  void loadFindings()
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
          @updated="updated"
          @stale="stale"
          @retry-findings="loadFindings"
          @changed="emit('changed')"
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

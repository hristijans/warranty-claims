<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { getRangeFindings, getRuleSet, type Clause, type Finding, type RuleSet } from '@/api/policies'
import Banner from '@/components/Banner.vue'

import FactsSection from './FactsSection.vue'
import QuestionsSection from './QuestionsSection.vue'
import RulesSection from './RulesSection.vue'

const props = defineProps<{ uploadId: string; clauses: Clause[] }>()
const emit = defineEmits<{ changed: []; 'open-clause': [clauseId: string] }>()

const ruleSet = ref<RuleSet>()
const loading = ref(true)
const loadError = ref<string>()
const tab = ref<'rules' | 'questions'>('rules')

const findings = ref<Finding[]>([])
const findingsState = ref<'loading' | 'ok' | 'failed'>('loading')
let findingsSeq = 0
/** Recomputed by the backend after every load and save; a failed check is never shown as "no findings". */
async function loadFindings() {
  const seq = ++findingsSeq
  findingsState.value = 'loading'
  const res = await getRangeFindings(props.uploadId)
  if (seq !== findingsSeq) return
  if (res.ok) {
    findings.value = res.result.findings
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

function updated(next: RuleSet) {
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
      </div>
      <Banner v-if="!ruleSet.editable" variant="info" message="Only a draft can be edited." />
      <div v-show="tab === 'rules'" class="stack" role="tabpanel">
        <FactsSection :upload-id="uploadId" :facts="ruleSet.facts" :editable="ruleSet.editable" @updated="updated" />
        <RulesSection
          :upload-id="uploadId"
          :facts="ruleSet.facts"
          :rules="ruleSet.rules"
          :findings="findings"
          :findings-state="findingsState"
          @retry-findings="loadFindings"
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
          @open-clause="emit('open-clause', $event)"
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

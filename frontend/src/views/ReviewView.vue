<script setup lang="ts">
import { ref } from 'vue'

import { type Clause, type FlagState, type RuleSet } from '@/api/policies'
import Banner from '@/components/Banner.vue'
import EmptyState from '@/components/EmptyState.vue'

import GuidanceRow from './GuidanceRow.vue'
import ReviewRow from './ReviewRow.vue'

defineProps<{
  uploadId: string
  ruleSet: RuleSet
  clauses: Clause[]
  flags?: FlagState
  findingsState: 'loading' | 'ok' | 'failed'
}>()
const inflight = ref(0)
const busy = (on: boolean) => (inflight.value += on ? 1 : -1)
const emit = defineEmits<{ updated: [ruleSet: RuleSet]; stale: [message: string]; changed: []; 'retry-findings': [] }>()
</script>

<template>
  <section class="review" aria-label="Review">
    <header class="head">
      <h3>Review</h3>
      <span class="count" role="status">
        {{ ruleSet.review.reviewed }} of {{ ruleSet.review.total }} reviewed
        <template v-if="findingsState === 'ok' && flags">
          <span v-if="flags.ambiguities.length" class="warn"> · {{ flags.ambiguities.length }} {{ flags.ambiguities.length === 1 ? 'ambiguity' : 'ambiguities' }} unresolved</span>
          <span v-if="flags.findings.length" class="warn"> · {{ flags.findings.length }} range {{ flags.findings.length === 1 ? 'finding' : 'findings' }}</span>
        </template>
      </span>
    </header>
    <Banner v-if="findingsState === 'failed'" variant="warning" message="Range findings could not be checked." :action="{ label: 'Retry' }" @action="emit('retry-findings')" />
    <EmptyState v-if="!ruleSet.rules.length && !ruleSet.questions.length && !clauses.some((c) => c.guidance)" title="No rules yet." />
    <ReviewRow
      v-for="r in ruleSet.rules"
      :key="r.id"
      :upload-id="uploadId"
      kind="rule"
      :item="r"
      :facts="ruleSet.facts"
      :questions="ruleSet.questions"
      :clauses="clauses"
      :editable="ruleSet.editable"
      :locked="inflight > 0"
      @busy="busy"
      @updated="emit('updated', $event)"
      @stale="emit('stale', $event)"
    />
    <ReviewRow
      v-for="q in ruleSet.questions"
      :key="q.id"
      :upload-id="uploadId"
      kind="question"
      :item="q"
      :facts="ruleSet.facts"
      :questions="ruleSet.questions"
      :clauses="clauses"
      :editable="ruleSet.editable"
      :locked="inflight > 0"
      @busy="busy"
      @updated="emit('updated', $event)"
      @stale="emit('stale', $event)"
    />
    <GuidanceRow
      v-for="c in clauses.filter((x) => x.guidance)"
      :key="`g-${c.id}`"
      :upload-id="uploadId"
      :clause="c"
      :editable="ruleSet.editable"
      @removed="emit('changed')"
    />
  </section>
</template>

<style scoped>
.review {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-3);
}
.head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
h3 {
  margin: 0;
}
.warn {
  color: var(--p-graphite-warning);
  font-weight: 600;
}
.count {
  color: var(--p-graphite-muted);
}
</style>

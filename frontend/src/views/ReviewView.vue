<script setup lang="ts">
import Button from 'primevue/button'
import { computed, nextTick, ref } from 'vue'

import { draftAgain, newIdempotencyKey, type ApprovalCheck, type ApprovalGate, type Clause, type FlagState, type RuleSet } from '@/api/policies'
import Banner from '@/components/Banner.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import EmptyState from '@/components/EmptyState.vue'

import ApprovalGates from './ApprovalGates.vue'
import GuidanceRow from './GuidanceRow.vue'
import ReviewRow from './ReviewRow.vue'

const props = defineProps<{
  uploadId: string
  ruleSet: RuleSet
  clauses: Clause[]
  flags?: FlagState
  findingsState: 'loading' | 'ok' | 'failed'
  approvalState: 'loading' | 'ok' | 'failed'
  approval?: ApprovalCheck
}>()
const inflight = ref(0)
const busy = (on: boolean) => (inflight.value += on ? 1 : -1)
const emit = defineEmits<{ updated: [ruleSet: RuleSet]; stale: [message: string]; changed: []; 'retry-findings': []; 'retry-approval': []; 'show-rules': []; approved: []; refresh: [] }>()

const asking = ref(false)
const failure = ref<string>()
let key = ''
const canRedraft = computed(() => props.ruleSet.editable && !!props.ruleSet.draft && props.ruleSet.draft.status !== 'running')
const modeCaption = computed(() => {
  const draft = props.ruleSet.draft
  if (!draft?.mode) return ''
  return `Drafted in ${draft.mode === 'rag' ? 'retrieval' : 'full-policy'} mode`
})

function askDraftAgain() {
  failure.value = undefined
  key = newIdempotencyKey()
  asking.value = true
}
async function confirmDraftAgain() {
  const res = await draftAgain(props.uploadId, key)
  if (!res.ok) {
    failure.value = res.error.message
    throw new Error(res.error.message)
  }
  asking.value = false
  emit('updated', res.result)
}

/** Send the Admin to the first item a gate names: a row here, or the Rules tab for facts and findings. */
async function goto(gate: ApprovalGate) {
  const first = gate.ids[0]
  if (gate.target === 'fact' || gate.target === 'finding') return emit('show-rules')
  if (gate.target !== 'rule' && gate.target !== 'question') return
  await nextTick()
  const row = document.getElementById(`review-item-${first}`)
  row?.scrollIntoView({ block: 'center' })
  row?.querySelector<HTMLElement>('input, button')?.focus()
}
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
    <div v-if="modeCaption || canRedraft" class="draft">
      <span v-if="modeCaption" class="caption">{{ modeCaption }}</span>
      <Button v-if="canRedraft" label="Draft again" severity="secondary" size="small" @click="askDraftAgain" />
    </div>
    <ConfirmDialog
      v-model:open="asking"
      title="Draft again?"
      :message="`Unreviewed AI-drafted items may be replaced. Reviewed items and items you wrote are kept.${failure ? ` ${failure}` : ''}`"
      action-label="Draft again"
      :action="confirmDraftAgain"
    />
    <ApprovalGates v-if="ruleSet.editable" :upload-id="uploadId" :state="approvalState" :check="approval" @retry="emit('retry-approval')" @goto="goto" @approved="emit('approved')" @refresh="emit('refresh')" />
    <Banner v-if="findingsState === 'failed'" variant="warning" message="Range findings could not be checked." :action="{ label: 'Retry' }" @action="emit('retry-findings')" />
    <EmptyState v-if="!ruleSet.rules.length && !ruleSet.questions.length && !clauses.some((c) => c.guidance)" title="No rules yet." />
    <div v-for="r in ruleSet.rules" :id="`review-item-${r.id}`" :key="r.id">
      <ReviewRow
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
    </div>
    <div v-for="q in ruleSet.questions" :id="`review-item-${q.id}`" :key="q.id">
      <ReviewRow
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
    </div>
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
.draft {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--p-graphite-spacing-3);
}
.caption {
  color: var(--p-graphite-muted);
}
</style>

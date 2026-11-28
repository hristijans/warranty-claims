<script setup lang="ts">
import Button from 'primevue/button'
import Checkbox from 'primevue/checkbox'
import { computed, ref } from 'vue'

import {
  clearReviewed,
  markReviewed,
  newIdempotencyKey,
  type Clause,
  type FactView,
  type QuestionView,
  type RuleSet,
  type RuleView,
} from '@/api/policies'
import Banner from '@/components/Banner.vue'

import { isStale } from './editorSave'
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
const retry = () => toggle(pendingTarget)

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
          <span v-if="item.reviewed" class="mark mark-ok">Reviewed</span>
          <span v-else-if="item.edited" class="mark mark-edited">Edited</span>
          <span v-if="editable && !canEdit" class="muted">The editor cannot show this condition.</span>
          <Button v-if="editable && canEdit" label="Edit" text size="small" :aria-label="`Edit ${kind} ${item.id}`" @click="editing = true" />
        </div>
        <Banner v-if="error" variant="danger" :message="error" :action="{ label: 'Retry' }" @action="retry" />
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

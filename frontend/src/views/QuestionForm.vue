<script setup lang="ts">
import Button from 'primevue/button'
import Checkbox from 'primevue/checkbox'
import InputText from 'primevue/inputtext'
import Select from 'primevue/select'
import { computed, ref } from 'vue'

import {
  createQuestion,
  updateQuestion,
  type Clause,
  type FactView,
  type QuestionView,
  type RuleSet,
} from '@/api/policies'
import Banner from '@/components/Banner.vue'

import ConditionBuilder from './ConditionBuilder.vue'
import { fieldErrors, isStale, useAttempt } from './editorSave'
import QuestionPreview from './QuestionPreview.vue'
import { ANSWER_LABEL, ANSWER_OF, clauseLabel, conditionFacts, fromCondition, newTerm, toCondition, type Group, type TermDraft } from './ruleDraft'

/** Creates a Question, or edits `question`. The one question form: Questions tab and Review rows share it. */
const props = defineProps<{
  uploadId: string
  facts: FactView[]
  questions: QuestionView[]
  clauses: Clause[]
  question?: QuestionView
}>()
const emit = defineEmits<{ saved: [ruleSet: RuleSet]; stale: [message: string]; cancel: [] }>()

const MAX_TEXT = 300
const clauseOptions = computed(() => props.clauses.map((c) => ({ id: c.id, label: clauseLabel(c.label, c.text) })))
const askedIds = computed(() => new Set(props.questions.map((q) => q.fact_id)))
const askable = computed(() => props.facts.filter((f) => !askedIds.value.has(f.id)))

const q = props.question
const parsedTrigger = q?.trigger ? fromCondition(q.trigger) : null
const editingHash = q?.content_hash ?? ''
const text = ref(q?.text ?? '')
const factId = ref<string | undefined>(q?.fact_id)
const clauseId = ref<string | undefined>(q?.clause?.id)
const withTrigger = ref(!!parsedTrigger)
const group = ref<Group>(parsedTrigger?.group ?? 'and')
const terms = ref<TermDraft[]>(parsedTrigger?.terms ?? [])
const saving = ref(false)
const errors = ref<Record<string, string>>({})
const saveError = ref<string>()
const notice = ref<string | undefined>(q?.trigger && !parsedTrigger ? 'The trigger shape cannot be shown here; saving removes it.' : undefined)
const attempt = useAttempt()

const fact = computed(() => props.facts.find((f) => f.id === factId.value))
const answerType = computed(() => (fact.value ? ANSWER_OF[fact.value.type] : ''))
const rangeText = computed(() => {
  const r = fact.value?.valid_range
  return r ? `${r.lower_closed ? '[' : '('}${r.lower}, ${r.upper}${r.upper_closed ? ']' : ')'}` : ''
})

function onTrigger(on: boolean | undefined) {
  withTrigger.value = !!on
  if (on && !terms.value.length) {
    const first = conditionFacts(props.facts).find((f) => f.id !== factId.value)
    terms.value = [newTerm(first?.id)]
  }
}

async function save() {
  if (saving.value) return
  const trigger = withTrigger.value ? toCondition(group.value, terms.value, props.facts) : null
  const edit = { text: text.value, trigger, clause_id: clauseId.value ?? '' }
  const key = attempt.keyFor(JSON.stringify([q?.id ?? null, factId.value, edit]))
  saving.value = true
  errors.value = {}
  saveError.value = undefined
  const res = q
    ? await updateQuestion(props.uploadId, q.id, edit, editingHash, key)
    : await createQuestion(props.uploadId, { ...edit, fact_id: factId.value ?? '' }, key)
  saving.value = false
  if (res.ok) {
    attempt.clear()
    emit('saved', res.result)
    return
  }
  if (isStale(res.error)) {
    attempt.clear()
    emit('stale', res.error.message)
  } else if (res.error.code === 'Validation') {
    attempt.clear()
    errors.value = fieldErrors(res.error, ['text', 'fact_id', 'clause_id', 'trigger'])
    if (!Object.keys(errors.value).length) saveError.value = res.error.message
  } else saveError.value = res.error.message
}
</script>

<template>
  <form class="panel" novalidate @submit.prevent="save">
    <Banner v-if="notice" variant="warning" :message="notice" />
    <label class="field">
      <span>Question text</span>
      <InputText v-model="text" name="text" aria-label="Question text" :maxlength="MAX_TEXT" :invalid="!!errors.text" />
      <small class="muted">{{ text.trim().length }} / {{ MAX_TEXT }}</small>
      <small v-if="errors.text" class="error" role="alert">{{ errors.text }}</small>
    </label>
    <label class="field">
      <span>Fact</span>
      <span v-if="q" class="static">{{ fact?.name }}</span>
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
      <Button type="button" label="Cancel" severity="secondary" :disabled="saving" @click="emit('cancel')" />
      <Button type="submit" :label="saving ? 'Saving...' : 'Save question'" :disabled="saving" :aria-busy="saving" />
    </div>
  </form>
</template>

<style scoped>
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
.muted {
  color: var(--p-graphite-muted);
}
.mono {
  font-family: var(--p-graphite-typography-mono-font-family, ui-monospace, monospace);
}
</style>

<script setup lang="ts">
import Button from 'primevue/button'
import InputText from 'primevue/inputtext'
import Select from 'primevue/select'
import { computed, ref } from 'vue'

import {
  createRule,
  fieldMessage,
  updateRule,
  type Clause,
  type FactView,
  type Outcome,
  type RuleInput,
  type RuleSet,
  type RuleView,
} from '@/api/policies'
import Banner from '@/components/Banner.vue'

import ConditionBuilder from './ConditionBuilder.vue'
import { isStale, useAttempt } from './editorSave'
import { clauseLabel, conditionFacts, fromCondition, newTerm, toCondition, type Group, type TermDraft } from './ruleDraft'

/** Creates a Rule, or edits `rule`. The one rule form: the Rules tab and the Review rows both use it. */
const props = defineProps<{ uploadId: string; facts: FactView[]; clauses: Clause[]; rule?: RuleView }>()
const emit = defineEmits<{ saved: [ruleSet: RuleSet]; stale: [message: string]; cancel: [] }>()

const OUTCOMES: { value: Outcome; label: string }[] = [
  { value: 'replace', label: 'Replace' },
  { value: 'repair', label: 'Repair' },
  { value: 'reject', label: 'Reject' },
  { value: 'escalate', label: 'Escalate' },
]
const clauseOptions = computed(() => props.clauses.map((c) => ({ id: c.id, label: clauseLabel(c.label, c.text) })))

const parsed = props.rule ? fromCondition(props.rule.condition) : null
const editingHash = props.rule?.content_hash ?? ''
const group = ref<Group>(parsed?.group ?? 'and')
const terms = ref<TermDraft[]>(parsed?.terms ?? [newTerm(conditionFacts(props.facts)[0]?.id)])
const outcome = ref<Outcome>(props.rule?.outcome ?? 'reject')
const priority = ref(String(props.rule?.priority ?? 0))
const clauseId = ref<string | undefined>(props.rule?.clause?.id)
const saving = ref(false)
const conditionError = ref<string>()
const clauseError = ref<string>()
const saveError = ref<string>()
const priorityError = ref<string>()
const attempt = useAttempt()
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
  const key = attempt.keyFor(JSON.stringify([props.rule?.id ?? null, body]))
  saving.value = true
  conditionError.value = clauseError.value = saveError.value = undefined
  const res = props.rule
    ? await updateRule(props.uploadId, props.rule.id, body, editingHash, key)
    : await createRule(props.uploadId, body, key)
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
    clauseError.value = fieldMessage(res.error, 'clause_id')
    const d = res.error.details
    const cond = Array.isArray(d) ? d.find((f) => f.field?.startsWith('condition')) : undefined
    conditionError.value = cond?.message
    if (!clauseError.value && !conditionError.value) saveError.value = res.error.message
  } else saveError.value = res.error.message
}
</script>

<template>
  <form class="panel" novalidate @submit.prevent="save">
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
      <Button type="button" label="Cancel" severity="secondary" :disabled="saving" @click="emit('cancel')" />
      <Button type="submit" :label="saving ? 'Saving...' : 'Save rule'" :disabled="saving" :aria-busy="saving" />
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
.line {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: var(--p-graphite-spacing-2);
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
.error {
  color: var(--p-graphite-danger);
}
.actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--p-graphite-spacing-2);
}
.mono {
  font-family: var(--p-graphite-typography-mono-font-family, ui-monospace, monospace);
}
</style>

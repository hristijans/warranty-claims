<script setup lang="ts">
import Button from 'primevue/button'
import Checkbox from 'primevue/checkbox'
import InputText from 'primevue/inputtext'
import Select from 'primevue/select'
import { computed } from 'vue'

import type { FactView } from '@/api/policies'
import OptionChips from '@/components/OptionChips.vue'

import { OPS, conditionFacts, newTerm, resetTerm, type BoundMode, type Group, type TermDraft } from './ruleDraft'

/** One group (all of / any of) of terms; used for a Rule's condition and a Question's trigger. */
const props = defineProps<{
  facts: FactView[]
  terms: TermDraft[]
  group: Group
  /** A fact that may not be offered (a Question's own fact). */
  excludeFactId?: string
  error?: string
}>()
const emit = defineEmits<{ 'update:group': [group: Group] }>()

const BOUND_MODES: { value: BoundMode; label: string }[] = [
  { value: 'closed', label: 'closed' },
  { value: 'open', label: 'open' },
  { value: 'unbounded', label: 'unbounded' },
]
const usable = computed(() => conditionFacts(props.facts).filter((f) => f.id !== props.excludeFactId))
const factOf = (id: string) => props.facts.find((f) => f.id === id)
const unitOf = (t: TermDraft) => factOf(t.factId)?.unit ?? ''

function addTerm() {
  props.terms.push(newTerm(usable.value[0]?.id))
}
function removeTerm(key: number) {
  const i = props.terms.findIndex((t) => t.key === key)
  if (i >= 0) props.terms.splice(i, 1)
}
</script>

<template>
  <div class="builder">
    <div class="line">
      <Select
        :model-value="group"
        :options="[{ value: 'and', label: 'all of' }, { value: 'or', label: 'any of' }]"
        option-label="label"
        option-value="value"
        aria-label="Match"
        @update:model-value="emit('update:group', $event)"
      />
      <span class="muted">these terms hold</span>
    </div>
    <div v-for="(t, i) in terms" :key="t.key" class="term">
      <label class="check"><Checkbox v-model="t.negated" binary :input-id="`not-${t.key}`" /> not</label>
      <Select
        v-model="t.factId"
        :options="usable"
        option-label="name"
        option-value="id"
        placeholder="Choose a fact"
        :aria-label="`Fact ${i + 1}`"
        @change="resetTerm(t)"
      />
      <template v-if="factOf(t.factId)?.type === 'boolean'">
        <Select v-model="t.yes" :options="[{ value: true, label: 'Yes' }, { value: false, label: 'No' }]" option-label="label" option-value="value" :aria-label="`Answer ${i + 1}`" />
      </template>
      <template v-else-if="factOf(t.factId)?.type === 'number'">
        <Select v-model="t.mode" :options="[{ value: 'cmp', label: 'compare' }, { value: 'range', label: 'range' }]" option-label="label" option-value="value" :aria-label="`Number term ${i + 1}`" />
        <template v-if="t.mode === 'cmp'">
          <Select v-model="t.op" :options="OPS" option-label="label" option-value="value" :aria-label="`Comparison ${i + 1}`" />
          <InputText v-model="t.value" class="mono" :aria-label="`Value ${i + 1}`" />
        </template>
        <template v-else>
          <Select v-model="t.lower.mode" :options="BOUND_MODES" option-label="label" option-value="value" :aria-label="`Lower end ${i + 1}`" />
          <InputText v-model="t.lower.value" class="mono" :disabled="t.lower.mode === 'unbounded'" :aria-label="`Lower bound ${i + 1}`" />
          <Select v-model="t.upper.mode" :options="BOUND_MODES" option-label="label" option-value="value" :aria-label="`Upper end ${i + 1}`" />
          <InputText v-model="t.upper.value" class="mono" :disabled="t.upper.mode === 'unbounded'" :aria-label="`Upper bound ${i + 1}`" />
        </template>
        <span v-if="unitOf(t)" class="unit">{{ unitOf(t) }}</span>
      </template>
      <template v-else-if="factOf(t.factId)">
        <span class="muted">{{ factOf(t.factId)?.type === 'multi_choice' ? 'includes' : 'is' }}</span>
        <OptionChips v-model="t.options" multiple :options="factOf(t.factId)?.options ?? []" :label="`Options ${i + 1}`" />
      </template>
      <Button type="button" label="Remove" text size="small" :aria-label="`Remove term ${i + 1}`" :disabled="terms.length <= 1" @click="removeTerm(t.key)" />
    </div>
    <Button type="button" label="Add term" text size="small" :disabled="!usable.length" @click="addTerm" />
    <small v-if="!usable.length" class="muted">Add a yes/no, number or choice fact first.</small>
    <small v-if="error" class="error" role="alert">{{ error }}</small>
  </div>
</template>

<style scoped>
.builder {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-3);
}
.line,
.term {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--p-graphite-spacing-2);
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
.muted {
  color: var(--p-graphite-muted);
}
.mono {
  font-family: var(--p-graphite-typography-mono-font-family, ui-monospace, monospace);
}
</style>

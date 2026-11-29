<script setup lang="ts">
import InputText from 'primevue/inputtext'

import OptionChips from './OptionChips.vue'

/** The input for one question: Yes/No chips or a mono number with its unit. Draft is text. */
const props = defineProps<{
  type: string
  unit?: string | null
  help?: string | null
  error?: string
  disabled?: boolean
  label: string
}>()
const draft = defineModel<string>({ required: true })
const emit = defineEmits<{ enter: [] }>()
</script>

<template>
  <div class="answer-input">
    <OptionChips
      v-if="props.type === 'boolean'"
      :model-value="draft ? [draft] : []"
      :options="['Yes', 'No']"
      :label="props.label"
      :disabled="props.disabled"
      @update:model-value="draft = $event[0] ?? ''"
    />
    <template v-else-if="props.type === 'number'">
      <div class="numeric">
        <InputText
          v-model="draft"
          class="mono"
          inputmode="decimal"
          autocomplete="off"
          :aria-label="props.label"
          :invalid="!!props.error"
          :disabled="props.disabled"
          @keydown.enter.prevent="emit('enter')"
        />
        <span v-if="props.unit" class="unit">{{ props.unit }}</span>
      </div>
      <p v-if="!props.error && props.help" class="help">{{ props.help }}</p>
    </template>
    <p v-else class="help">This kind of question is answered in a later release.</p>
    <p v-if="props.error" class="error" role="alert">{{ props.error }}</p>
  </div>
</template>

<style scoped>
.numeric {
  display: flex;
  align-items: center;
  gap: var(--p-graphite-spacing-2);
}
.mono {
  font-family: var(--p-graphite-typography-mono-strong-font-family);
}
.unit,
.help {
  color: var(--p-graphite-muted);
}
.error {
  color: var(--p-graphite-danger);
}
</style>

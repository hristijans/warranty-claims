<script setup lang="ts">
import InputText from 'primevue/inputtext'
import Select from 'primevue/select'
import { ref } from 'vue'

import FileDrop from '@/components/FileDrop.vue'
import OptionChips from '@/components/OptionChips.vue'

/** The question as a technician sees it. Nothing here is saved. */
defineProps<{
  text: string
  answerType: string
  unit?: string | null
  options: string[]
}>()

const chosen = ref<string[]>([])
const nothing = () => undefined
</script>

<template>
  <div class="preview" aria-label="Preview">
    <p class="text">{{ text || 'Question text' }}</p>
    <OptionChips v-if="answerType === 'yes_no'" v-model="chosen" :options="['Yes', 'No']" label="Preview answer" />
    <div v-else-if="answerType === 'numeric'" class="number">
      <InputText class="mono" aria-label="Preview value" />
      <span v-if="unit" class="unit">{{ unit }}</span>
    </div>
    <OptionChips v-else-if="answerType === 'select' && options.length <= 4" v-model="chosen" :options="options" label="Preview answer" />
    <Select v-else-if="answerType === 'select'" :options="options" placeholder="Choose one" aria-label="Preview answer" />
    <OptionChips v-else-if="answerType === 'multi_select'" v-model="chosen" multiple :options="options" label="Preview answer" />
    <InputText v-else-if="answerType === 'free_text'" aria-label="Preview answer" />
    <fieldset v-else-if="answerType === 'file_upload'" class="file" disabled>
      <FileDrop accept=".jpg,.jpeg,.png" type-label="JPG or PNG" :max-bytes="10 * 1024 * 1024" busy @select="nothing" />
    </fieldset>
  </div>
</template>

<style scoped>
.preview {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-2);
  padding: var(--p-graphite-spacing-3);
  border: 1px dashed var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-md);
}
.text {
  margin: 0;
  font-weight: 600;
}
.number {
  display: flex;
  align-items: center;
  gap: var(--p-graphite-spacing-2);
}
.unit {
  color: var(--p-graphite-muted);
}
.file {
  border: 0;
  padding: 0;
  margin: 0;
}
.mono {
  font-family: var(--p-graphite-typography-mono-font-family, ui-monospace, monospace);
}
</style>

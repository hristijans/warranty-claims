<script setup lang="ts">
import { ref } from 'vue'
import InputText from 'primevue/inputtext'
import MultiSelect from 'primevue/multiselect'
import Select from 'primevue/select'
import Textarea from 'primevue/textarea'

import OptionChips from './OptionChips.vue'
import PhotoUpload from './PhotoUpload.vue'

/** The input for one question: Yes/No chips or a mono number with its unit. Draft is text. */
/** Above this many options a list replaces the chips. */
const CHIP_LIMIT = 8
const MAX_TEXT = 500

const props = defineProps<{
  type: string
  options?: string[]
  unit?: string | null
  help?: string | null
  error?: string
  disabled?: boolean
  label: string
}>()
/** Text for yes/no and numbers; a list of options for the choice types. */
const draft = defineModel<string | string[]>({ required: true })
/** True while a chosen image is still uploading. */
const uploading = defineModel<boolean>('uploading', { default: false })
const uploadError = ref<string>()
const emit = defineEmits<{ enter: [] }>()
</script>

<template>
  <div class="answer-input">
    <OptionChips
      v-if="props.type === 'boolean'"
      :model-value="typeof draft === 'string' && draft ? [draft] : []"
      :options="['Yes', 'No']"
      :label="props.label"
      :disabled="props.disabled"
      @update:model-value="draft = $event[0] ?? ''"
    />
    <template v-else-if="props.type === 'choice' || props.type === 'multi_choice'">
      <OptionChips
        v-if="(props.options ?? []).length <= CHIP_LIMIT"
        :model-value="Array.isArray(draft) ? draft : []"
        :options="props.options ?? []"
        :multiple="props.type === 'multi_choice'"
        :label="props.label"
        :disabled="props.disabled"
        @update:model-value="draft = $event"
      />
      <MultiSelect
        v-else-if="props.type === 'multi_choice'"
        :model-value="Array.isArray(draft) ? draft : []"
        :options="props.options"
        filter
        display="comma"
        :max-selected-labels="0"
        selected-items-label="{0} selected"
        :aria-label="props.label"
        :disabled="props.disabled"
        @update:model-value="draft = $event"
      />
      <Select
        v-else
        :model-value="Array.isArray(draft) ? (draft[0] ?? null) : null"
        :options="props.options"
        filter
        :aria-label="props.label"
        placeholder="Choose an option"
        :disabled="props.disabled"
        @update:model-value="draft = $event ? [$event] : []"
      />
    </template>
    <template v-else-if="props.type === 'number'">
      <div class="numeric">
        <InputText
          :model-value="typeof draft === 'string' ? draft : ''"
          class="mono"
          inputmode="decimal"
          autocomplete="off"
          :aria-label="props.label"
          :invalid="!!props.error"
          :disabled="props.disabled"
          @update:model-value="draft = String($event ?? '')"
          @keydown.enter.prevent="emit('enter')"
        />
        <span v-if="props.unit" class="unit">{{ props.unit }}</span>
      </div>
      <p v-if="!props.error && props.help" class="help">{{ props.help }}</p>
    </template>
    <template v-else-if="props.type === 'text'">
      <Textarea
        :model-value="typeof draft === 'string' ? draft : ''"
        rows="4"
        :aria-label="props.label"
        :invalid="!!props.error"
        :disabled="props.disabled"
        @update:model-value="draft = String($event ?? '')"
      />
      <p :class="['counter', { over: typeof draft === 'string' && draft.trim().length > MAX_TEXT }]" aria-live="polite">
        {{ typeof draft === 'string' ? draft.trim().length : 0 }} / {{ MAX_TEXT }}
      </p>
    </template>
    <template v-else-if="props.type === 'file'">
      <PhotoUpload
        :model-value="typeof draft === 'string' && draft ? draft : null"
        v-model:uploading="uploading"
        @update:model-value="draft = $event ?? ''; uploadError = undefined"
        @failed="uploadError = $event"
      />
      <p v-if="uploadError" class="error" role="alert">{{ uploadError }}</p>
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
.counter {
  margin: 0;
  text-align: right;
  color: var(--p-graphite-muted);
}
.counter.over {
  color: var(--p-graphite-danger);
}
.answer-input :deep(textarea) {
  width: 100%;
}
.unit,
.help {
  color: var(--p-graphite-muted);
}
.error {
  color: var(--p-graphite-danger);
}
</style>

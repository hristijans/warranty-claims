<script setup lang="ts">
import OptionChip from './OptionChip.vue'

/** A group of chips over a list of options: one choice (radio) or several (multi). */
const props = defineProps<{ options: string[]; modelValue: string[]; multiple?: boolean; disabled?: boolean; label: string }>()
const emit = defineEmits<{ 'update:modelValue': [value: string[]] }>()

function toggle(option: string) {
  const has = props.modelValue.includes(option)
  if (!props.multiple) return emit('update:modelValue', [option])
  emit('update:modelValue', has ? props.modelValue.filter((o) => o !== option) : [...props.modelValue, option])
}
</script>

<template>
  <div class="chips" :role="props.multiple ? 'group' : 'radiogroup'" :aria-label="props.label">
    <OptionChip
      v-for="o in props.options"
      :key="o"
      :label="o"
      :selected="props.modelValue.includes(o)"
      :mode="props.multiple ? 'multi' : 'radio'"
      :disabled="props.disabled"
      @toggle="toggle(o)"
    />
  </div>
</template>

<style scoped>
.chips {
  display: flex;
  flex-wrap: wrap;
  gap: var(--p-graphite-spacing-2);
}
</style>

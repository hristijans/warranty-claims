<script setup lang="ts">
export type ChipMode = 'radio' | 'checkbox' | 'multi'

const props = withDefaults(defineProps<{ label: string; selected: boolean; mode?: ChipMode; disabled?: boolean }>(), {
  mode: 'radio',
  disabled: false,
})
const emit = defineEmits<{ toggle: [] }>()
</script>

<template>
  <button
    type="button"
    :role="props.mode === 'radio' ? 'radio' : 'checkbox'"
    :aria-checked="props.selected"
    :disabled="props.disabled"
    :class="['chip', { 'chip-selected': props.selected }]"
    @click="emit('toggle')"
  >
    <span v-if="props.mode === 'multi' && props.selected" class="chip-check" aria-hidden="true">✓</span>
    {{ props.label }}
  </button>
</template>

<style scoped>
.chip {
  display: inline-flex;
  align-items: center;
  gap: var(--p-graphite-spacing-1);
  height: var(--p-graphite-spacing-row-height-compact);
  padding: 0 var(--p-graphite-spacing-3);
  border: 1px solid var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-md);
  background: var(--p-graphite-bg);
  color: var(--p-graphite-text);
  font: inherit;
  cursor: pointer;
}
.chip-selected {
  background: var(--p-graphite-accent-tint);
  border-color: var(--p-graphite-accent);
}
.chip:disabled {
  cursor: default;
  opacity: 0.6;
}
</style>

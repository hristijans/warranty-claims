<script setup lang="ts">
import { computed } from 'vue'

import { OUTCOME_FROM_API, OUTCOME_TONE } from './types'

const props = defineProps<{ outcome: string | null }>()
const label = computed(() => (props.outcome ? OUTCOME_FROM_API[props.outcome] : undefined))
const tone = computed(() => (label.value ? OUTCOME_TONE[label.value] : 'muted'))
</script>

<template>
  <span
    :class="['outcome-badge', `outcome-badge-${tone}`]"
    :role="label ? undefined : 'img'"
    :aria-label="label ? undefined : 'No outcome yet'"
    >{{ label ?? '–' }}</span
  >
</template>

<style scoped>
.outcome-badge {
  display: inline-block;
  padding: 0 var(--p-graphite-spacing-2);
  border: 1px solid transparent;
  border-radius: var(--p-graphite-radii-full);
  font-size: var(--p-graphite-typography-caption-font-size);
  line-height: var(--p-graphite-typography-caption-line-height);
  white-space: nowrap;
}
.outcome-badge-accent {
  background: var(--p-graphite-accent-tint);
  color: var(--p-graphite-accent);
}
.outcome-badge-success {
  background: var(--p-graphite-success-tint);
  color: var(--p-graphite-success);
}
.outcome-badge-danger {
  background: var(--p-graphite-danger-tint);
  color: var(--p-graphite-danger);
}
.outcome-badge-warning {
  background: var(--p-graphite-warning-tint);
  color: var(--p-graphite-warning);
}
.outcome-badge-muted {
  background: var(--p-graphite-surface);
  border-color: var(--p-graphite-border);
  color: var(--p-graphite-muted);
}
</style>

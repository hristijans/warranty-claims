<script setup lang="ts">
import { STATUS_TONE, type Status } from './types'

const props = defineProps<{ status: Status }>()
</script>

<template>
  <span :class="['status-badge', `status-badge-${STATUS_TONE[props.status]}`]">{{ props.status }}</span>
</template>

<style scoped>
.status-badge {
  display: inline-block;
  padding: 0 var(--p-graphite-spacing-2);
  border: 1px solid transparent;
  border-radius: var(--p-graphite-radii-full);
  font-size: var(--p-graphite-typography-caption-font-size);
  line-height: var(--p-graphite-typography-caption-line-height);
  white-space: nowrap;
}
.status-badge-info {
  background: var(--p-graphite-info-tint);
  color: var(--p-graphite-info);
}
.status-badge-warning {
  background: var(--p-graphite-warning-tint);
  color: var(--p-graphite-warning);
}
.status-badge-success {
  background: var(--p-graphite-success-tint);
  color: var(--p-graphite-success);
}
.status-badge-danger {
  background: var(--p-graphite-danger-tint);
  color: var(--p-graphite-danger);
}
.status-badge-muted {
  background: var(--p-graphite-surface);
  border-color: var(--p-graphite-border);
  color: var(--p-graphite-muted);
}
</style>

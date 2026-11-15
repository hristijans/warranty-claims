<script setup lang="ts">
import Button from 'primevue/button'

import type { EmptyStateProps } from './types'

const props = defineProps<EmptyStateProps>()
const emit = defineEmits<{ action: [] }>()
</script>

<template>
  <div class="empty-state">
    <h2 class="empty-title">{{ props.title }}</h2>
    <p v-if="props.message" class="empty-message">{{ props.message }}</p>
    <Button v-if="props.action" :label="props.action.label" @click="emit('action')" />
  </div>
</template>

<style scoped>
.empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--p-graphite-spacing-3);
  padding: var(--p-graphite-spacing-6);
  text-align: center;
}
.empty-title {
  margin: 0;
  font-size: var(--p-graphite-typography-title-font-size);
  font-weight: var(--p-graphite-typography-title-font-weight);
  line-height: var(--p-graphite-typography-title-line-height);
}
.empty-message {
  margin: 0;
  color: var(--p-graphite-muted);
}
</style>

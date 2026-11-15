<script setup lang="ts">
import Button from 'primevue/button'

import { BANNER_LABEL, type BannerVariant, type ComponentAction } from './types'

const props = defineProps<{ variant: BannerVariant; message: string; action?: ComponentAction }>()
const emit = defineEmits<{ action: [] }>()
const ICON: Record<BannerVariant, string> = { info: 'i', warning: '!', danger: '×' }
</script>

<template>
  <div :class="['banner', `banner-${props.variant}`]" :role="props.variant === 'danger' ? 'alert' : 'status'">
    <span class="banner-icon" aria-hidden="true">{{ ICON[props.variant] }}</span>
    <span class="banner-text"><strong class="banner-label">{{ BANNER_LABEL[props.variant] }}:</strong> {{ props.message }}</span>
    <Button v-if="props.action" :label="props.action.label" severity="secondary" class="banner-action" @click="emit('action')" />
  </div>
</template>

<style scoped>
.banner {
  display: flex;
  align-items: center;
  gap: var(--p-graphite-spacing-2);
  padding: var(--p-graphite-spacing-2) var(--p-graphite-spacing-3);
  border-radius: var(--p-graphite-radii-md);
}
.banner-info {
  background: var(--p-graphite-info-tint);
  color: var(--p-graphite-info);
}
.banner-warning {
  background: var(--p-graphite-warning-tint);
  color: var(--p-graphite-warning);
}
.banner-danger {
  background: var(--p-graphite-danger-tint);
  color: var(--p-graphite-danger);
}
.banner-icon {
  flex: none;
  font-weight: 700;
}
.banner-text {
  flex: 1;
}
.banner-action {
  flex: none;
}
</style>

<script setup lang="ts">
import { computed } from 'vue'

import { statusLabel, type Claim } from '@/api/claims'
import OutcomeBadge from '@/components/OutcomeBadge.vue'
import StatusBadge from '@/components/StatusBadge.vue'

const props = defineProps<{ claim: Claim }>()
const battery = computed(() => `${props.claim.brand.name} ${props.claim.battery_type.name}`)
</script>

<template>
  <header class="claim-header" aria-label="Claim">
    <div class="item">
      <span class="key">Claim ID</span>
      <span class="id">{{ claim.claim_id }}</span>
    </div>
    <div class="item">
      <span class="key">Battery</span>
      <span class="value">{{ battery }}</span>
    </div>
    <div class="item">
      <span class="key">Serial</span>
      <span class="value mono">{{ claim.serial_number }}</span>
    </div>
    <div class="item">
      <span class="key">Customer</span>
      <span class="value">{{ claim.customer.name }}</span>
    </div>
    <StatusBadge :status="statusLabel(claim.status)" />
    <OutcomeBadge :outcome="claim.outcome ?? null" />
  </header>
</template>

<style scoped>
.claim-header {
  position: sticky;
  top: 0;
  z-index: 1;
  display: flex;
  align-items: center;
  gap: var(--p-graphite-spacing-5);
  padding: var(--p-graphite-spacing-3) 0;
  background: var(--p-graphite-bg);
  border-bottom: 1px solid var(--p-graphite-border);
}
.item {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.key {
  color: var(--p-graphite-muted);
  font-size: var(--p-graphite-typography-label-font-size);
  text-transform: uppercase;
  letter-spacing: var(--p-graphite-typography-label-letter-spacing);
}
.id,
.mono {
  font-family: var(--p-graphite-typography-mono-strong-font-family);
  font-weight: var(--p-graphite-typography-mono-strong-font-weight);
}
</style>

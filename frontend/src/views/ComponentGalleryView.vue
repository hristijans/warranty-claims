<script setup lang="ts">
import { ref } from 'vue'

import Banner from '@/components/Banner.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import EmptyState from '@/components/EmptyState.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { CLAIM_STATUSES, EMPTY_STATES, POLICY_STATUSES } from '@/components/types'

const confirmOpen = ref(false)
const deleteOpen = ref(false)
const secondOpen = ref(false)
const last = ref('')
const wait = () => new Promise<void>((r) => setTimeout(r, 1500))
</script>

<template>
  <main class="gallery">
    <h1>Components</h1>

    <h2>status-badge</h2>
    <section class="row">
      <StatusBadge v-for="s in [...CLAIM_STATUSES, ...POLICY_STATUSES]" :key="s" :status="s" />
    </section>

    <h2>banner</h2>
    <section class="stack">
      <Banner variant="info" message="Chat is degraded." />
      <Banner variant="warning" message="The changed questions need review." :action="{ label: 'Refresh' }" @action="last = 'warning action'" />
      <Banner variant="danger" message="Saving failed." :action="{ label: 'Retry' }" @action="last = 'danger action'" />
      <p class="muted">Last event: {{ last || 'none' }}</p>
    </section>

    <h2>empty-state</h2>
    <section class="stack">
      <EmptyState v-bind="EMPTY_STATES.claims" />
      <EmptyState v-bind="EMPTY_STATES.review" />
      <EmptyState v-bind="EMPTY_STATES.policies" />
    </section>

    <h2>confirm-dialog</h2>
    <section class="row">
      <button type="button" @click="confirmOpen = true">Open dialog</button>
      <button type="button" @click="deleteOpen = true">Open destructive dialog</button>
      <button type="button" @click="((confirmOpen = true), (secondOpen = true))">Open two (second refused)</button>
    </section>
    <ConfirmDialog
      v-model:open="confirmOpen"
      title="Submit claim"
      message="Submitting sends this claim for a decision."
      action-label="Submit"
      :action="wait"
    />
    <ConfirmDialog
      v-model:open="deleteOpen"
      title="Delete brand"
      message="Deleting this brand cannot be undone."
      action-label="Delete"
      destructive
      :action="wait"
    />
    <ConfirmDialog v-model:open="secondOpen" title="Second" message="Refused while another is open." action-label="OK" />
  </main>
</template>

<style scoped>
.gallery {
  padding: var(--p-graphite-spacing-6);
}
.row {
  display: flex;
  gap: var(--p-graphite-spacing-2);
  margin-bottom: var(--p-graphite-spacing-4);
}
.stack {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-2);
  margin-bottom: var(--p-graphite-spacing-4);
}
.muted {
  color: var(--p-graphite-muted);
}
</style>

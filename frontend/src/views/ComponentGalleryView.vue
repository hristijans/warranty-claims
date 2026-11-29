<script setup lang="ts">
import { ref } from 'vue'

import type { Customer } from '@/api/customers'

import Banner from '@/components/Banner.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import CustomerForm from '@/components/CustomerForm.vue'
import CustomerLookup from '@/components/CustomerLookup.vue'
import DataTable from '@/components/DataTable.vue'
import EmptyState from '@/components/EmptyState.vue'
import FileDrop from '@/components/FileDrop.vue'
import OptionChip from '@/components/OptionChip.vue'
import OptionChips from '@/components/OptionChips.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { CLAIM_STATUSES, EMPTY_STATES, POLICY_PDF_LIMIT, POLICY_STATUSES } from '@/components/types'

const lookupPick = ref<Customer | null>(null)
const confirmOpen = ref(false)
const deleteOpen = ref(false)
const secondOpen = ref(false)
const last = ref('')
const tableColumns = [
  { key: 'id', header: 'ID', searchable: true, mono: true },
  { key: 'name', header: 'Name', searchable: true },
  { key: 'created', header: 'Created' },
]
const tableRows = Array.from({ length: 60 }, (_, i) => ({
  id: `BR-${String(i + 1).padStart(3, '0')}`,
  name: i % 2 ? `Brand ${i + 1}` : `brand ${i + 1}`,
  created: new Date(Date.UTC(2026, 0, 1 + i)).toISOString(),
}))
const clicked = ref('')
const dropped = ref<File | null>(null)
const radio = ref(['Clean'])
const multi = ref(['Corroded'])
const sample = new File(['x'], 'policy.pdf')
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

    <h2>data-table</h2>
    <section class="stack">
      <DataTable :columns="tableColumns" :rows="tableRows" sort-key="created" @row-click="clicked = $event" />
      <p class="muted">Clicked row: {{ clicked || 'none' }}</p>
      <h3>loading</h3>
      <DataTable :columns="tableColumns" :rows="[]" sort-key="created" loading />
      <h3>error</h3>
      <DataTable :columns="tableColumns" :rows="[]" sort-key="created" error="Could not load brands." @retry="last = 'retry'" />
      <h3>empty</h3>
      <DataTable :columns="tableColumns" :rows="[]" sort-key="created">
        <template #empty><EmptyState title="No brands yet." /></template>
      </DataTable>
    </section>

    <h2>customer-form</h2>
    <section class="stack">
      <CustomerForm @saved="last = 'customer saved'" @cancel="last = 'customer cancel'" />
    </section>

    <h2>customer-lookup</h2>
    <section class="stack">
      <CustomerLookup v-model="lookupPick" />
    </section>

    <h2>file-drop</h2>
    <section class="stack">
      <h3>idle, selected, error (pick a non-PDF or a file over 10 MB)</h3>
      <FileDrop accept=".pdf,application/pdf" type-label="PDF" :max-bytes="POLICY_PDF_LIMIT" :file="dropped" @select="dropped = $event" @clear="dropped = null" />
      <h3>uploading</h3>
      <FileDrop accept=".pdf,application/pdf" type-label="PDF" :max-bytes="POLICY_PDF_LIMIT" :file="sample" busy />
      <h3>failed</h3>
      <FileDrop accept=".pdf,application/pdf" type-label="PDF" :max-bytes="POLICY_PDF_LIMIT" :file="sample" failed @retry="last = 'file retry'" />
    </section>

    <h2>option-chip</h2>
    <section class="stack">
      <h3>radio</h3>
      <OptionChips v-model="radio" label="Terminal" :options="['Clean', 'Corroded', 'Cracked']" />
      <h3>multi-select (check when selected)</h3>
      <OptionChips v-model="multi" label="Damage" multiple :options="['Corroded', 'Cracked', 'Swollen']" />
      <h3>states</h3>
      <div class="row">
        <OptionChip label="Unselected" :selected="false" />
        <OptionChip label="Selected" :selected="true" />
        <OptionChip label="Multi selected" :selected="true" mode="multi" />
        <OptionChip label="Disabled" :selected="false" disabled />
      </div>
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

<script setup lang="ts">
import Button from 'primevue/button'
import { computed, onMounted, ref } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'

import { claimsByCustomer, statusLabel, type ClaimRow } from '@/api/claims'
import { deleteCustomer, getCustomer, newIdempotencyKey, type Customer } from '@/api/customers'
import Banner from '@/components/Banner.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import CustomerForm from '@/components/CustomerForm.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { useAuthStore } from '@/stores/auth'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const customer = ref<Customer | null>(null)
const error = ref<string>()
const loading = ref(true)
const editing = ref(false)
const canEdit = computed(() => auth.user?.role === 'admin')

async function load() {
  loading.value = true
  error.value = undefined
  const res = await getCustomer(String(route.params.id))
  if (res.ok) customer.value = res.result
  else error.value = res.error.message
  loading.value = false
}

// Claims for this customer: a Technician's own, or every non-deleted claim for an Admin.
const claims = ref<ClaimRow[]>([])
const claimTotal = ref(0)
const claimPage = ref(1)
const claimSize = ref(25)
const claimsLoading = ref(true)
const claimsError = ref<string>()
async function loadClaims(page = 1) {
  claimsLoading.value = true
  claimsError.value = undefined
  const res = await claimsByCustomer(String(route.params.id), page)
  if (res.ok) {
    claims.value = res.result.items
    claimTotal.value = res.result.total
    claimPage.value = res.result.page
    claimSize.value = res.result.page_size
  } else claimsError.value = res.error.message
  claimsLoading.value = false
}
onMounted(() => {
  void load()
  void loadClaims()
})
const claimPages = computed(() => Math.max(1, Math.ceil(claimTotal.value / claimSize.value)))

// Delete: Admin only. A customer with claims shows a warning and never opens the dialog.
const confirmDelete = ref(false)
const inUse = ref(false)
const deleteError = ref<string>()
let deleteKey = ''
function askDelete() {
  deleteError.value = undefined
  if (claimTotal.value > 0) {
    inUse.value = true
    return
  }
  deleteKey = newIdempotencyKey()
  confirmDelete.value = true
}
async function runDelete() {
  const res = await deleteCustomer(String(route.params.id), deleteKey)
  if (res.ok) {
    void router.push('/customers')
    return
  }
  if (res.error.code === 'InUse') {
    inUse.value = true
    await loadClaims()
  } else {
    deleteError.value = res.error.message
    if (res.error.code !== 'Transient') deleteKey = newIdempotencyKey()
  }
  confirmDelete.value = false
}

const rows = computed(() => {
  const c = customer.value
  if (!c) return []
  const list: Array<[string, string]> = [
    ['Type', c.kind === 'company' ? 'Company' : 'Person'],
    [c.kind === 'company' ? 'Company name' : 'Name', c.name],
  ]
  if (c.kind === 'company') list.push(['Contact person', c.contact_person])
  list.push(['Phone', c.phone], ['Email', c.email], ['Address', c.address || '-'])
  return list
})
function saved(next: Customer) {
  customer.value = next
  editing.value = false
}
</script>

<template>
  <main class="screen">
    <header class="head">
      <h1>{{ customer?.name ?? 'Customer' }}</h1>
      <Button label="Back to customers" severity="secondary" @click="router.push('/customers')" />
      <Button v-if="canEdit && customer && !editing" label="Edit" @click="editing = true" />
      <Button v-if="canEdit && customer && !editing" label="Delete" severity="secondary" @click="askDelete" />
    </header>
    <p v-if="loading" aria-busy="true">Loading...</p>
    <Banner v-else-if="error" variant="danger" :message="error" :action="{ label: 'Retry' }" @action="load" />
    <CustomerForm v-else-if="editing && customer" :customer="customer" @saved="saved" @cancel="editing = false" />
    <dl v-else-if="customer" class="claim-header">
      <template v-for="[key, value] in rows" :key="key">
        <dt>{{ key }}</dt>
        <dd>{{ value }}</dd>
      </template>
    </dl>

    <Banner v-if="inUse && claimTotal > 0" variant="warning" :message="`In use by ${claimTotal} claims. Archive or reassign first.`" />
    <Banner v-if="deleteError" variant="danger" :message="deleteError" :action="{ label: 'Retry' }" @action="askDelete" />
    <ConfirmDialog
      v-model:open="confirmDelete"
      title="Delete customer"
      message="Delete this customer? This cannot be undone."
      action-label="Delete"
      destructive
      :action="runDelete"
    />

    <section v-if="customer && !editing" class="claims" aria-label="Claims">
      <h2>Claims <span class="count">{{ claimTotal }} {{ claimTotal === 1 ? 'claim' : 'claims' }}</span></h2>
      <Banner v-if="claimsError" variant="danger" :message="claimsError" :action="{ label: 'Retry' }" @action="loadClaims(claimPage)" />
      <p v-else-if="!claimsLoading && claimTotal === 0" class="muted">No claims for this customer.</p>
      <table v-else-if="claimTotal > 0" class="claim-table">
        <thead><tr><th>Claim ID</th><th>Battery</th><th>Status</th></tr></thead>
        <tbody>
          <tr v-for="c in claims" :key="c.id">
            <td class="mono">
              <RouterLink v-if="!canEdit" :to="`/claims/${c.id}`">{{ c.claim_id }}</RouterLink>
              <template v-else>{{ c.claim_id }}</template>
            </td>
            <td>{{ c.brand.name }} {{ c.battery_type.name }}</td>
            <td><StatusBadge :status="statusLabel(c.status)" /></td>
          </tr>
        </tbody>
      </table>
      <nav v-if="claimTotal > claimSize" class="pager" aria-label="Pagination">
        <span class="muted">Page {{ claimPage }} of {{ claimPages }}</span>
        <Button label="Previous" severity="secondary" size="small" :disabled="claimPage <= 1" @click="loadClaims(claimPage - 1)" />
        <Button label="Next" severity="secondary" size="small" :disabled="claimPage >= claimPages" @click="loadClaims(claimPage + 1)" />
      </nav>
    </section>
  </main>
</template>

<style scoped>
.head {
  display: flex;
  align-items: center;
  gap: var(--p-graphite-spacing-3);
}
.head h1 {
  margin-right: auto;
}
.claim-header {
  display: grid;
  grid-template-columns: max-content 1fr;
  gap: var(--p-graphite-spacing-2) var(--p-graphite-spacing-5);
  margin-top: var(--p-graphite-spacing-4);
}
dt {
  color: var(--p-graphite-muted);
  font-size: var(--p-graphite-typography-label-font-size);
  text-transform: uppercase;
  letter-spacing: var(--p-graphite-typography-label-letter-spacing);
}
dd {
  margin: 0;
  white-space: pre-line;
}
.claims {
  margin-top: var(--p-graphite-spacing-5);
}
.count,
.muted {
  color: var(--p-graphite-muted);
  font-size: var(--p-graphite-typography-caption-font-size);
}
.claim-table {
  width: 100%;
  border-collapse: collapse;
  text-align: left;
}
.claim-table td,
.claim-table th {
  padding: var(--p-graphite-spacing-2) var(--p-graphite-spacing-3);
  border-bottom: 1px solid var(--p-graphite-border);
}
.mono {
  font-family: var(--p-graphite-typography-mono-strong-font-family);
  font-weight: var(--p-graphite-typography-mono-strong-font-weight);
}
.pager {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: var(--p-graphite-spacing-2);
  margin-top: var(--p-graphite-spacing-3);
}
</style>

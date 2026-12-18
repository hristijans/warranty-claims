<script setup lang="ts">
import Button from 'primevue/button'
import Column from 'primevue/column'
import PrimeDataTable from 'primevue/datatable'
import InputText from 'primevue/inputtext'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'

import { listAllClaims, listAwaitingReview, listClaims, statusLabel, type ClaimRow } from '@/api/claims'
import { relativeTime } from '@/api/notifications'
import Banner from '@/components/Banner.vue'
import ClaimDelete from '@/components/ClaimDelete.vue'
import EmptyState from '@/components/EmptyState.vue'
import OutcomeBadge from '@/components/OutcomeBadge.vue'
import StatusBadge from '@/components/StatusBadge.vue'

const props = defineProps<{ scope: 'mine' | 'all' | 'queue' }>()
const queue = props.scope === 'queue'
const admin = props.scope !== 'mine'

const router = useRouter()
const query = ref('')
const page = ref(1)
const items = ref<ClaimRow[]>([])
const total = ref(0)
const pageSize = ref(25)
const loading = ref(true)
const loadError = ref<string>()
const remover = ref<InstanceType<typeof ClaimDelete>>()
let generation = 0
let timer: ReturnType<typeof setTimeout> | undefined

async function load() {
  const mine = ++generation
  loading.value = true
  loadError.value = undefined
  const res = await (queue ? listAwaitingReview(page.value) : (admin ? listAllClaims : listClaims)(query.value.trim(), page.value))
  if (mine !== generation) return
  if (res.ok) {
    items.value = res.result.items
    total.value = res.result.total
    page.value = res.result.page
    pageSize.value = res.result.page_size
  } else loadError.value = res.error.message
  loading.value = false
}
onMounted(load) // returning to the list remounts it, so it always refreshes
onBeforeUnmount(() => clearTimeout(timer))
watch(query, () => {
  clearTimeout(timer)
  timer = setTimeout(() => {
    page.value = 1
    void load()
  }, 250)
})

const pageCount = computed(() => Math.max(1, Math.ceil(total.value / pageSize.value)))
const rangeStart = computed(() => (page.value - 1) * pageSize.value + 1)
const rangeEnd = computed(() => Math.min(page.value * pageSize.value, total.value))
const searching = computed(() => query.value.trim() !== '')
const SKELETON = Array.from({ length: 8 }, (_, i) => ({ id: `s${i}` }))
const go = (n: number) => {
  page.value = n
  void load()
}
const finished = (c: ClaimRow) => ['decided', 'awaiting_admin_decision'].includes(c.status)
const open = (e: { data: ClaimRow }) =>
  router.push(finished(e.data) && !queue ? `/claims/${e.data.id}/outcome` : `/claims/${e.data.id}`)
const since = (c: ClaimRow) => (c.waiting_since ? relativeTime(c.waiting_since) : '')
const deletable = (c: ClaimRow) => ['opened', 'gathering_evidence'].includes(c.status)
const newClaim = () => router.push('/claims/new')
</script>

<template>
  <main class="screen">
    <header class="head">
      <h1>{{ queue ? 'Awaiting review' : admin ? 'All claims' : 'My claims' }}</h1>
      <InputText v-if="!queue" v-model="query" class="search" placeholder="Search" aria-label="Search claims" />
      <span class="count" aria-live="polite">{{ total }} {{ total === 1 ? 'claim' : 'claims' }}</span>
      <Button v-if="!admin" label="New claim" @click="newClaim" />
    </header>

    <ClaimDelete ref="remover" @deleted="load" />

    <PrimeDataTable v-if="loading" :value="SKELETON" data-key="id" aria-busy="true">
      <Column header="Claim ID"><template #body><span class="skeleton" /></template></Column>
      <Column header="Battery"><template #body><span class="skeleton" /></template></Column>
      <Column header="Customer"><template #body><span class="skeleton" /></template></Column>
      <Column v-if="admin" header="Technician"><template #body><span class="skeleton" /></template></Column>
      <Column v-if="queue" header="Waiting since"><template #body><span class="skeleton" /></template></Column>
      <Column v-if="!queue" header="Outcome"><template #body><span class="skeleton" /></template></Column>
      <Column v-if="!queue" header="Status"><template #body><span class="skeleton" /></template></Column>
    </PrimeDataTable>
    <Banner v-else-if="loadError" variant="danger" :message="loadError" :action="{ label: 'Retry' }" @action="load" />
    <EmptyState
      v-else-if="total === 0"
      :title="queue ? 'Nothing awaiting review.' : searching ? 'No claims match.' : 'No claims yet.'"
      :action="searching || admin ? undefined : { label: 'New claim' }"
      @action="newClaim"
    />
    <template v-else>
      <PrimeDataTable :value="items" data-key="id" class="table" @row-click="open">
        <Column header="Claim ID"><template #body="{ data }"><span class="mono">{{ data.claim_id }}</span></template></Column>
        <Column header="Battery"><template #body="{ data }">{{ data.brand.name }} {{ data.battery_type.name }}</template></Column>
        <Column header="Customer"><template #body="{ data }">{{ data.customer.name }}</template></Column>
        <Column v-if="admin" header="Technician"><template #body="{ data }">{{ data.technician.name }}</template></Column>
        <Column v-if="queue" header="Waiting since"><template #body="{ data }">{{ since(data) }}</template></Column>
        <Column v-if="!queue" header="Outcome"><template #body="{ data }"><OutcomeBadge :outcome="data.outcome ?? null" /></template></Column>
        <Column v-if="!queue" header="Status"><template #body="{ data }"><StatusBadge :status="statusLabel(data.status)" /></template></Column>
        <Column v-if="!admin" header="">
          <template #body="{ data }">
            <Button
              v-if="deletable(data)"
              label="Delete"
              severity="secondary"
              size="small"
              type="button"
              :aria-label="`Delete ${data.claim_id}`"
              @click.stop="remover?.ask(data.id)"
            />
          </template>
        </Column>
      </PrimeDataTable>
      <nav v-if="total > pageSize" class="pager" aria-label="Pagination">
        <span class="count">Rows {{ rangeStart }}-{{ rangeEnd }} of {{ total }}</span>
        <Button label="Previous" severity="secondary" size="small" :disabled="page <= 1" @click="go(page - 1)" />
        <Button label="Next" severity="secondary" size="small" :disabled="page >= pageCount" @click="go(page + 1)" />
      </nav>
    </template>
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
.search {
  min-width: 260px;
}
.count {
  color: var(--p-graphite-muted);
  font-size: var(--p-graphite-typography-caption-font-size);
}
.pager {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: var(--p-graphite-spacing-2);
  margin-top: var(--p-graphite-spacing-3);
}
.mono {
  font-family: var(--p-graphite-typography-mono-strong-font-family);
  font-weight: var(--p-graphite-typography-mono-strong-font-weight);
}
.table :deep(tbody > tr) {
  cursor: pointer;
}
.table :deep(td) {
  padding-block: 6px;
}
.skeleton {
  display: block;
  width: 60%;
  height: var(--p-graphite-spacing-3);
  border-radius: var(--p-graphite-radii-sm);
  background: var(--p-graphite-border);
}
</style>

<script setup lang="ts">
import Button from 'primevue/button'
import Column from 'primevue/column'
import PrimeDataTable from 'primevue/datatable'
import InputText from 'primevue/inputtext'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'

import { listCustomers, type Customer } from '@/api/customers'
import Banner from '@/components/Banner.vue'
import CustomerForm from '@/components/CustomerForm.vue'
import EmptyState from '@/components/EmptyState.vue'

const router = useRouter()
const query = ref('')
const page = ref(1)
const items = ref<Customer[]>([])
const total = ref(0)
const pageSize = ref(25)
const loading = ref(true)
const loadError = ref<string>()
const creating = ref(false)
let generation = 0
let timer: ReturnType<typeof setTimeout> | undefined

async function load() {
  const mine = ++generation
  loading.value = true
  loadError.value = undefined
  const res = await listCustomers(query.value.trim(), page.value)
  if (mine !== generation) return
  if (res.ok) {
    items.value = res.result.items
    total.value = res.result.total
    page.value = res.result.page
    pageSize.value = res.result.page_size
  } else {
    loadError.value = res.error.message
  }
  loading.value = false
}
onMounted(load)
onBeforeUnmount(() => clearTimeout(timer))

// A new search starts on the first page; the backend filters and pages.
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

function go(n: number) {
  page.value = n
  void load()
}
function saved() {
  creating.value = false
  query.value = ''
  clearTimeout(timer)
  page.value = 1
  void load()
}
const open = (e: { data: Customer }) => router.push(`/customers/${e.data.id}`)
const kindLabel = (k: string) => (k === 'company' ? 'Company' : 'Person')
</script>

<template>
  <main class="screen">
    <header class="head">
      <h1>Customers</h1>
      <InputText v-model="query" class="search" placeholder="Search" aria-label="Search customers" />
      <span class="count" aria-live="polite">{{ total }} {{ total === 1 ? 'customer' : 'customers' }}</span>
      <Button label="New customer" :disabled="creating" @click="creating = true" />
    </header>

    <section v-if="creating" class="panel" aria-label="New customer">
      <CustomerForm @saved="saved" @cancel="creating = false" />
    </section>

    <PrimeDataTable v-if="loading" :value="SKELETON" data-key="id" aria-busy="true">
      <Column header="Name"><template #body><span class="skeleton" /></template></Column>
      <Column header="Type"><template #body><span class="skeleton" /></template></Column>
      <Column header="Phone"><template #body><span class="skeleton" /></template></Column>
      <Column header="Email"><template #body><span class="skeleton" /></template></Column>
    </PrimeDataTable>
    <Banner v-else-if="loadError" variant="danger" :message="loadError" :action="{ label: 'Retry' }" @action="load" />
    <div v-else-if="total === 0 && !creating">
      <EmptyState
        :title="searching ? 'No customers match.' : 'No customers yet.'"
        :action="{ label: 'New customer' }"
        @action="creating = true"
      />
    </div>
    <template v-else-if="total > 0">
      <PrimeDataTable :value="items" data-key="id" class="table" @row-click="open">
        <Column field="name" header="Name" />
        <Column header="Type"><template #body="{ data }"><span class="tag">{{ kindLabel(data.kind) }}</span></template></Column>
        <Column field="phone" header="Phone" />
        <Column field="email" header="Email" />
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
.panel {
  margin: var(--p-graphite-spacing-3) 0;
}
.pager {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: var(--p-graphite-spacing-2);
  margin-top: var(--p-graphite-spacing-3);
}
.tag {
  border: 1px solid var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-sm);
  padding: 0 var(--p-graphite-spacing-2);
  font-size: var(--p-graphite-typography-caption-font-size);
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

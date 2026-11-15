<script setup lang="ts">
import Button from 'primevue/button'
import Column from 'primevue/column'
import PrimeDataTable from 'primevue/datatable'
import InputText from 'primevue/inputtext'
import { computed, ref, watch } from 'vue'

import Banner from './Banner.vue'
import EmptyState from './EmptyState.vue'
import { PAGE_SIZE, type DataTableColumn, type DataTableRow } from './types'

const props = withDefaults(
  defineProps<{
    columns: DataTableColumn[]
    rows: DataTableRow[]
    /** Key holding an ISO-8601 timestamp; rows are ordered by it. */
    sortKey: string
    sortDirection?: 'asc' | 'desc'
    loading?: boolean
    error?: string
  }>(),
  { sortDirection: 'desc', loading: false, error: undefined },
)
const emit = defineEmits<{ 'row-click': [id: string]; retry: [] }>()

const query = ref('')
const page = ref(1)
const searchable = computed(() => props.columns.filter((c) => c.searchable))
const hasSearch = computed(() => searchable.value.length > 0)

const filtered = computed(() => {
  const q = query.value.trim().toLowerCase()
  const list = q
    ? props.rows.filter((r) => searchable.value.some((c) => String(r[c.key] ?? '').toLowerCase().includes(q)))
    : props.rows
  const dir = props.sortDirection === 'asc' ? 1 : -1
  const time = (r: DataTableRow) => {
    const t = Date.parse(String(r[props.sortKey] ?? ''))
    return Number.isNaN(t) ? 0 : t
  }
  return [...list].sort((a, b) => (time(a) - time(b)) * dir)
})

const total = computed(() => filtered.value.length)
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / PAGE_SIZE)))
const start = computed(() => (page.value - 1) * PAGE_SIZE)
const visible = computed(() => filtered.value.slice(start.value, start.value + PAGE_SIZE))
const pages = computed(() => Array.from({ length: pageCount.value }, (_, i) => i + 1))
const SKELETON_ROWS = Array.from({ length: 8 }, (_, i) => ({ id: `skeleton-${i}` }))

watch(query, () => {
  page.value = 1
})
watch(pageCount, (n) => {
  if (page.value > n) page.value = n
})

// Rows are keyboard-operable: focusable, Enter or Space acts like a click.
const tablePt = {
  bodyRow: ({ context }: { context: { index: number } }) => ({
    tabindex: 0,
    onKeydown: (e: KeyboardEvent) => {
      if (e.target !== e.currentTarget || (e.key !== 'Enter' && e.key !== ' ')) return
      e.preventDefault()
      const row = visible.value[context.index]
      if (row) emit('row-click', row.id)
    },
  }),
}

function onRowClick(e: { data: DataTableRow }) {
  emit('row-click', e.data.id)
}
</script>

<template>
  <div class="data-table">
    <div v-if="hasSearch && !props.loading && !props.error" class="dt-search">
      <InputText v-model="query" class="dt-search-input" placeholder="Search" aria-label="Search" />
      <span class="dt-count" aria-live="polite">{{ total }} {{ total === 1 ? 'result' : 'results' }}</span>
    </div>

    <PrimeDataTable v-if="props.loading" :value="SKELETON_ROWS" data-key="id" class="dt-loading" aria-busy="true">
      <Column v-for="c in props.columns" :key="c.key" :header="c.header">
        <template #body><span class="dt-skeleton" /></template>
      </Column>
    </PrimeDataTable>

    <PrimeDataTable v-else-if="props.error" :value="[]" data-key="id">
      <Column v-for="c in props.columns" :key="c.key" :header="c.header" />
      <template #empty>
        <Banner variant="danger" :message="props.error" :action="{ label: 'Retry' }" @action="emit('retry')" />
      </template>
    </PrimeDataTable>

    <div v-else-if="total === 0" class="dt-empty"><slot name="empty"><EmptyState title="Nothing to show." /></slot></div>

    <template v-else>
      <PrimeDataTable :value="visible" data-key="id" class="dt-table" :pt="tablePt" @row-click="onRowClick">
        <Column v-for="c in props.columns" :key="c.key" :field="c.key" :header="c.header">
          <template #body="{ data }">
            <slot :name="`cell-${c.key}`" :row="data" :value="data[c.key]">
              <span :class="{ 'dt-mono': c.mono }">{{ data[c.key] }}</span>
            </slot>
          </template>
        </Column>
      </PrimeDataTable>

      <nav v-if="total > PAGE_SIZE" class="dt-pager" aria-label="Pagination">
        <span class="dt-range">Rows {{ start + 1 }}-{{ Math.min(start + PAGE_SIZE, total) }} of {{ total }}</span>
        <Button label="Previous" severity="secondary" size="small" :disabled="page <= 1" @click="page--" />
        <Button
          v-for="n in pages"
          :key="n"
          :label="String(n)"
          severity="secondary"
          size="small"
          :class="{ 'dt-page-current': n === page }"
          :aria-current="n === page ? 'page' : undefined"
          @click="page = n"
        />
        <Button label="Next" severity="secondary" size="small" :disabled="page >= pageCount" @click="page++" />
      </nav>
    </template>
  </div>
</template>

<style scoped>
.data-table {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-3);
}
.dt-search {
  display: flex;
  align-items: center;
  gap: var(--p-graphite-spacing-3);
}
.dt-count,
.dt-range {
  color: var(--p-graphite-muted);
  font-size: var(--p-graphite-typography-caption-font-size);
}
.dt-pager {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: var(--p-graphite-spacing-2);
}
.dt-range {
  margin-right: var(--p-graphite-spacing-2);
}
.dt-page-current,
.dt-page-current:not(:disabled):hover {
  background: var(--p-graphite-accent-tint);
  border-color: var(--p-graphite-accent);
  color: var(--p-graphite-text);
}
.dt-mono {
  font-family: var(--p-graphite-typography-mono-strong-font-family);
  font-size: var(--p-graphite-typography-mono-strong-font-size);
  font-weight: var(--p-graphite-typography-mono-strong-font-weight);
}
.dt-skeleton {
  display: block;
  width: 60%;
  height: var(--p-graphite-spacing-3);
  border-radius: var(--p-graphite-radii-sm);
  background: var(--p-graphite-border);
}
.dt-table :deep(tbody > tr) {
  cursor: pointer;
}
.data-table :deep(th) {
  color: var(--p-graphite-muted);
  background: var(--p-graphite-bg);
  font-size: var(--p-graphite-typography-label-font-size);
  font-weight: var(--p-graphite-typography-label-font-weight);
  letter-spacing: var(--p-graphite-typography-label-letter-spacing);
  text-transform: uppercase;
  text-align: left;
  border-bottom: 1px solid var(--p-graphite-border);
}
.data-table :deep(td) {
  border-bottom: 1px solid var(--p-graphite-border);
}
</style>

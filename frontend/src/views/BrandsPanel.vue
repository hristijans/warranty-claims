<script setup lang="ts">
import Button from 'primevue/button'
import InputText from 'primevue/inputtext'
import { computed, onMounted, ref } from 'vue'

import {
  createBrand,
  deleteBrand,
  fieldMessage,
  inUse,
  listBrands,
  newIdempotencyKey,
  updateBrand,
  type Brand,
} from '@/api/brands'
import Banner from '@/components/Banner.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import DataTable from '@/components/DataTable.vue'
import EmptyState from '@/components/EmptyState.vue'

const columns = [
  { key: 'name', header: 'Name', searchable: true },
  { key: 'created_at', header: 'Created' },
  { key: 'actions', header: '' },
]

const brands = ref<Brand[]>([])
const loading = ref(true)
const loadError = ref<string>()

async function load() {
  loading.value = true
  loadError.value = undefined
  const res = await listBrands()
  if (res.ok) brands.value = res.result
  else loadError.value = res.error.message
  loading.value = false
}
onMounted(load)

const rows = computed(() => brands.value.map((b) => ({ ...b })))
const formatTime = (iso: string) => {
  const t = new Date(iso)
  return Number.isNaN(t.getTime()) ? iso : t.toLocaleString()
}

// Inline create/edit panel. editingId null means create.
const panelOpen = ref(false)
const editingId = ref<string | null>(null)
const name = ref('')
const saving = ref(false)
const nameError = ref<string>()
const saveError = ref<string>()
let attempt: { name: string; key: string } | null = null

function openCreate() {
  if (saving.value) return
  panelOpen.value = true
  editingId.value = null
  name.value = ''
  resetPanelState()
}
function openEdit(id: string) {
  if (saving.value) return
  const brand = brands.value.find((b) => b.id === id)
  if (!brand) return
  panelOpen.value = true
  editingId.value = id
  name.value = brand.name
  resetPanelState()
}
function resetPanelState() {
  nameError.value = undefined
  saveError.value = undefined
  attempt = null
  notice.value = undefined
}
function closePanel() {
  if (saving.value) return
  panelOpen.value = false
  resetPanelState()
}

async function save() {
  if (saving.value) return
  // The same attempt (same value) keeps its key so a Retry is idempotent; a changed value is a new attempt.
  if (!attempt || attempt.name !== name.value) attempt = { name: name.value, key: newIdempotencyKey() }
  const { key } = attempt
  saving.value = true
  nameError.value = undefined
  saveError.value = undefined
  const id = editingId.value
  const res = id === null ? await createBrand(name.value, key) : await updateBrand(id, name.value, key)
  saving.value = false
  if (res.ok) {
    const saved = res.result
    if (id === null) brands.value = [{ ...saved, in_use_count: 0 }, ...brands.value]
    else brands.value = brands.value.map((b) => (b.id === id ? { ...b, name: saved.name } : b))
    panelOpen.value = false
    attempt = null
    return
  }
  const message = fieldMessage(res.error, 'name')
  if (res.error.code === 'Validation') {
    nameError.value = message ?? res.error.message
    attempt = null
  } else {
    saveError.value = res.error.message
  }
}

// Delete flow.
const notice = ref<string>()
const deleteTarget = ref<Brand | null>(null)
const deleteError = ref<string>()
let deleteKey: string | null = null

const inUseMessage = (count: number, things: string) => `In use by ${count} ${things}. Archive or reassign first.`

function askDelete(brand: Brand) {
  notice.value = undefined
  if (brand.in_use_count > 0) {
    notice.value = inUseMessage(brand.in_use_count, 'battery types')
    return
  }
  deleteKey = newIdempotencyKey()
  deleteError.value = undefined
  deleteTarget.value = brand
}

async function confirmDelete() {
  const target = deleteTarget.value
  if (!target || !deleteKey) return
  const res = await deleteBrand(target.id, deleteKey)
  if (res.ok) {
    brands.value = brands.value.filter((b) => b.id !== target.id)
    if (editingId.value === target.id) closePanel()
    deleteTarget.value = null
    return
  }
  const used = inUse(res.error)
  if (used) {
    notice.value = inUseMessage(used.count, used.things)
    deleteTarget.value = null
    return
  }
  deleteError.value = res.error.message
  throw new Error(res.error.message)
}

const dialogOpen = computed({
  get: () => deleteTarget.value !== null,
  set: (v: boolean) => {
    if (!v) deleteTarget.value = null
  },
})
const dialogMessage = computed(() =>
  deleteError.value ? `${deleteError.value} Try again or cancel.` : 'This cannot be undone.',
)
</script>

<template>
  <section class="brands">
    <header class="brands-header">
      <h2 class="brands-title">Brands</h2>
      <Button label="Add brand" :disabled="loading" @click="openCreate" />
    </header>

    <Banner v-if="notice" variant="warning" :message="notice" />

    <form v-if="panelOpen" class="brand-panel" novalidate @submit.prevent="save">
      <label class="brand-field">
        <span class="brand-label">{{ editingId === null ? 'New brand' : 'Edit brand' }}</span>
        <InputText
          v-model="name"
          name="name"
          aria-label="Brand name"
          :invalid="!!nameError"
          :aria-invalid="!!nameError"
          :aria-describedby="nameError ? 'brand-name-error' : undefined"
          autofocus
        />
        <small v-if="nameError" id="brand-name-error" class="brand-error" role="alert">{{ nameError }}</small>
      </label>
      <Banner
        v-if="saveError"
        variant="danger"
        :message="saveError"
        :action="{ label: 'Retry' }"
        @action="save"
      />
      <div class="brand-actions">
        <Button type="button" label="Cancel" severity="secondary" :disabled="saving" @click="closePanel" />
        <Button type="submit" :label="saving ? 'Saving...' : 'Save'" :disabled="saving" :aria-busy="saving" />
      </div>
    </form>

    <DataTable
      :columns="columns"
      :rows="rows"
      sort-key="created_at"
      :loading="loading"
      :error="loadError"
      @row-click="openEdit"
      @retry="load"
    >
      <template #cell-created_at="{ row }">{{ formatTime(String(row.created_at)) }}</template>
      <template #cell-actions="{ row }">
        <Button
          label="Delete"
          severity="danger"
          text
          size="small"
          class="brand-delete"
          :aria-label="`Delete ${row.name}`"
          @click.stop="askDelete(row as unknown as Brand)"
          @keydown.stop
        />
      </template>
      <template #empty>
        <EmptyState
          v-if="brands.length === 0"
          title="No brands yet."
          :action="{ label: 'Add brand' }"
          @action="openCreate"
        />
        <EmptyState v-else title="No brands match your search." />
      </template>
    </DataTable>

    <ConfirmDialog
      v-model:open="dialogOpen"
      :title="`Delete ${deleteTarget?.name ?? ''}?`"
      :message="dialogMessage"
      action-label="Delete"
      destructive
      :action="confirmDelete"
    />
  </section>
</template>

<style scoped>
.brands {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-3);
}
.brands-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.brands-header h2 {
  margin: 0;
}
.brand-panel {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-3);
  padding: var(--p-graphite-spacing-4);
  background: var(--p-graphite-surface);
  border: 1px solid var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-md);
}
.brand-field {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-1);
}
.brand-label {
  color: var(--p-graphite-muted);
}
.brand-error {
  color: var(--p-graphite-danger);
}
.brand-actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--p-graphite-spacing-2);
}
.brand-delete {
  padding-block: 0;
}
</style>

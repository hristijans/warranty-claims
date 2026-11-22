<script setup lang="ts">
import Button from 'primevue/button'
import InputText from 'primevue/inputtext'
import Select from 'primevue/select'
import { computed, onMounted, ref } from 'vue'

import {
  createBatteryType,
  deleteBatteryType,
  fieldMessage,
  inUse,
  listBatteryTypes,
  listCategories,
  newIdempotencyKey,
  updateBatteryType,
  type BatteryType,
  type BatteryTypeUpdate,
  type Category,
} from '@/api/batteryTypes'
import { listBrands, type Brand } from '@/api/brands'
import Banner from '@/components/Banner.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import DataTable from '@/components/DataTable.vue'
import EmptyState from '@/components/EmptyState.vue'

const columns = [
  { key: 'name', header: 'Name', searchable: true },
  { key: 'brand_name', header: 'Brand', searchable: true },
  { key: 'category_name', header: 'Category', searchable: true },
  { key: 'actions', header: '' },
]

const types = ref<BatteryType[]>([])
const brands = ref<Brand[]>([])
const categories = ref<Category[]>([])
const loading = ref(true)
const loadError = ref<string>()

async function load() {
  loading.value = true
  loadError.value = undefined
  const [t, b, c] = await Promise.all([listBatteryTypes(), listBrands(), listCategories()])
  if (t.ok && b.ok && c.ok) {
    types.value = t.result
    brands.value = b.result
    categories.value = c.result
  } else {
    const failed = [t, b, c].find((r) => !r.ok)
    loadError.value = failed && !failed.ok ? failed.error.message : 'Could not load battery types.'
  }
  loading.value = false
}
onMounted(load)

const brandName = (id: string) => brands.value.find((b) => b.id === id)?.name ?? 'Unknown brand'
const categoryName = (id: string) => categories.value.find((c) => c.id === id)?.name ?? 'Unknown Category'
const rows = computed(() =>
  types.value.map((t) => ({ ...t, brand_name: brandName(t.brand_id), category_name: categoryName(t.category_id) })),
)

// Inline create/edit panel. editingId null means create.
const panelOpen = ref(false)
const editingId = ref<string | null>(null)
const name = ref('')
const brandId = ref<string | null>(null)
const categoryId = ref<string | null>(null)
const saving = ref(false)
const nameError = ref<string>()
const brandError = ref<string>()
const categoryError = ref<string>()
const saveError = ref<string>()
let attempt: { sig: string; key: string } | null = null

function openCreate() {
  if (saving.value) return
  panelOpen.value = true
  editingId.value = null
  name.value = ''
  brandId.value = null
  categoryId.value = null
  resetPanelState()
}
function openEdit(id: string) {
  if (saving.value) return
  const t = types.value.find((x) => x.id === id)
  if (!t) return
  panelOpen.value = true
  editingId.value = id
  name.value = t.name
  brandId.value = t.brand_id
  categoryId.value = t.category_id
  resetPanelState()
}
function resetPanelState() {
  nameError.value = undefined
  brandError.value = undefined
  categoryError.value = undefined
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
  nameError.value = brandError.value = categoryError.value = saveError.value = undefined
  if (!brandId.value) brandError.value = 'Choose a brand.'
  if (!categoryId.value) categoryError.value = 'Choose a Category.'
  if (!brandId.value || !categoryId.value) return
  const id = editingId.value
  const current = id === null ? undefined : types.value.find((x) => x.id === id)
  if (id !== null && !current) {
    saveError.value = 'This battery type no longer exists.'
    return
  }
  const sig = JSON.stringify([name.value, brandId.value, categoryId.value])
  // The same attempt keeps its key so a Retry is idempotent; changed values are a new attempt.
  if (!attempt || attempt.sig !== sig) attempt = { sig, key: newIdempotencyKey() }
  const { key } = attempt
  saving.value = true
  let res
  if (id === null || !current) {
    res = await createBatteryType({ name: name.value, brand_id: brandId.value, category_id: categoryId.value }, key)
  } else {
    // Only send a brand or Category that actually changed; a rename must stay allowed.
    const body: BatteryTypeUpdate = { name: name.value }
    if (brandId.value !== current.brand_id) body.brand_id = brandId.value
    if (categoryId.value !== current.category_id) body.category_id = categoryId.value
    res = await updateBatteryType(id, body, key)
  }
  saving.value = false
  if (res.ok) {
    const saved = res.result
    if (id === null) types.value = [{ ...saved, in_use_count: 0 }, ...types.value]
    else types.value = types.value.map((x) => (x.id === id ? { ...x, ...saved } : x))
    panelOpen.value = false
    attempt = null
    return
  }
  const used = inUse(res.error)
  if (used) {
    notice.value = inUseMessage(used.count, used.things)
    attempt = null
    return
  }
  if (res.error.code === 'Validation') {
    brandError.value = fieldMessage(res.error, 'brand_id')
    categoryError.value = fieldMessage(res.error, 'category_id')
    nameError.value = fieldMessage(res.error, 'name') ?? (brandError.value || categoryError.value ? undefined : res.error.message)
    attempt = null
  } else {
    saveError.value = res.error.message
  }
}

// Delete flow.
const notice = ref<string>()
const deleteTarget = ref<BatteryType | null>(null)
const deleteError = ref<string>()
let deleteKey: string | null = null

const inUseMessage = (count: number, things: string) => `In use by ${count} ${things}. Archive or reassign first.`

function askDelete(t: BatteryType) {
  notice.value = undefined
  if (t.in_use_count > 0) {
    notice.value = inUseMessage(t.in_use_count, 'things')
    return
  }
  deleteKey = newIdempotencyKey()
  deleteError.value = undefined
  deleteTarget.value = t
}

async function confirmDelete() {
  const target = deleteTarget.value
  if (!target || !deleteKey) return
  const res = await deleteBatteryType(target.id, deleteKey)
  if (res.ok) {
    types.value = types.value.filter((x) => x.id !== target.id)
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
const noBrands = computed(() => !loading.value && !loadError.value && brands.value.length === 0)
</script>

<template>
  <section class="types">
    <header class="types-header">
      <h2 class="types-title">Battery types</h2>
      <Button label="Add battery type" :disabled="loading || !!loadError || noBrands" @click="openCreate" />
    </header>

    <Banner v-if="notice" variant="warning" :message="notice" />

    <form v-if="panelOpen" class="type-panel" novalidate @submit.prevent="save">
      <span class="type-label">{{ editingId === null ? 'New battery type' : 'Edit battery type' }}</span>
      <label class="type-field">
        <span class="type-label">Name</span>
        <InputText
          v-model="name"
          name="name"
          aria-label="Battery type name"
          :invalid="!!nameError"
          :aria-invalid="!!nameError"
          :aria-describedby="nameError ? 'type-name-error' : undefined"
          autofocus
        />
        <small v-if="nameError" id="type-name-error" class="type-error" role="alert">{{ nameError }}</small>
      </label>
      <div class="type-field">
        <span class="type-label">Brand</span>
        <Select
          v-model="brandId"
          :options="brands"
          option-label="name"
          option-value="id"
          placeholder="Choose a brand"
          name="brand_id"
          aria-label="Brand"
          :invalid="!!brandError"
        />
        <small v-if="brandError" class="type-error type-brand-error" role="alert">{{ brandError }}</small>
      </div>
      <div class="type-field">
        <span class="type-label">Category</span>
        <Select
          v-model="categoryId"
          :options="categories"
          option-label="name"
          option-value="id"
          placeholder="Choose a Category"
          name="category_id"
          aria-label="Category"
          :invalid="!!categoryError"
        />
        <small v-if="categoryError" class="type-error type-category-error" role="alert">{{ categoryError }}</small>
      </div>
      <Banner v-if="saveError" variant="danger" :message="saveError" :action="{ label: 'Retry' }" @action="save" />
      <div class="type-actions">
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
      <template #cell-actions="{ row }">
        <Button
          label="Delete"
          severity="danger"
          text
          size="small"
          class="type-delete"
          :aria-label="`Delete ${row.name}`"
          @click.stop="askDelete(row as unknown as BatteryType)"
          @keydown.stop
        />
      </template>
      <template #empty>
        <p v-if="noBrands" class="type-muted">Add a brand first.</p>
        <EmptyState
          v-else-if="types.length === 0"
          title="No battery types yet."
          :action="{ label: 'Add battery type' }"
          @action="openCreate"
        />
        <EmptyState v-else title="No battery types match your search." />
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
.types {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-3);
}
.types-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.types-header h2 {
  margin: 0;
}
.type-panel {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-3);
  padding: var(--p-graphite-spacing-4);
  background: var(--p-graphite-surface);
  border: 1px solid var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-md);
}
.type-field {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-1);
}
.type-label,
.type-muted {
  color: var(--p-graphite-muted);
}
.type-muted {
  margin: 0;
  padding: var(--p-graphite-spacing-6);
  text-align: center;
}
.type-error {
  color: var(--p-graphite-danger);
}
.type-actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--p-graphite-spacing-2);
}
.type-delete {
  padding-block: 0;
}
</style>

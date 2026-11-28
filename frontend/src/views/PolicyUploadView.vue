<script setup lang="ts">
import Button from 'primevue/button'
import Select from 'primevue/select'
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'

import { listBatteryTypes, type BatteryType } from '@/api/batteryTypes'
import { listBrands, type Brand } from '@/api/brands'
import { createUpload, fieldMessage, MAX_PDF_BYTES, newIdempotencyKey } from '@/api/policies'
import Banner from '@/components/Banner.vue'
import FileDrop from '@/components/FileDrop.vue'

const router = useRouter()
const brands = ref<Brand[]>([])
const types = ref<BatteryType[]>([])
const loadError = ref<string>()
const loading = ref(true)

async function load() {
  loading.value = true
  loadError.value = undefined
  const [b, t] = await Promise.all([listBrands(), listBatteryTypes()])
  if (b.ok && t.ok) {
    brands.value = b.result
    types.value = t.result
  } else loadError.value = (!b.ok ? b.error : !t.ok ? t.error : undefined)?.message ?? 'Could not load.'
  loading.value = false
}
onMounted(load)

const brandId = ref<string | null>(null)
const selected = ref<string[]>([])
const file = ref<File | null>(null)
const brandTypes = computed(() => types.value.filter((t) => t.brand_id === brandId.value))
const allSelected = computed(() => brandTypes.value.length > 0 && selected.value.length === brandTypes.value.length)
const mixedCategories = computed(
  () => new Set(brandTypes.value.filter((t) => selected.value.includes(t.id)).map((t) => t.category_id)).size > 1,
)
const canSubmit = computed(
  () => !!brandId.value && selected.value.length > 0 && !!file.value && !mixedCategories.value,
)

watch(brandId, () => {
  selected.value = []
  failed.value = false
  typeError.value = fileError.value = undefined
})
function toggleAll(on: boolean) {
  selected.value = on ? brandTypes.value.map((t) => t.id) : []
}

const sending = ref(false)
const failed = ref(false)
const typeError = ref<string>()
const fileError = ref<string>()
let attempt: { sig: string; key: string } | null = null

async function submit() {
  if (!canSubmit.value || sending.value || !brandId.value || !file.value) return
  const chosen = file.value
  // The same inputs keep their key so Retry is idempotent; changed inputs are a new attempt.
  const sig = JSON.stringify([brandId.value, [...selected.value].sort(), chosen.name, chosen.size, chosen.lastModified])
  if (!attempt || attempt.sig !== sig) attempt = { sig, key: newIdempotencyKey() }
  sending.value = true
  failed.value = false
  typeError.value = fileError.value = undefined
  const res = await createUpload(brandId.value, selected.value, chosen, attempt.key)
  sending.value = false
  if (res.ok) {
    attempt = null
    // Stay busy until the navigation settles so a second click cannot upload twice.
    sending.value = true
    await router.push('/policies')
    return
  }
  if (res.error.code === 'Validation') {
    attempt = null
    typeError.value = fieldMessage(res.error, 'battery_type_ids') ?? fieldMessage(res.error, 'brand_id')
    fileError.value = fieldMessage(res.error, 'file')
    if (!typeError.value && !fileError.value) typeError.value = res.error.message
  } else {
    failed.value = true
    if (res.error.code !== 'Transient') attempt = null
  }
}
</script>

<template>
  <main class="screen">
    <h1>Upload policy</h1>
    <Banner v-if="loadError" variant="danger" :message="loadError" :action="{ label: 'Retry' }" @action="load" />
    <form v-else class="form" @submit.prevent="submit">
      <label class="field">
        <span class="label">Brand</span>
        <Select
          v-model="brandId"
          :options="brands"
          option-label="name"
          option-value="id"
          placeholder="Choose a brand"
          name="brand_id"
          aria-label="Brand"
          :loading="loading"
          :disabled="sending"
        />
      </label>

      <fieldset class="field" :disabled="sending || !brandId">
        <legend class="label">Battery types</legend>
        <p v-if="!brandId" class="hint">Choose a brand first.</p>
        <p v-else-if="!brandTypes.length" class="hint">This brand has no battery types.</p>
        <template v-else>
          <label class="check"><input type="checkbox" :checked="allSelected" @change="toggleAll(($event.target as HTMLInputElement).checked)" /> Select all types</label>
          <label v-for="t in brandTypes" :key="t.id" class="check">
            <input v-model="selected" type="checkbox" name="battery_type_ids" :value="t.id" /> {{ t.name }}
          </label>
        </template>
        <p v-if="mixedCategories" class="error" role="alert">Battery types must share one category.</p>
        <p v-if="typeError" class="error" role="alert">{{ typeError }}</p>
      </fieldset>

      <div class="field">
        <span class="label">Policy PDF</span>
        <FileDrop
          accept=".pdf,application/pdf"
          type-label="PDF"
          :max-bytes="MAX_PDF_BYTES"
          :file="file"
          :busy="sending"
          :failed="failed"
          @select="((file = $event), (failed = false), (fileError = undefined))"
          @clear="((file = null), (failed = false))"
          @retry="submit"
        />
        <p v-if="fileError" class="error" role="alert">{{ fileError }}</p>
      </div>

      <div class="actions">
        <Button type="submit" :label="sending ? 'Uploading...' : 'Upload'" :disabled="!canSubmit || sending" />
        <Button label="Cancel" severity="secondary" type="button" :disabled="sending" @click="router.push('/policies')" />
      </div>
    </form>
  </main>
</template>

<style scoped>
.screen {
  padding: var(--p-graphite-spacing-6);
  max-width: 40rem;
}
.form {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-4);
}
.field {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-2);
  border: 0;
  padding: 0;
  margin: 0;
}
.label {
  font-weight: 600;
}
.check {
  display: flex;
  align-items: center;
  gap: var(--p-graphite-spacing-2);
}
.hint {
  margin: 0;
  color: var(--p-graphite-muted);
}
.error {
  margin: 0;
  color: var(--p-graphite-danger);
}
.actions {
  display: flex;
  gap: var(--p-graphite-spacing-2);
}
</style>

<script setup lang="ts">
import Button from 'primevue/button'
import InputText from 'primevue/inputtext'
import Select from 'primevue/select'
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'

import { listBatteryTypes, listCategories, type BatteryType, type Category } from '@/api/batteryTypes'
import { listBrands, type Brand } from '@/api/brands'
import { admitClaim, fieldMessage, newIdempotencyKey, policyCovered, serialCount } from '@/api/claims'
import type { Customer } from '@/api/customers'
import Banner from '@/components/Banner.vue'
import CustomerLookup from '@/components/CustomerLookup.vue'
import PhotoUpload from '@/components/PhotoUpload.vue'

const router = useRouter()
const categories = ref<Category[]>([])
const brands = ref<Brand[]>([])
const types = ref<BatteryType[]>([])
const loading = ref(true)
const loadError = ref<string>()

async function load() {
  loading.value = true
  loadError.value = undefined
  const [c, b, t] = await Promise.all([listCategories(), listBrands(), listBatteryTypes()])
  if (c.ok && b.ok && t.ok) {
    categories.value = c.result
    brands.value = b.result
    types.value = t.result
  } else loadError.value = (!c.ok ? c.error : !b.ok ? b.error : !t.ok ? t.error : undefined)?.message ?? 'Could not load.'
  loading.value = false
}
onMounted(load)

const categoryId = ref<string | null>(null)
const brandId = ref<string | null>(null)
const typeId = ref<string | null>(null)
const serial = ref('')
const purchased = ref('')
const customer = ref<Customer | null>(null)
const photoId = ref<string | null>(null)
const photoBusy = ref(false)

const typeOptions = computed(() =>
  types.value.filter((t) => t.brand_id === brandId.value && t.category_id === categoryId.value),
)
const notSetUp = computed(
  () =>
    !loading.value &&
    !loadError.value &&
    (brands.value.length === 0 || (!!brandId.value && !!categoryId.value && typeOptions.value.length === 0)),
)
watch([categoryId, brandId], () => {
  typeId.value = null
})

// Does the pair have an Active policy? Asked whenever the pair changes.
const covered = ref<boolean | null>(null)
const coverError = ref<string>()
let coverGen = 0
async function checkCover() {
  const b = brandId.value
  const t = typeId.value
  covered.value = null
  coverError.value = undefined
  if (!b || !t) return
  const mine = ++coverGen
  coverError.value = undefined
  const res = await policyCovered(b, t)
  if (mine !== coverGen) return
  if (res.ok) covered.value = res.result.covered
  else coverError.value = res.error.message
}
watch([brandId, typeId], checkCover)
const pairNames = computed(
  () => `${brands.value.find((b) => b.id === brandId.value)?.name ?? ''} / ${types.value.find((t) => t.id === typeId.value)?.name ?? ''}`,
)

// Repeat serials on the brand are allowed; only the count is shown.
const repeats = ref(0)
let serialGen = 0
async function checkSerial() {
  const s = serial.value.trim()
  const mine = ++serialGen
  repeats.value = 0
  if (!s || !brandId.value) return
  const res = await serialCount(brandId.value, s)
  if (mine === serialGen && res.ok) repeats.value = res.result.count
}
watch(brandId, checkSerial)

// Local calendar date; the server applies the shop's own zone and has the final say.
const now = new Date()
const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
const canAdmit = computed(
  () =>
    !!typeId.value && !!serial.value.trim() && !!purchased.value && !!customer.value && covered.value === true && !photoBusy.value,
)

const saving = ref(false)
const saveError = ref<string>()
const errors = ref<Record<string, string>>({})
let attempt: { sig: string; key: string } | null = null

async function admit() {
  if (!canAdmit.value || saving.value || !brandId.value || !typeId.value || !customer.value) return
  const body = {
    brand_id: brandId.value,
    battery_type_id: typeId.value,
    serial_number: serial.value,
    purchase_date: purchased.value,
    customer_id: customer.value.id,
    photo_id: photoId.value,
  }
  const sig = JSON.stringify(body)
  if (!attempt || attempt.sig !== sig) attempt = { sig, key: newIdempotencyKey() }
  saving.value = true
  saveError.value = undefined
  errors.value = {}
  const res = await admitClaim(body, attempt.key)
  saving.value = false
  if (res.ok) {
    attempt = null
    void router.push(`/claims/${res.result.id}`)
    return
  }
  if (res.error.code === 'Validation') {
    attempt = null
    const placed: Record<string, string> = {}
    for (const f of ['serial_number', 'purchase_date', 'customer_id', 'battery_type_id', 'photo_id']) {
      const m = fieldMessage(res.error, f)
      if (m) placed[f] = m
    }
    if (placed.photo_id) photoId.value = null
    if (Object.keys(placed).length) errors.value = placed
    else saveError.value = res.error.message
  } else {
    saveError.value = res.error.message
    if (res.error.code !== 'Transient') attempt = null
  }
}
</script>

<template>
  <main class="screen">
    <header class="head"><h1>New claim</h1></header>
    <Banner v-if="loadError" variant="danger" :message="loadError" :action="{ label: 'Retry' }" @action="load" />
    <Banner v-if="notSetUp" variant="warning" message="Brand or type not set up. Ask an admin to add it." />
    <form class="form" novalidate @submit.prevent="admit">
      <label class="field">
        <span class="label">Category</span>
        <Select v-model="categoryId" :options="categories" option-label="name" option-value="id" aria-label="Category" placeholder="Choose a category" :disabled="loading" />
      </label>
      <label class="field">
        <span class="label">Brand</span>
        <Select v-model="brandId" :options="brands" option-label="name" option-value="id" aria-label="Brand" placeholder="Choose a brand" :disabled="loading" />
      </label>
      <label class="field">
        <span class="label">Battery type</span>
        <Select v-model="typeId" :options="typeOptions" option-label="name" option-value="id" aria-label="Battery type" placeholder="Choose a battery type" :disabled="!brandId || !categoryId" />
        <small v-if="errors.battery_type_id" class="error" role="alert">{{ errors.battery_type_id }}</small>
      </label>
      <Banner v-if="coverError" variant="danger" :message="coverError" :action="{ label: 'Retry' }" @action="checkCover" />
      <Banner v-if="covered === false" variant="warning" :message="`No active policy for ${pairNames}. Ask an admin to approve one.`" />

      <label class="field">
        <span class="label">Serial number</span>
        <InputText v-model="serial" class="mono" aria-label="Serial number" maxlength="100" :invalid="!!errors.serial_number" @blur="checkSerial" />
        <small v-if="errors.serial_number" class="error" role="alert">{{ errors.serial_number }}</small>
      </label>
      <Banner v-if="repeats > 0" variant="info" :message="`This serial number already has ${repeats} claim(s).`" />

      <label class="field">
        <span class="label">Purchase date</span>
        <input v-model="purchased" class="date" type="date" aria-label="Purchase date" :max="today" />
        <small v-if="errors.purchase_date" class="error" role="alert">{{ errors.purchase_date }}</small>
      </label>

      <div class="field">
        <span class="label">Customer</span>
        <CustomerLookup v-model="customer" />
        <small v-if="errors.customer_id" class="error" role="alert">{{ errors.customer_id }}</small>
      </div>

      <div class="field">
        <span class="label">Photo (optional)</span>
        <PhotoUpload v-model="photoId" v-model:incomplete="photoBusy" />
        <small v-if="errors.photo_id" class="error" role="alert">{{ errors.photo_id }}</small>
      </div>

      <Banner v-if="saveError" variant="danger" :message="saveError" :action="{ label: 'Retry' }" @action="admit" />
      <div class="actions">
        <Button type="submit" :label="saving ? 'Admitting...' : 'Admit claim'" :disabled="!canAdmit || saving" :aria-busy="saving" />
      </div>
    </form>
  </main>
</template>

<style scoped>
.form {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-3);
  max-width: 520px;
}
.field {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-1);
}
.label {
  color: var(--p-graphite-muted);
  font-size: var(--p-graphite-typography-label-font-size);
  text-transform: uppercase;
  letter-spacing: var(--p-graphite-typography-label-letter-spacing);
}
.error {
  color: var(--p-graphite-danger);
}
.mono {
  font-family: var(--p-graphite-typography-mono-strong-font-family);
}
.date {
  height: var(--p-graphite-spacing-row-height);
  padding: 0 var(--p-graphite-spacing-2);
  background: var(--p-graphite-surface);
  color: var(--p-graphite-text);
  border: 1px solid var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-sm);
  color-scheme: dark;
}
.actions {
  display: flex;
  justify-content: flex-end;
}
</style>

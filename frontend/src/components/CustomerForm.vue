<script setup lang="ts">
import Button from 'primevue/button'
import InputText from 'primevue/inputtext'
import Textarea from 'primevue/textarea'
import { computed, reactive, ref } from 'vue'

import {
  createCustomer,
  fieldMessage,
  newIdempotencyKey,
  updateCustomer,
  type Customer,
  type CustomerFields,
  type CustomerKind,
} from '@/api/customers'

import Banner from './Banner.vue'

/** Create or edit a customer. Also embedded by the claim admission lookup. */
const props = withDefaults(defineProps<{ customer?: Customer | null; initialName?: string }>(), {
  customer: null,
  initialName: '',
})
const emit = defineEmits<{ saved: [customer: Customer]; cancel: [] }>()

const editing = computed(() => props.customer !== null)
const kind = ref<CustomerKind>(props.customer?.kind ?? 'person')
const form = reactive<CustomerFields>({
  name: props.customer?.name ?? props.initialName,
  contact_person: props.customer?.contact_person ?? '',
  phone: props.customer?.phone ?? '',
  email: props.customer?.email ?? '',
  address: props.customer?.address ?? '',
})
const company = computed(() => kind.value === 'company')
const errors = reactive<Record<string, string | undefined>>({})
const saving = ref(false)
const saveError = ref<string>()
let attempt: { sig: string; key: string } | null = null

function fields(): CustomerFields {
  return { ...form, contact_person: company.value ? form.contact_person : '' }
}

async function save() {
  if (saving.value) return
  // The same values keep their key so Retry is idempotent; changed values are a new attempt.
  const sig = JSON.stringify([kind.value, fields()])
  if (!attempt || attempt.sig !== sig) attempt = { sig, key: newIdempotencyKey() }
  saving.value = true
  saveError.value = undefined
  for (const k of Object.keys(errors)) errors[k] = undefined
  const res = props.customer
    ? await updateCustomer(props.customer.id, fields(), attempt.key)
    : await createCustomer(kind.value, fields(), attempt.key)
  saving.value = false
  if (res.ok) {
    attempt = null
    emit('saved', res.result)
    return
  }
  if (res.error.code === 'Validation') {
    attempt = null
    let placed = false
    for (const f of ['name', 'contact_person', 'phone', 'email', 'address']) {
      const message = fieldMessage(res.error, f)
      if (message) {
        errors[f] = message
        placed = true
      }
    }
    if (!placed) saveError.value = res.error.message
  } else {
    saveError.value = res.error.message
    if (res.error.code !== 'Transient') attempt = null
  }
}

const nameLabel = computed(() => (company.value ? 'Company name' : 'Name'))
</script>

<template>
  <form class="customer-form" novalidate aria-label="Customer" @submit.prevent="save">
    <fieldset class="kind" :disabled="editing || saving">
      <legend>Type</legend>
      <label><input v-model="kind" type="radio" value="person" name="kind" /> Person</label>
      <label><input v-model="kind" type="radio" value="company" name="kind" /> Company</label>
    </fieldset>

    <label class="field">
      <span class="label">{{ nameLabel }}</span>
      <InputText v-model="form.name" :aria-label="nameLabel" :invalid="!!errors.name" maxlength="200" />
      <small v-if="errors.name" class="error" role="alert">{{ errors.name }}</small>
    </label>
    <label v-if="company" class="field">
      <span class="label">Contact person</span>
      <InputText v-model="form.contact_person" aria-label="Contact person" :invalid="!!errors.contact_person" maxlength="200" />
      <small v-if="errors.contact_person" class="error" role="alert">{{ errors.contact_person }}</small>
    </label>
    <label class="field">
      <span class="label">Phone</span>
      <InputText v-model="form.phone" aria-label="Phone" inputmode="tel" :invalid="!!errors.phone" maxlength="60" />
      <small v-if="errors.phone" class="error" role="alert">{{ errors.phone }}</small>
    </label>
    <label class="field">
      <span class="label">Email</span>
      <InputText v-model="form.email" aria-label="Email" type="email" :invalid="!!errors.email" maxlength="300" />
      <small v-if="errors.email" class="error" role="alert">{{ errors.email }}</small>
    </label>
    <label class="field">
      <span class="label">Address (optional)</span>
      <Textarea v-model="form.address" aria-label="Address" rows="2" :invalid="!!errors.address" />
      <small v-if="errors.address" class="error" role="alert">{{ errors.address }}</small>
    </label>

    <Banner v-if="saveError" variant="danger" :message="saveError" :action="{ label: 'Retry' }" @action="save" />
    <div class="actions">
      <Button type="button" label="Cancel" severity="secondary" :disabled="saving" @click="emit('cancel')" />
      <Button type="submit" :label="saving ? 'Saving...' : 'Save'" :disabled="saving" :aria-busy="saving" />
    </div>
  </form>
</template>

<style scoped>
.customer-form {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-3);
  max-width: 480px;
}
.kind {
  display: flex;
  gap: var(--p-graphite-spacing-4);
  border: 0;
  padding: 0;
  margin: 0;
}
.kind legend,
.label {
  color: var(--p-graphite-muted);
  font-size: var(--p-graphite-typography-label-font-size);
  text-transform: uppercase;
  letter-spacing: var(--p-graphite-typography-label-letter-spacing);
}
.field {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-1);
}
.error {
  color: var(--p-graphite-danger);
}
.actions {
  display: flex;
  gap: var(--p-graphite-spacing-2);
  justify-content: flex-end;
}
</style>

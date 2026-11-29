<script setup lang="ts">
import Button from 'primevue/button'
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { getCustomer, type Customer } from '@/api/customers'
import Banner from '@/components/Banner.vue'
import CustomerForm from '@/components/CustomerForm.vue'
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
onMounted(load)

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
</style>

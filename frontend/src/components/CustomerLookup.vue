<script setup lang="ts">
import Button from 'primevue/button'
import InputText from 'primevue/inputtext'
import { onBeforeUnmount, ref, watch } from 'vue'

import { listCustomers, type Customer } from '@/api/customers'

import Banner from './Banner.vue'
import CustomerForm from './CustomerForm.vue'

const LIMIT = 10
const model = defineModel<Customer | null>({ default: null })

const query = ref('')
const results = ref<Customer[]>([])
const searched = ref(false)
const failed = ref<string>()
const creating = ref(false)
let timer: ReturnType<typeof setTimeout> | undefined
let generation = 0

async function search() {
  const term = query.value.trim()
  const mine = ++generation
  if (!term) {
    results.value = []
    searched.value = false
    return
  }
  failed.value = undefined
  const res = await listCustomers(term, 1, LIMIT)
  if (mine !== generation) return
  if (res.ok) {
    results.value = res.result.items.slice(0, LIMIT)
    searched.value = true
  } else {
    failed.value = res.error.message
  }
}
watch(query, () => {
  clearTimeout(timer)
  timer = setTimeout(search, 250)
})
onBeforeUnmount(() => clearTimeout(timer))

function pick(c: Customer) {
  model.value = c
  creating.value = false
  query.value = ''
  results.value = []
  searched.value = false
}
const kindLabel = (k: string) => (k === 'company' ? 'Company' : 'Person')
const contact = (c: Customer) => [c.kind === 'company' ? c.contact_person : '', c.phone, c.email].filter(Boolean).join(' · ')
</script>

<template>
  <div class="customer-lookup">
    <div v-if="model" class="chosen">
      <span class="name">{{ model.name }}</span>
      <span class="tag">{{ kindLabel(model.kind) }}</span>
      <span class="muted">{{ contact(model) }}</span>
      <Button label="Change" severity="secondary" size="small" type="button" @click="model = null" />
    </div>
    <template v-else>
      <InputText v-model="query" aria-label="Find customer" placeholder="Name, phone or email" autocomplete="off" />
      <Banner v-if="failed" variant="danger" :message="failed" :action="{ label: 'Retry' }" @action="search" />
      <ul v-if="results.length" class="results" aria-label="Matching customers">
        <li v-for="c in results" :key="c.id">
          <button type="button" class="result" @click="pick(c)">
            <span class="name">{{ c.name }}</span>
            <span class="tag">{{ kindLabel(c.kind) }}</span>
            <span class="muted">{{ contact(c) }}</span>
          </button>
        </li>
      </ul>
      <div v-if="searched && results.length === 0 && !creating" class="none">
        <button type="button" class="result create" @click="creating = true">
          No customers match. Create a new customer.
        </button>
      </div>
      <CustomerForm v-if="creating" :initial-name="query.trim()" @saved="pick" @cancel="creating = false" />
    </template>
  </div>
</template>

<style scoped>
.customer-lookup {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-2);
}
.chosen,
.result {
  display: flex;
  align-items: center;
  gap: var(--p-graphite-spacing-3);
  min-height: var(--p-graphite-spacing-row-height);
}
.results {
  list-style: none;
  margin: 0;
  padding: 0;
  border: 1px solid var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-sm);
}
.result {
  width: 100%;
  padding: 0 var(--p-graphite-spacing-3);
  background: none;
  border: 0;
  color: inherit;
  text-align: left;
  cursor: pointer;
}
.result:hover,
.result:focus-visible {
  background: var(--p-graphite-accent-tint);
}
.name {
  font-weight: 600;
}
.muted {
  color: var(--p-graphite-muted);
  font-size: var(--p-graphite-typography-caption-font-size);
}
.tag {
  border: 1px solid var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-sm);
  padding: 0 var(--p-graphite-spacing-2);
  font-size: var(--p-graphite-typography-caption-font-size);
}
</style>

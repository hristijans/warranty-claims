<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'

import { getClaim, type Claim } from '@/api/claims'
import Banner from '@/components/Banner.vue'
import Button from 'primevue/button'

import ClaimDelete from '@/components/ClaimDelete.vue'
import ClaimPhoto from '@/components/ClaimPhoto.vue'
import StatusBadge from '@/components/StatusBadge.vue'

const route = useRoute()
const router = useRouter()
const gone = ref(false)
const remover = ref<InstanceType<typeof ClaimDelete>>()
const claim = ref<Claim | null>(null)
const loading = ref(true)
const error = ref<string>()
const forbidden = ref(false)

async function load() {
  loading.value = true
  error.value = undefined
  const res = await getClaim(String(route.params.id))
  if (res.ok) claim.value = res.result
  else if (res.error.code === 'ForbiddenPrincipal') forbidden.value = true
  else if ((res.error.code as string) === 'NotFound') gone.value = true
  else error.value = res.error.message
  loading.value = false
}
onMounted(load)

const battery = computed(() => (claim.value ? `${claim.value.brand.name} ${claim.value.battery_type.name}` : ''))
</script>

<template>
  <main class="screen">
    <p v-if="loading" aria-busy="true">Loading...</p>
    <p v-else-if="forbidden" role="alert">You do not have access.</p>
    <template v-else-if="gone">
      <Banner variant="warning" message="This claim no longer exists." />
      <RouterLink to="/claims">Back to My claims</RouterLink>
    </template>
    <Banner v-else-if="error" variant="danger" :message="error" :action="{ label: 'Retry' }" @action="load" />
    <template v-else-if="claim">
      <header class="claim-header" aria-label="Claim">
        <div class="item">
          <span class="key">Claim ID</span>
          <span class="id">{{ claim.claim_id }}</span>
        </div>
        <div class="item">
          <span class="key">Battery</span>
          <span class="value">{{ battery }}</span>
        </div>
        <div class="item">
          <span class="key">Serial</span>
          <span class="value mono">{{ claim.serial_number }}</span>
        </div>
        <div class="item">
          <span class="key">Customer</span>
          <span class="value">{{ claim.customer.name }}</span>
        </div>
        <StatusBadge status="In progress" />
      </header>
      <ClaimPhoto :claim="claim" @updated="claim = $event" />
      <div v-if="['opened', 'gathering_evidence'].includes(claim.status)" class="actions">
        <Button label="Delete" severity="secondary" size="small" type="button" @click="remover?.ask(claim.id)" />
      </div>
      <ClaimDelete ref="remover" @deleted="router.push('/claims')" />
      <p class="muted">Inspection starts here.</p>
    </template>
  </main>
</template>

<style scoped>
.claim-header {
  position: sticky;
  top: 0;
  z-index: 1;
  display: flex;
  align-items: center;
  gap: var(--p-graphite-spacing-5);
  padding: var(--p-graphite-spacing-3) 0;
  background: var(--p-graphite-bg);
  border-bottom: 1px solid var(--p-graphite-border);
}
.item {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.key {
  color: var(--p-graphite-muted);
  font-size: var(--p-graphite-typography-label-font-size);
  text-transform: uppercase;
  letter-spacing: var(--p-graphite-typography-label-letter-spacing);
}
.id,
.mono {
  font-family: var(--p-graphite-typography-mono-strong-font-family);
  font-weight: var(--p-graphite-typography-mono-strong-font-weight);
}
.muted {
  color: var(--p-graphite-muted);
}
</style>

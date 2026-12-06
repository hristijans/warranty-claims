<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'

import { getClaim, listInspections, statusLabel, type Claim, type Inspection } from '@/api/claims'
import Banner from '@/components/Banner.vue'
import Button from 'primevue/button'

import ClaimDelete from '@/components/ClaimDelete.vue'
import ClaimPhoto from '@/components/ClaimPhoto.vue'
import QuestionsPanel from '@/components/QuestionsPanel.vue'
import InspectionStart from '@/components/InspectionStart.vue'
import OutcomeBadge from '@/components/OutcomeBadge.vue'
import StatusBadge from '@/components/StatusBadge.vue'

const route = useRoute()
const router = useRouter()
const gone = ref(false)
const remover = ref<InstanceType<typeof ClaimDelete>>()
const claim = ref<Claim | null>(null)
const loading = ref(true)
const error = ref<string>()
const forbidden = ref(false)
const attempts = ref<Inspection[]>([])
const working = computed(() => attempts.value[attempts.value.length - 1])
const canStart = computed(() => !!claim.value && ['opened', 'gathering_evidence'].includes(claim.value.status))

async function load() {
  loading.value = !claim.value // a reload after submit keeps the page mounted
  error.value = undefined
  const res = await getClaim(String(route.params.id))
  if (res.ok) {
    claim.value = res.result
    const list = await listInspections(res.result.id)
    if (list.ok) attempts.value = list.result.items
  } else if (res.error.code === 'ForbiddenPrincipal') forbidden.value = true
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
        <StatusBadge :status="statusLabel(claim.status)" />
        <OutcomeBadge :outcome="claim.outcome ?? null" />
      </header>
      <ClaimPhoto :claim="claim" @updated="claim = $event" />
      <div class="actions">
        <RouterLink class="policy-link" :to="`/claims/${claim.id}/policy`">Read policy</RouterLink>
      </div>
      <div v-if="['opened', 'gathering_evidence'].includes(claim.status)" class="actions">
        <Button label="Delete" severity="secondary" size="small" type="button" @click="remover?.ask(claim.id)" />
      </div>
      <ClaimDelete ref="remover" @deleted="router.push('/claims')" />
      <div class="split">
        <aside class="sidebar" aria-label="Attempts">
          <ul v-if="attempts.length" class="attempts-list">
            <li v-for="a in [...attempts].reverse()" :key="a.id" class="attempt">
              <span class="label">{{ a.label }}</span>
              <span class="when">{{ new Date(a.created_at).toLocaleString() }}</span>
              <span class="tab-used">{{ a.mode === 'form' ? 'Questions' : 'Chat' }}</span>
              <span class="answered">{{ a.answered }} answered</span>
            </li>
          </ul>
          <p v-else class="muted">No attempts yet.</p>
        </aside>
        <section class="content">
          <div v-if="working" class="inspection-tabs" role="tablist">
            <button type="button" role="tab" aria-selected="true" class="tab active">Questions</button>
            <button type="button" role="tab" aria-selected="false" class="tab" disabled>Chat</button>
          </div>
          <QuestionsPanel
            v-if="working"
            :key="`${working.id}-${claim.status}`"
            :inspection-id="working.id"
            :other-attempts="attempts.length - 1"
            @submitted="load"
            @answered="(n) => { if (working) working.answered = n }"
          />
          <InspectionStart
            v-if="canStart"
            :claim-id="claim.id"
            :first="!attempts.length"
            @started="(i) => { attempts.push(i); if (claim) claim.status = 'gathering_evidence' }"
          />
          <p v-else-if="!working" class="muted">This claim has no inspection.</p>
        </section>
      </div>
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
.split {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 3fr);
  gap: var(--p-graphite-spacing-5);
  margin-top: var(--p-graphite-spacing-4);
}
.attempts-list {
  list-style: none;
  margin: 0;
  padding: 0;
}
.attempt {
  display: grid;
  grid-template-columns: 1fr auto;
  gap: var(--p-graphite-spacing-1);
  min-height: var(--p-graphite-spacing-row-height);
  padding: var(--p-graphite-spacing-2) 0;
  border-bottom: 1px solid var(--p-graphite-border);
}
.label {
  font-weight: 600;
}
.when,
.tab-used,
.answered {
  color: var(--p-graphite-muted);
}
.inspection-tabs {
  display: flex;
  gap: var(--p-graphite-spacing-4);
  border-bottom: 1px solid var(--p-graphite-border);
}
.tab {
  padding: var(--p-graphite-spacing-2) 0;
  border: 0;
  border-bottom: 2px solid transparent;
  background: none;
  color: inherit;
  font: inherit;
}
.tab.active {
  border-bottom-color: var(--p-graphite-accent);
}
.tab:disabled {
  color: var(--p-graphite-muted);
  cursor: not-allowed;
}
.muted {
  color: var(--p-graphite-muted);
}
</style>

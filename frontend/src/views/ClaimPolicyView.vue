<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { RouterLink, useRoute } from 'vue-router'

import { claimPolicy, type PolicyContent } from '@/api/claims'
import Banner from '@/components/Banner.vue'

const route = useRoute()
const claimId = String(route.params.id)
const policy = ref<PolicyContent | null>(null)
const loading = ref(true)
const error = ref<string>()
const forbidden = ref(false)
type Tab = 'guidance' | 'full'
const tab = ref<Tab>('guidance')
const target = computed(() => (typeof route.query.clause === 'string' ? route.query.clause : ''))

async function load() {
  loading.value = true
  error.value = undefined
  const res = await claimPolicy(claimId)
  if (res.ok) {
    policy.value = res.result
    // a deep link to one clause opens the full policy and scrolls to it
    if (target.value) {
      tab.value = 'full'
      await nextTick()
      document.getElementById(`clause-${target.value}`)?.scrollIntoView?.({ block: 'center' })
    }
  } else if (res.error.code === 'ForbiddenPrincipal') forbidden.value = true
  else error.value = res.error.message
  loading.value = false
}
onMounted(load)
</script>

<template>
  <main class="screen">
    <RouterLink :to="`/claims/${claimId}`">Back to the claim</RouterLink>
    <h1>Policy</h1>
    <p v-if="loading" aria-busy="true">Loading...</p>
    <p v-else-if="forbidden" role="alert">You do not have access.</p>
    <Banner v-else-if="error" variant="danger" :message="error" :action="{ label: 'Retry' }" @action="load" />
    <template v-else-if="policy">
      <p class="muted">{{ policy.brand }}</p>
      <div class="tabs" role="tablist" aria-label="Policy">
        <button type="button" role="tab" :aria-selected="tab === 'guidance'" :class="['tab', { active: tab === 'guidance' }]" @click="tab = 'guidance'">Guidance</button>
        <button type="button" role="tab" :aria-selected="tab === 'full'" :class="['tab', { active: tab === 'full' }]" @click="tab = 'full'">Full policy</button>
      </div>
      <section v-if="tab === 'guidance'" role="tabpanel" aria-label="Guidance">
        <p v-if="!policy.guidance.length" class="muted">No guidance has been kept for this policy.</p>
        <article v-for="c in policy.guidance" :key="c.id" class="clause">
          <header class="label">{{ c.label }} · page {{ c.page }}</header>
          <p class="text">{{ c.text }}</p>
        </article>
      </section>
      <section v-else role="tabpanel" aria-label="Full policy">
        <p v-if="!policy.clauses.length" class="muted">The policy text is not available.</p>
        <article
          v-for="c in policy.clauses"
          :id="`clause-${c.label}`"
          :key="c.id"
          :class="['clause', { target: c.label === target }]"
        >
          <header class="label">{{ c.label }} · page {{ c.page }}</header>
          <p class="text">{{ c.text }}</p>
        </article>
      </section>
    </template>
  </main>
</template>

<style scoped>
.tabs {
  display: flex;
  gap: var(--p-graphite-spacing-2);
  margin: var(--p-graphite-spacing-3) 0;
}
.tab {
  padding: var(--p-graphite-spacing-2) var(--p-graphite-spacing-3);
  border: 1px solid var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-md);
  background: transparent;
  color: inherit;
  cursor: pointer;
}
.tab.active {
  background: var(--p-graphite-surface-raised);
  font-weight: 600;
}
.clause {
  padding: var(--p-graphite-spacing-3);
  margin-bottom: var(--p-graphite-spacing-2);
  border: 1px solid var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-md);
}
.clause.target {
  border-color: var(--p-graphite-accent);
}
.label,
.muted {
  color: var(--p-graphite-muted);
  font-size: var(--p-graphite-typography-caption-font-size);
}
.text {
  margin: var(--p-graphite-spacing-1) 0 0;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
</style>

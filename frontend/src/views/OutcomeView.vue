<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import Button from 'primevue/button'

import { getOutcome, outcomePdfUrl, statusLabel, type Outcome } from '@/api/claims'
import { useAuthStore } from '@/stores/auth'
import Banner from '@/components/Banner.vue'
import ClaimHeader from '@/components/ClaimHeader.vue'
import OutcomeBadge from '@/components/OutcomeBadge.vue'
import StatusBadge from '@/components/StatusBadge.vue'

const route = useRoute()
const router = useRouter()
const claimId = String(route.params.id)
const isAdmin = useAuthStore().user?.role === 'admin'
const listPath = isAdmin ? '/all-claims' : '/claims'
const listLabel = isAdmin ? 'All claims' : 'My claims'
const outcome = ref<Outcome | null>(null)
const loading = ref(true)
const error = ref<string>()
const forbidden = ref(false)
const gone = ref(false)

async function load() {
  loading.value = true
  error.value = undefined
  const res = await getOutcome(claimId)
  if (res.ok) outcome.value = res.result
  else if (res.error.code === 'ForbiddenPrincipal') forbidden.value = true
  else if ((res.error.code as string) === 'NotFound') gone.value = true
  else error.value = res.error.message
  loading.value = false
}
onMounted(load)

const battery = computed(() =>
  outcome.value ? `${outcome.value.claim.brand.name} ${outcome.value.claim.battery_type.name}` : '',
)
const answered = (a: Outcome['answers'][number]) => {
  const value = a.value as unknown
  if (a.file) return a.file.name
  if (value == null) return ''
  return Array.isArray(value) ? value.join(', ') : typeof value === 'boolean' ? (value ? 'Yes' : 'No') : String(value)
}
</script>

<template>
  <main class="screen outcome">
    <p v-if="loading" aria-busy="true">Loading...</p>
    <p v-else-if="forbidden" role="alert">You do not have access.</p>
    <template v-else-if="gone">
      <Banner variant="warning" message="This claim no longer exists." />
      <RouterLink :to="listPath">Back to {{ listLabel }}</RouterLink>
    </template>
    <Banner v-else-if="error" variant="danger" :message="error" :action="{ label: 'Retry' }" @action="load" />
    <template v-else-if="outcome">
      <ClaimHeader :claim="outcome.claim" />
      <section class="result" aria-label="Outcome">
        <div class="badges">
          <OutcomeBadge :outcome="outcome.outcome" />
          <StatusBadge :status="statusLabel(outcome.claim.status)" />
        </div>
        <p class="message">{{ outcome.message }}</p>
        <template v-if="outcome.clause">
          <p class="muted clause">{{ outcome.clause.label }} · page {{ outcome.clause.page }}</p>
          <p class="muted quote">
            "{{ outcome.clause.text }}"
            <RouterLink :to="`/claims/${claimId}/policy?clause=${outcome.clause.label}`">Read in policy</RouterLink>
          </p>
        </template>
        <p v-if="outcome.reason" class="muted reason">Reason: {{ outcome.reason }}</p>
        <ul v-if="outcome.answers.length" class="muted answers" aria-label="Answers">
          <li v-for="a in outcome.answers" :key="a.answer_id">{{ a.text }} {{ answered(a) }}<template v-if="a.unit"> {{ a.unit }}</template></li>
        </ul>
        <p class="muted">{{ battery }}</p>
        <p class="muted">{{ outcome.claim.customer.name }}</p>
        <div class="actions">
          <Button v-if="!isAdmin" label="Continue" type="button" @click="router.push('/claims')" />
          <Button v-else :label="`Back to ${listLabel}`" type="button" @click="router.push(listPath)" />
          <Button
            v-if="outcome.outcome !== 'awaiting_review'"
            as="a"
            :href="outcomePdfUrl(claimId)"
            download
            label="Download PDF"
            severity="secondary"
          />
        </div>
      </section>
    </template>
  </main>
</template>

<style scoped>
.result {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--p-graphite-spacing-3);
  margin: var(--p-graphite-spacing-6) auto;
  max-width: 40rem;
  text-align: center;
}
.actions {
  display: flex;
  gap: var(--p-graphite-spacing-2);
}
.badges {
  display: flex;
  gap: var(--p-graphite-spacing-2);
}
.message {
  margin: 0;
  font-size: var(--p-graphite-typography-outcome-message-font-size);
  font-weight: var(--p-graphite-typography-outcome-message-font-weight);
  line-height: var(--p-graphite-typography-outcome-message-line-height);
}
.muted,
.answers {
  margin: 0;
  color: var(--p-graphite-muted);
}
.answers {
  list-style: none;
  padding: 0;
}
</style>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'

import { getClaim, inspectionState, listInspections, statusLabel, type Claim, type Inspection, type InspectionState } from '@/api/claims'
import { useAuthStore } from '@/stores/auth'
import OutcomeBadge from '@/components/OutcomeBadge.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import Banner from '@/components/Banner.vue'
import Button from 'primevue/button'

import ClaimDelete from '@/components/ClaimDelete.vue'
import ClaimPhoto from '@/components/ClaimPhoto.vue'
import ChatPanel from '@/components/ChatPanel.vue'
import QuestionsPanel from '@/components/QuestionsPanel.vue'
import InspectionStart from '@/components/InspectionStart.vue'
import ClaimHeader from '@/components/ClaimHeader.vue'
import EscalationReview from '@/components/EscalationReview.vue'

const route = useRoute()
const isAdmin = useAuthStore().user?.role === 'admin'
const listPath = isAdmin ? '/all-claims' : '/claims'
const listLabel = isAdmin ? 'All claims' : 'My claims'
const readOnlyState = ref<InspectionState>()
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

// A Technician is sent to the outcome screen once the claim is closed; an Admin only for a decided
// claim, and reads an awaiting-review claim here.
const CLOSED = isAdmin ? ['decided'] : ['decided', 'awaiting_admin_decision']
const outcomePath = (id: string) => `/claims/${id}/outcome`

async function load() {
  loading.value = !claim.value // a reload after submit keeps the page mounted
  error.value = undefined
  const res = await getClaim(String(route.params.id))
  if (res.ok) {
    if (CLOSED.includes(res.result.status)) {
      await router.replace(outcomePath(res.result.id))
      return
    }
    claim.value = res.result
    const list = await listInspections(res.result.id)
    if (list.ok) attempts.value = list.result.items
    const latest = attempts.value[attempts.value.length - 1]
    if (isAdmin && latest) {
      const state = await inspectionState(latest.id)
      if (state.ok) readOnlyState.value = state.result
    }
  } else if (res.error.code === 'ForbiddenPrincipal') forbidden.value = true
  else if ((res.error.code as string) === 'NotFound') gone.value = true
  else error.value = res.error.message
  loading.value = false
}
onMounted(load)

</script>

<template>
  <main class="screen">
    <p v-if="loading" aria-busy="true">Loading...</p>
    <p v-else-if="forbidden" role="alert">You do not have access.</p>
    <template v-else-if="gone">
      <Banner variant="warning" message="This claim no longer exists." />
      <RouterLink :to="listPath">Back to {{ listLabel }}</RouterLink>
    </template>
    <Banner v-else-if="error" variant="danger" :message="error" :action="{ label: 'Retry' }" @action="load" />
    <template v-else-if="claim">
      <ClaimHeader :claim="claim" />
      <div v-if="isAdmin" class="badges">
        <OutcomeBadge :outcome="claim.outcome ?? null" />
        <StatusBadge :status="statusLabel(claim.status)" />
      </div>
      <ClaimPhoto :claim="claim" :readonly="isAdmin" @updated="claim = $event" />
      <div v-if="!isAdmin" class="actions">
        <RouterLink class="policy-link" :to="`/claims/${claim.id}/policy`">Read policy</RouterLink>
      </div>
      <div v-if="!isAdmin && ['opened', 'gathering_evidence'].includes(claim.status)" class="actions">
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
        <section v-if="isAdmin" class="content" aria-label="Answers">
          <ul v-if="readOnlyState?.answered.length" class="answered-rows">
            <li v-for="a in readOnlyState.answered" :key="a.answer_id">
              {{ a.text }}
              {{ a.file ? a.file.name : Array.isArray(a.value) ? a.value.join(', ') : typeof a.value === 'boolean' ? (a.value ? 'Yes' : 'No') : a.value }}<template v-if="a.unit"> {{ a.unit }}</template>
            </li>
          </ul>
          <p v-else class="muted">No answers yet.</p>
          <EscalationReview
            v-if="claim.status === 'awaiting_admin_decision'"
            :claim-id="claim.id"
            :claim-label="claim.claim_id"
            @refresh="load"
          />
          <RouterLink :to="listPath">Back to {{ listLabel }}</RouterLink>
        </section>
        <section v-else class="content">
          <div v-if="working" class="inspection-tabs" role="tablist">
            <button type="button" role="tab" :aria-selected="working.mode === 'form'" :class="['tab', { active: working.mode === 'form' }]" :disabled="working.mode !== 'form'">Questions</button>
            <button type="button" role="tab" :aria-selected="working.mode === 'chat'" :class="['tab', { active: working.mode === 'chat' }]" :disabled="working.mode !== 'chat'">Chat</button>
          </div>
          <ChatPanel
            v-if="working?.mode === 'chat'"
            :key="`${working.id}-${claim.status}`"
            :inspection-id="working.id"
            :other-attempts="attempts.length - 1"
            @submitted="router.replace(outcomePath(String(route.params.id)))"
            @answered="(n) => { if (working) working.answered = n }"
          />
          <QuestionsPanel
            v-else-if="working"
            :key="`${working.id}-${claim.status}`"
            :inspection-id="working.id"
            :other-attempts="attempts.length - 1"
            @submitted="router.replace(outcomePath(String(route.params.id)))"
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
.badges {
  display: flex;
  gap: var(--p-graphite-spacing-2);
}
.answered-rows {
  list-style: none;
  padding: 0;
  margin: 0 0 var(--p-graphite-spacing-3);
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

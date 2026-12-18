<script setup lang="ts">
import Button from 'primevue/button'
import Textarea from 'primevue/textarea'
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { RouterLink, useRouter } from 'vue-router'

import { decideClaim, getEscalation, newIdempotencyKey, type DecideOutcome, type Escalation } from '@/api/claims'
import Banner from './Banner.vue'
import ConfirmDialog from './ConfirmDialog.vue'

const props = defineProps<{ claimId: string; claimLabel: string }>()
const emit = defineEmits<{ refresh: [] }>()

const POLL_MS = 30_000
const MAX_REASON = 500
const OPTIONS: { value: DecideOutcome; label: string; tone: string }[] = [
  { value: 'replace', label: 'Replace', tone: 'accent' },
  { value: 'repair', label: 'Repair', tone: 'success' },
  { value: 'reject', label: 'Reject', tone: 'danger' },
]

const router = useRouter()
const review = ref<Escalation | null>(null)
const error = ref<string>()
const stale = ref(false)
const choice = ref<DecideOutcome | null>(null)
const reason = ref('')
const confirming = ref(false)
const failure = ref<string>()
let key = newIdempotencyKey()
let timer: ReturnType<typeof setInterval> | undefined

async function load() {
  const res = await getEscalation(props.claimId)
  if (res.ok) {
    review.value = res.result
    error.value = undefined
  } else if (res.error.code === 'StaleClaimState') stale.value = true
  else if (!review.value) error.value = res.error.message
}
onMounted(() => {
  void load()
  timer = setInterval(() => {
    if (document.visibilityState === 'visible' && !stale.value) void load()
  }, POLL_MS)
})
onBeforeUnmount(() => clearInterval(timer))

const label = computed(() => OPTIONS.find((o) => o.value === choice.value)?.label ?? '')
const tooLong = computed(() => reason.value.length > MAX_REASON)
const canDecide = computed(() => !!choice.value && !stale.value && !tooLong.value)

async function run() {
  if (!choice.value) return
  const res = await decideClaim(props.claimId, { outcome: choice.value, reason: reason.value.trim() }, key)
  if (res.ok) {
    await router.push('/review')
    return
  }
  if (res.error.code === 'StaleClaimState' || res.error.code === 'Duplicate') stale.value = true
  else failure.value = res.error.message
  // A transient failure keeps the key so a retry cannot decide twice.
  if (res.error.code !== 'Transient') key = newIdempotencyKey()
  confirming.value = false
}

const answer = (v: unknown) => (typeof v === 'boolean' ? (v ? 'Yes' : 'No') : Array.isArray(v) ? v.join(', ') : String(v))
</script>

<template>
  <section class="review" aria-label="Escalation review">
    <Banner
      v-if="stale"
      variant="warning"
      message="This claim has changed."
      :action="{ label: 'Refresh' }"
      @action="emit('refresh')"
    />
    <Banner v-else-if="error" variant="danger" :message="error" :action="{ label: 'Retry' }" @action="load" />
    <template v-if="review">
      <div class="why" aria-label="Why it escalated">
        <h2>Why it escalated</h2>
        <p class="sentence">{{ review.sentence }}</p>
        <ul v-if="review.facts.length" class="involved">
          <li v-for="f in review.facts" :key="f.id">{{ f.name }}<template v-if="f.answer !== null">: {{ f.answer }}</template></li>
        </ul>
        <ul v-if="review.rules.length" class="involved">
          <li v-for="r in review.rules" :key="r.id">
            Rule {{ r.id }}
            <template v-if="r.clause">
              · {{ r.clause.label }}: "{{ r.clause.text }}"
              <RouterLink :to="`/claims/${claimId}/policy?clause=${r.clause.label}`">Read in policy</RouterLink>
            </template>
          </li>
        </ul>
      </div>
      <div class="details">
        <p class="muted">Technician {{ review.technician }}</p>
        <p class="muted">
          {{ review.customer.name }}<template v-if="review.customer.contact_person">, {{ review.customer.contact_person }}</template>
          · {{ review.customer.phone }} · {{ review.customer.email }}
        </p>
        <p v-if="review.customer.address" class="muted">{{ review.customer.address }}</p>
      </div>
    </template>

    <fieldset class="decision" :disabled="stale">
      <legend>Decision</legend>
      <div class="segments" role="radiogroup" aria-label="Outcome">
        <label v-for="o in OPTIONS" :key="o.value" :class="['segment', `tone-${o.tone}`, { on: choice === o.value }]">
          <input v-model="choice" type="radio" name="outcome" :value="o.value" />
          {{ o.label }}
        </label>
      </div>
      <label class="reason-label" for="decision-reason">Reason <span class="muted">Optional</span></label>
      <Textarea id="decision-reason" v-model="reason" rows="3" :maxlength="MAX_REASON" />
      <span class="muted count">{{ reason.length }}/{{ MAX_REASON }}</span>
      <Banner v-if="failure" variant="danger" :message="failure" />
      <Button label="Decide" type="button" :disabled="!canDecide" @click="confirming = true" />
    </fieldset>

    <ConfirmDialog
      v-model:open="confirming"
      title="Decide claim"
      :message="`Decide ${label} for claim ${claimLabel}? The decision is final for the claim.`"
      action-label="Decide"
      :action="run"
    />
  </section>
</template>

<style scoped>
.review {
  display: grid;
  gap: var(--p-graphite-spacing-3);
}
.why {
  padding: var(--p-graphite-spacing-3);
  border: 1px solid var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-lg);
}
.why h2 {
  margin: 0 0 var(--p-graphite-spacing-2);
  font-size: var(--p-graphite-typography-title-font-size);
}
.sentence {
  margin: 0;
}
.involved {
  margin: var(--p-graphite-spacing-2) 0 0;
  padding-left: var(--p-graphite-spacing-4);
}
.muted {
  color: var(--p-graphite-muted);
}
.details p {
  margin: 0;
}
.decision {
  display: grid;
  gap: var(--p-graphite-spacing-2);
  padding: var(--p-graphite-spacing-3);
  border: 1px solid var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-lg);
  background: var(--p-graphite-surface);
}
.segments {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: var(--p-graphite-spacing-2);
}
.segment {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--p-graphite-spacing-2);
  padding: var(--p-graphite-spacing-2);
  border: 1px solid var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-md);
  cursor: pointer;
}
.segment.on.tone-accent {
  background: var(--p-graphite-accent-tint);
  color: var(--p-graphite-accent);
}
.segment.on.tone-success {
  background: var(--p-graphite-success-tint);
  color: var(--p-graphite-success);
}
.segment.on.tone-danger {
  background: var(--p-graphite-danger-tint);
  color: var(--p-graphite-danger);
}
.count {
  justify-self: end;
  font-size: var(--p-graphite-typography-caption-font-size);
}
</style>

<script setup lang="ts">
import Button from 'primevue/button'
import { ref } from 'vue'

import { approveVersion, newIdempotencyKey, type ApprovalCheck, type ApprovalGate } from '@/api/policies'
import Banner from '@/components/Banner.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'

const props = defineProps<{ uploadId: string; state: 'loading' | 'ok' | 'failed'; check?: ApprovalCheck }>()
const emit = defineEmits<{ retry: []; goto: [gate: ApprovalGate]; approved: []; refresh: [] }>()

const asking = ref(false)
const failure = ref<{ message: string; stale: boolean }>()
let key = ''
let keyFor = ''

function ask() {
  failure.value = undefined
  const c = props.check
  if (!c) return
  // One key per exact view of the policy: a retry replays, a changed view starts afresh.
  const view = `${c.rule_set_hash}|${c.coverage_token}|${c.version_status}`
  if (!key || keyFor !== view) {
    key = newIdempotencyKey()
    keyFor = view
  }
  asking.value = true
}

async function confirm() {
  const c = props.check
  if (!c) return
  const res = await approveVersion(
    props.uploadId,
    { expected_status: c.version_status, rule_set_hash: c.rule_set_hash, coverage_token: c.coverage_token },
    key,
  )
  if (res.ok) {
    key = ''
    asking.value = false
    emit('approved')
    return
  }
  asking.value = false
  key = ''
  failure.value = { message: res.error.message, stale: res.error.code === 'StaleBase' || res.error.code === 'PairAlreadyCovered' }
}

const types = (c: ApprovalCheck) => c.battery_types.join(', ')
</script>

<template>
  <section class="gates" aria-label="Approval check">
    <Banner v-if="state === 'failed'" variant="warning" message="Approval check failed." :action="{ label: 'Retry' }" @action="emit('retry')" />
    <p v-else-if="state === 'loading' && !check" class="muted" role="status">Checking approval...</p>
    <template v-else-if="check">
      <Banner v-for="d in check.question_diffs" :key="`${d.brand}/${d.battery_type}`" variant="warning" :message="`Questions differ from the active version for ${d.brand} / ${d.battery_type}.`" />
      <Banner
        v-if="failure"
        :variant="failure.stale ? 'warning' : 'danger'"
        :message="failure.message"
        :action="failure.stale ? { label: 'Refresh' } : undefined"
        @action="failure = undefined; emit('refresh')"
      />
      <p v-if="check.ready" class="ready" role="status">Ready to approve.</p>
      <div v-else class="before">
        <p class="title">Before approval</p>
        <ul>
          <li v-for="g in check.gates" :key="g.code">
            <button v-if="g.ids.length" type="button" class="link" @click="emit('goto', g)">{{ g.label }}</button>
            <span v-else>{{ g.label }}</span>
          </li>
        </ul>
      </div>
      <div class="actions">
        <Button label="Approve" :disabled="!check.ready" @click="ask" />
      </div>
      <ConfirmDialog
        v-model:open="asking"
        title="Approve policy version"
        :message="`Approve this policy version? It becomes active immediately for ${check.brand} and ${types(check)}.${check.replaces_active ? ' The existing active version will be archived.' : ''}`"
        action-label="Approve"
        :action="confirm"
      />
    </template>
  </section>
</template>

<style scoped>
.gates {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-2);
}
.muted,
.before {
  color: var(--p-graphite-muted);
}
.title {
  margin: 0 0 var(--p-graphite-spacing-1);
  font-weight: 600;
}
ul {
  margin: 0;
  padding-left: var(--p-graphite-spacing-4);
}
.ready {
  margin: 0;
  color: var(--p-graphite-success);
  font-weight: 600;
}
.link {
  padding: 0;
  border: 0;
  background: none;
  color: inherit;
  text-decoration: underline;
  cursor: pointer;
  font: inherit;
}
</style>

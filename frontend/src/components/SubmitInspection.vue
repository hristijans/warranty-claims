<script setup lang="ts">
import Button from 'primevue/button'
import { computed, ref } from 'vue'

import { newIdempotencyKey, submitInspection } from '@/api/claims'

import Banner from './Banner.vue'
import ConfirmDialog from './ConfirmDialog.vue'

/** Submit: one confirmed call. A transient failure keeps the key so a retry cannot submit twice. */
const props = defineProps<{ inspectionId: string; answerSeq: number; otherAttempts?: number }>()
const emit = defineEmits<{ submitted: []; stale: [] }>()

const confirming = ref(false)
const failure = ref<string>()
let key = newIdempotencyKey()
const message = computed(() =>
  (props.otherAttempts ?? 0) > 0
    ? 'Submit this inspection? Other attempts on this claim will be deleted.'
    : 'Submit this inspection? You cannot change the answers afterwards.',
)

function ask() {
  failure.value = undefined
  confirming.value = true
}

async function run() {
  const res = await submitInspection(props.inspectionId, { expected_answer_seq: props.answerSeq }, key)
  if (res.ok) {
    emit('submitted')
    return
  }
  confirming.value = false
  if ((res.error.code as string) === 'StaleClaimState') {
    key = newIdempotencyKey()
    emit('stale')
    return
  }
  failure.value = res.error.message
  if (res.error.code !== 'Transient') key = newIdempotencyKey()
}
</script>

<template>
  <div>
    <Banner v-if="failure" variant="danger" :message="failure" />
    <div class="actions">
      <Button label="Submit inspection" type="button" @click="ask" />
    </div>
    <ConfirmDialog v-model:open="confirming" title="Submit inspection" :message="message" action-label="Submit" :action="run" />
  </div>
</template>

<style scoped>
.actions {
  display: flex;
  justify-content: flex-end;
  margin-top: var(--p-graphite-spacing-3);
}
</style>

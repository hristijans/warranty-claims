<script setup lang="ts">
import { ref } from 'vue'

import { deleteClaim, newIdempotencyKey } from '@/api/claims'

import Banner from './Banner.vue'
import ConfirmDialog from './ConfirmDialog.vue'

const emit = defineEmits<{ deleted: [id: string] }>()
const open = ref(false)
const failure = ref<string>()
let target = ''
let key = ''

function ask(id: string) {
  target = id
  key = newIdempotencyKey()
  failure.value = undefined
  open.value = true
}
async function run() {
  const res = await deleteClaim(target, key)
  if (res.ok) {
    emit('deleted', target)
    return
  }
  failure.value = res.error.message
  // A transient failure keeps the key so a retry cannot delete twice; anything else gets a new one.
  if (res.error.code !== 'Transient') key = newIdempotencyKey()
  open.value = false
}
defineExpose({ ask })
</script>

<template>
  <div>
    <Banner v-if="failure" variant="danger" :message="failure" :action="{ label: 'Retry' }" @action="run" />
    <ConfirmDialog
      v-model:open="open"
      title="Delete claim"
      message="Delete this claim? This cannot be undone."
      action-label="Delete"
      destructive
      :action="run"
    />
  </div>
</template>

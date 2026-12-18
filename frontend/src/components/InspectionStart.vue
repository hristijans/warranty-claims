<script setup lang="ts">
import Button from 'primevue/button'
import { ref } from 'vue'

import { chatStatus } from '@/api/chat'

import { newIdempotencyKey, startInspection, type Inspection } from '@/api/claims'

import Banner from './Banner.vue'

const props = defineProps<{ claimId: string; first: boolean }>()
const emit = defineEmits<{ started: [inspection: Inspection] }>()

const open = ref(false)
const mode = ref<'form' | 'chat'>('form')
const busy = ref(false)
const chatDown = ref(false)
const failure = ref<string>()
let key = newIdempotencyKey()

/** Asks the AI service whether chat is up; never holds the page, Start works meanwhile. */
async function openChooser() {
  open.value = true
  chatDown.value = false
  if (!(await chatStatus())) {
    chatDown.value = true
    mode.value = 'form'
  }
}

async function start() {
  if (busy.value) return
  busy.value = true
  failure.value = undefined
  const res = await startInspection(props.claimId, mode.value, key)
  busy.value = false
  if (res.ok) {
    key = newIdempotencyKey()
    open.value = false
    emit('started', res.result)
    return
  }
  failure.value = res.error.message
  // A transient failure keeps the key so a retry cannot start two attempts.
  if (res.error.code !== 'Transient') key = newIdempotencyKey()
}
</script>

<template>
  <section class="start" aria-label="Start inspection">
    <Button
      v-if="!open"
      :label="first ? 'Start inspection' : 'Start another attempt'"
      :severity="first ? undefined : 'secondary'"
      type="button"
      @click="openChooser"
    />
    <div v-else class="chooser" role="group" aria-label="Choose how to answer">
      <div class="options">
        <label :class="['option', { selected: mode === 'form' }]">
          <input v-model="mode" type="radio" name="mode" value="form" :disabled="busy" />
          <span class="title">Questions</span>
          <span class="hint">Answer the policy's questions one at a time.</span>
        </label>
        <label :class="['option', { selected: mode === 'chat', unavailable: chatDown }]">
          <input v-model="mode" type="radio" name="mode" value="chat" :disabled="busy || chatDown" />
          <span class="title">Chat</span>
          <span class="hint">Describe the battery in your own words.</span>
          <span v-if="chatDown" class="note" role="status">Chat is unavailable right now. Use Questions.</span>
        </label>
      </div>
      <Banner v-if="failure" variant="danger" :message="failure" />
      <div class="buttons">
        <Button label="Cancel" severity="secondary" type="button" :disabled="busy" @click="open = false" />
        <Button :label="busy ? 'Saving...' : 'Start'" type="button" :disabled="busy" :loading="busy" @click="start" />
      </div>
    </div>
  </section>
</template>

<style scoped>
.options {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--p-graphite-spacing-3);
}
.option {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-1);
  padding: var(--p-graphite-spacing-3);
  border: 1px solid var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-md);
  cursor: pointer;
}
.option.selected {
  border-color: var(--p-graphite-accent);
}
.option.unavailable {
  opacity: 0.6;
  cursor: not-allowed;
}
.note {
  color: var(--p-graphite-muted);
}
.title {
  font-weight: 600;
}
.hint {
  color: var(--p-graphite-muted);
}
.buttons {
  display: flex;
  justify-content: flex-end;
  gap: var(--p-graphite-spacing-2);
  margin-top: var(--p-graphite-spacing-3);
}
</style>

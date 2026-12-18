<script setup lang="ts">
import Button from 'primevue/button'
import { computed, ref } from 'vue'

import { newIdempotencyKey, removeGuidance, type Clause } from '@/api/policies'
import ConfirmDialog from '@/components/ConfirmDialog.vue'

/** A kept clause in the Review list: the clause on the left, a "Guidance" label on the right. */
const props = defineProps<{ uploadId: string; clause: Clause; editable: boolean }>()
const emit = defineEmits<{ removed: [] }>()

const asking = ref(false)
const failure = ref<string>()
let key = ''
const name = computed(() => `${props.clause.label}, page ${props.clause.page}`)

function ask() {
  failure.value = undefined
  key = newIdempotencyKey()
  asking.value = true
}
async function confirm() {
  const res = await removeGuidance(props.uploadId, props.clause.id, key)
  if (!res.ok) {
    failure.value = res.error.message
    throw new Error(res.error.message)
  }
  asking.value = false
  emit('removed')
}
</script>

<template>
  <article class="row" :aria-label="`Guidance ${clause.label}`">
    <div class="source">
      <p class="ref mono">{{ clause.label }} · page {{ clause.page }}</p>
      <p class="excerpt">{{ clause.text }}</p>
    </div>
    <div class="item">
      <p class="summary">
        <strong>Guidance</strong>
        <span v-if="clause.guidance_drafted" class="ai"> · Drafted by AI</span>
      </p>
      <p class="meta">Shown to technicians. It never changes an outcome.</p>
      <div v-if="editable" class="controls">
        <Button label="Remove guidance" text size="small" severity="danger" :aria-label="`Remove guidance ${clause.label}`" @click="ask" />
      </div>
    </div>
    <ConfirmDialog
      v-model:open="asking"
      :title="`Remove guidance ${clause.label}?`"
      :message="`${name}. Technicians will no longer see this wording.${failure ? ` ${failure}` : ''}`"
      action-label="Remove"
      destructive
      :action="confirm"
    />
  </article>
</template>

<style scoped>
.ai {
  color: var(--p-graphite-muted);
}
.row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  border: 1px solid var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-md);
  overflow: hidden;
}
.source {
  padding: var(--p-graphite-spacing-3);
  background: var(--p-graphite-bg);
  min-width: 0;
}
.item {
  padding: var(--p-graphite-spacing-3);
  background: var(--p-graphite-surface);
  min-width: 0;
}
.ref {
  margin: 0 0 var(--p-graphite-spacing-1);
  color: var(--p-graphite-muted);
}
.excerpt {
  max-height: 12rem;
  overflow-y: auto;
}
.excerpt,
.summary,
.meta {
  margin: 0 0 var(--p-graphite-spacing-1);
  overflow-wrap: anywhere;
}
.meta {
  color: var(--p-graphite-muted);
}
.controls {
  margin-top: var(--p-graphite-spacing-2);
}
.mono {
  font-family: var(--p-graphite-typography-mono-font-family, ui-monospace, monospace);
}
@media (max-width: 720px) {
  .row {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

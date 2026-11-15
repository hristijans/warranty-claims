<script setup lang="ts">
import Button from 'primevue/button'
import { nextTick, onBeforeUnmount, ref, watch } from 'vue'

import { claimDialogSlot, releaseDialogSlot } from './dialogSlot'

const props = defineProps<{
  open: boolean
  title: string
  message: string
  /** Repeats the verb: "Delete", "Submit", "Approve". */
  actionLabel: string
  destructive?: boolean
  /** Awaited; the action button is busy and disabled until it settles. */
  action?: () => unknown
}>()
const emit = defineEmits<{ 'update:open': [value: boolean]; confirm: []; refused: []; failed: [error: unknown] }>()

const token = Symbol('confirm-dialog')
const busy = ref(false)
const root = ref<HTMLElement | null>(null)
const cancelButton = ref<{ $el: HTMLElement } | null>(null)
let trigger: HTMLElement | null = null
const held = ref(false)

function release() {
  if (held.value) {
    releaseDialogSlot(token)
    held.value = false
  }
  window.removeEventListener('keydown', onKeydown, true)
}

function close() {
  emit('update:open', false)
}

function cancel() {
  if (!busy.value) close()
}

function focusables(): HTMLElement[] {
  return [...(root.value?.querySelectorAll<HTMLElement>('button:not(:disabled)') ?? [])]
}

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape') {
    e.preventDefault()
    cancel()
  } else if (e.key === 'Tab') {
    const items = focusables()
    if (!items.length) return e.preventDefault()
    const first = items[0]
    const last = items[items.length - 1]
    const active = document.activeElement
    if (!root.value?.contains(active)) {
      e.preventDefault()
      first.focus()
    } else if (e.shiftKey && active === first) {
      e.preventDefault()
      last.focus()
    } else if (!e.shiftKey && active === last) {
      e.preventDefault()
      first.focus()
    }
  }
}

watch(
  () => props.open,
  async (open) => {
    if (open) {
      if (!claimDialogSlot(token)) {
        // Modals stay one level deep: a second dialog is refused.
        emit('refused')
        close()
        return
      }
      held.value = true
      trigger = document.activeElement instanceof HTMLElement ? document.activeElement : null
      window.addEventListener('keydown', onKeydown, true)
      await nextTick()
      cancelButton.value?.$el.focus()
    } else {
      release()
      const target = trigger
      trigger = null
      await nextTick()
      target?.focus()
    }
  },
  { immediate: true },
)

onBeforeUnmount(release)

async function run() {
  if (busy.value) return
  busy.value = true
  try {
    emit('confirm')
    await props.action?.()
    if (props.open) close()
  } catch (error) {
    // Stay open and re-enable the button so the user can retry or cancel.
    emit('failed', error)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div v-if="props.open && held" class="dialog-scrim">
    <div ref="root" class="dialog" role="dialog" aria-modal="true" :aria-label="props.title">
      <h2 class="dialog-title">{{ props.title }}</h2>
      <p class="dialog-message">{{ props.message }}</p>
      <div class="dialog-actions">
        <Button ref="cancelButton" label="Cancel" severity="secondary" :disabled="busy" @click="cancel" />
        <Button
          :label="busy ? 'Saving...' : props.actionLabel"
          :severity="props.destructive ? 'danger' : undefined"
          :disabled="busy"
          :aria-busy="busy"
          @click="run"
        />
      </div>
    </div>
  </div>
</template>

<style scoped>
.dialog-scrim {
  position: fixed;
  inset: 0;
  z-index: 1000;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--p-graphite-scrim);
}
.dialog {
  box-sizing: border-box;
  width: var(--p-graphite-spacing-dialog-width);
  padding: var(--p-graphite-spacing-5);
  background: var(--p-graphite-surface);
  border-radius: var(--p-graphite-radii-lg);
  box-shadow: var(--p-graphite-shadows-floating);
}
.dialog-title {
  margin: 0 0 var(--p-graphite-spacing-2);
  font-size: var(--p-graphite-typography-title-font-size);
  font-weight: var(--p-graphite-typography-title-font-weight);
}
.dialog-message {
  margin: 0 0 var(--p-graphite-spacing-5);
}
.dialog-actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--p-graphite-spacing-2);
}
</style>

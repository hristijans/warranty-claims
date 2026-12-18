<script setup lang="ts">
import Button from 'primevue/button'
import Dialog from 'primevue/dialog'
import { computed, ref, watch } from 'vue'

import { newIdempotencyKey, photoUrl, removePhoto, setPhoto, type Claim } from '@/api/claims'

import Banner from './Banner.vue'
import ConfirmDialog from './ConfirmDialog.vue'
import PhotoUpload from './PhotoUpload.vue'

const props = defineProps<{ claim: Claim; readonly?: boolean }>()
const emit = defineEmits<{ updated: [claim: Claim] }>()

const EDITABLE = ['opened', 'gathering_evidence']
const editable = computed(() => !props.readonly && EDITABLE.includes(props.claim.status))
const photo = computed(() => props.claim.photo ?? null)

const src = ref<string>()
const zoom = ref(false)
const editing = ref(false)
const pending = ref<string | null>(null)
const busy = ref(false)
const incomplete = ref(false)
const error = ref<string>()
const confirmRemove = ref(false)
let attach: { photo: string; key: string } | null = null
let loadGen = 0

// The signed URL lives five minutes, so it is fetched again whenever the photo changes or the
// full image is opened.
async function fetchUrl(id: string | undefined) {
  const mine = ++loadGen
  if (!id) {
    src.value = undefined
    return
  }
  const res = await photoUrl(id)
  if (mine === loadGen && res.ok) src.value = res.result.url
}
watch(() => photo.value?.id, (id) => void fetchUrl(id), { immediate: true })
async function openZoom() {
  await fetchUrl(photo.value?.id)
  zoom.value = true
}

async function attachPending() {
  if (!pending.value) return
  if (!attach || attach.photo !== pending.value) attach = { photo: pending.value, key: newIdempotencyKey() }
  busy.value = true
  error.value = undefined
  const res = await setPhoto(props.claim.id, pending.value, attach.key)
  busy.value = false
  if (res.ok) {
    attach = null
    pending.value = null
    editing.value = false
    emit('updated', res.result)
  } else {
    error.value = res.error.message
    retry = attachPending
    if (res.error.code !== 'Transient') attach = null
  }
}
watch(pending, (id) => {
  if (id) void attachPending()
})

let removeKey = ''
let removing = false
async function remove() {
  if (removing) return
  removing = true
  if (!removeKey) removeKey = newIdempotencyKey()
  error.value = undefined
  const res = await removePhoto(props.claim.id, removeKey)
  removing = false
  if (res.ok) {
    removeKey = ''
    emit('updated', res.result)
  } else {
    error.value = res.error.message
    retry = remove
    if (res.error.code !== 'Transient') removeKey = ''
  }
}
let retry: () => unknown = attachPending
function retryLast() {
  void retry()
}
</script>

<template>
  <section class="claim-photo" aria-label="Photo">
    <div v-if="photo" class="current">
      <button v-if="src" type="button" class="thumb-link" aria-label="Photo" @click="openZoom">
        <img class="thumb" :src="src" alt="Battery photo thumbnail" />
      </button>
      <span class="muted">{{ photo.name }}</span>
    </div>
    <p v-else-if="!editable" class="muted">No photo.</p>

    <template v-if="editable">
      <div v-if="!editing" class="actions">
        <Button :label="photo ? 'Replace photo' : 'Add photo'" severity="secondary" size="small" type="button" @click="editing = true" />
        <Button v-if="photo" label="Remove photo" severity="secondary" size="small" type="button" @click="confirmRemove = true" />
      </div>
      <div v-else class="editor">
        <PhotoUpload v-model="pending" v-model:incomplete="incomplete" />
        <Button label="Cancel" severity="secondary" size="small" type="button" :disabled="busy" @click="editing = false" />
      </div>
    </template>
    <Banner v-if="error" variant="danger" :message="error" :action="photo || pending ? { label: 'Retry' } : undefined" @action="retryLast" />

    <Dialog v-model:visible="zoom" modal header="Photo" :draggable="false" dismissable-mask>
      <img v-if="src" class="full" :src="src" alt="Battery photo" />
    </Dialog>
    <ConfirmDialog
      v-model:open="confirmRemove"
      title="Remove photo"
      message="Remove this photo from the claim?"
      action-label="Remove photo"
      destructive
      :action="remove"
    />
  </section>
</template>

<style scoped>
.claim-photo {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-2);
}
.current,
.actions,
.editor {
  display: flex;
  align-items: center;
  gap: var(--p-graphite-spacing-3);
}
.thumb-link {
  padding: 0;
  border: 1px solid var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-sm);
  background: none;
  cursor: pointer;
}
.thumb {
  display: block;
  width: 56px;
  aspect-ratio: 1;
  object-fit: cover;
}
.full {
  max-width: 100%;
  max-height: 70vh;
}
.muted {
  color: var(--p-graphite-muted);
}
</style>

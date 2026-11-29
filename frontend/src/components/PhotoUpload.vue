<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'

import { MAX_PHOTO_BYTES, newIdempotencyKey, uploadPhoto } from '@/api/claims'

import FileDrop from './FileDrop.vue'

/** Uploads a chosen photo straight away and reports its id; the id is attached by the caller. */
const photoId = defineModel<string | null>({ default: null })
const uploading = defineModel<boolean>('uploading', { default: false })
/** True while a chosen file has no stored photo yet (uploading or failed). */
const incomplete = defineModel<boolean>('incomplete', { default: false })
const emit = defineEmits<{ failed: [message: string] }>()

const file = ref<File | null>(null)
const failed = ref(false)
const preview = ref<string>()
let key = ''
let generation = 0

function setPreview(f: File | null) {
  if (preview.value) URL.revokeObjectURL(preview.value)
  preview.value = f ? URL.createObjectURL(f) : undefined
}
onBeforeUnmount(() => setPreview(null))

async function send() {
  if (!file.value) return
  const mine = ++generation
  uploading.value = true
  failed.value = false
  const res = await uploadPhoto(file.value, key)
  if (mine !== generation) return
  uploading.value = false
  if (res.ok) photoId.value = res.result.id
  else {
    failed.value = true
    emit('failed', res.error.message)
    if (res.error.code === 'Validation') key = newIdempotencyKey()
  }
}
function select(f: File) {
  file.value = f
  photoId.value = null
  key = newIdempotencyKey()
  setPreview(f)
  void send()
}
function clear() {
  generation++
  file.value = null
  photoId.value = null
  uploading.value = false
  failed.value = false
  setPreview(null)
}
watch(photoId, (id, prev) => {
  if (id === null && prev !== null && file.value && !uploading.value) {
    file.value = null
    failed.value = false
    setPreview(null)
  }
})
watch([file, photoId, uploading, failed], () => {
  incomplete.value = file.value !== null && photoId.value === null
})
</script>

<template>
  <div>
    <FileDrop
      accept=".jpg,.jpeg,.png,image/jpeg,image/png"
      type-label="photo"
      type-message="File type not accepted (JPG or PNG)."
      :max-bytes="MAX_PHOTO_BYTES"
      :file="file"
      :busy="uploading"
      :failed="failed"
      :preview-url="preview"
      @select="select"
      @clear="clear"
      @retry="send"
    />
    <p class="caption">JPG or PNG, up to 10 MB.</p>
  </div>
</template>

<style scoped>
.caption {
  margin: var(--p-graphite-spacing-1) 0 0;
  color: var(--p-graphite-muted);
  font-size: var(--p-graphite-typography-caption-font-size);
}
</style>

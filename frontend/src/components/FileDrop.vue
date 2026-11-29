<script setup lang="ts">
import Button from 'primevue/button'
import { computed, ref } from 'vue'

const props = withDefaults(
  defineProps<{
    /** Extensions and MIME types accepted by the picker, e.g. ".pdf,application/pdf". */
    accept: string
    /** Short name of the accepted type for the message, e.g. "PDF". */
    typeLabel: string
    maxBytes: number
    file?: File | null
    /** An upload is in flight: the control is disabled. */
    busy?: boolean
    /** The last upload failed: shows "Upload failed. Try again." with Retry. */
    failed?: boolean
    /** Overrides the type-rejection message, e.g. "File type not accepted (JPG or PNG)." */
    typeMessage?: string
    /** Thumbnail shown beside the file name once a file is chosen. */
    previewUrl?: string
  }>(),
  { file: null, busy: false, failed: false, typeMessage: undefined, previewUrl: undefined },
)
const emit = defineEmits<{ select: [file: File]; clear: []; retry: [] }>()

const input = ref<HTMLInputElement>()
const dragging = ref(false)
const problem = ref<string>()

const extensions = computed(() => props.accept.split(',').map((a) => a.trim().toLowerCase()))
const limitText = computed(() => `${Math.round(props.maxBytes / (1024 * 1024))} MB`)

function check(file: File): string | undefined {
  if (file.size === 0) return 'The file is empty.'
  if (file.size > props.maxBytes) return `File is too large (max ${limitText.value}).`
  const name = file.name.toLowerCase()
  const ok = extensions.value.some((a) => (a.startsWith('.') ? name.endsWith(a) : file.type === a))
  return ok ? undefined : (props.typeMessage ?? `File type not accepted (${props.typeLabel} only).`)
}

function choose(file: File | undefined) {
  if (!file || props.busy) return
  problem.value = check(file)
  if (!problem.value) emit('select', file)
}
function onPick(e: Event) {
  const el = e.target as HTMLInputElement
  choose(el.files?.[0])
  el.value = '' // picking the same file again must fire change
}
function onDrop(e: DragEvent) {
  dragging.value = false
  choose(e.dataTransfer?.files?.[0])
}
function remove() {
  if (props.busy) return
  problem.value = undefined
  emit('clear')
}
const size = (bytes: number) => (bytes >= 1048576 ? `${(bytes / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`)
</script>

<template>
  <div class="file-drop">
    <div
      :class="['fd-zone', { 'fd-over': dragging, 'fd-busy': props.busy, 'fd-error': problem || props.failed }]"
      @dragover.prevent="dragging = !props.busy"
      @dragleave="dragging = false"
      @drop.prevent="onDrop"
    >
      <template v-if="props.file">
        <img v-if="props.previewUrl" class="fd-thumb" :src="props.previewUrl" alt="Photo preview" />
        <span class="fd-name">{{ props.file.name }}</span>
        <span class="fd-size">{{ size(props.file.size) }}</span>
        <Button v-if="!props.busy" label="Remove file" severity="secondary" size="small" type="button" @click="remove" />
        <span v-else class="fd-uploading" role="status">Uploading...</span>
      </template>
      <template v-else>
        <span class="fd-hint">Drop a {{ props.typeLabel }} here ({{ limitText }} max) or</span>
        <Button label="Choose file" severity="secondary" size="small" type="button" :disabled="props.busy" @click="input?.click()" />
      </template>
      <input ref="input" class="fd-input" type="file" :accept="props.accept" tabindex="-1" aria-hidden="true" @change="onPick" />
    </div>
    <p v-if="problem" class="fd-message" role="alert">{{ problem }}</p>
    <p v-else-if="props.failed" class="fd-message" role="alert">
      Upload failed. Try again.
      <Button label="Retry" severity="secondary" size="small" type="button" @click="emit('retry')" />
    </p>
  </div>
</template>

<style scoped>
.fd-zone {
  display: flex;
  align-items: center;
  gap: var(--p-graphite-spacing-3);
  padding: var(--p-graphite-spacing-4);
  border: 1px dashed var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-md);
  background: var(--p-graphite-surface);
}
.fd-over {
  border-color: var(--p-graphite-info);
  background: var(--p-graphite-info-tint);
}
.fd-busy {
  opacity: 0.7;
}
.fd-error {
  border-color: var(--p-graphite-danger);
}
.fd-hint,
.fd-size {
  color: var(--p-graphite-muted);
}
.fd-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-weight: 600;
}
.fd-thumb {
  width: 40px;
  aspect-ratio: 1;
  object-fit: cover;
  border-radius: var(--p-graphite-radii-sm);
}
.fd-input {
  display: none;
}
.fd-message {
  display: flex;
  align-items: center;
  gap: var(--p-graphite-spacing-2);
  margin: var(--p-graphite-spacing-2) 0 0;
  color: var(--p-graphite-danger);
}
</style>

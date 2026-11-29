<script setup lang="ts">
import Button from 'primevue/button'
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import { listUploads, MAX_PDF_BYTES, newIdempotencyKey, reupload, type PolicyUpload } from '@/api/policies'
import DataTable from '@/components/DataTable.vue'
import EmptyState from '@/components/EmptyState.vue'
import FileDrop from '@/components/FileDrop.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { EMPTY_STATES, type PolicyStatus } from '@/components/types'

const POLL_MS = 3000
const VERSION: Record<string, PolicyStatus> = {
  draft: 'Ready for review',
  in_review: 'In review',
  approved: 'Active',
  archived: 'Archived',
}
const STATUS: Record<string, PolicyStatus> = {
  ingesting: 'Ingesting',
  ready_for_review: 'Ready for review',
  ingestion_failed: 'Ingestion failed',
}

const router = useRouter()
const columns = [
  { key: 'brand_name', header: 'Brand', searchable: true },
  { key: 'types', header: 'Battery types', searchable: true },
  { key: 'file_name', header: 'File', searchable: true },
  { key: 'status', header: 'Status' },
  { key: 'created_at', header: 'Uploaded' },
  { key: 'actions', header: '' },
]

const uploads = ref<PolicyUpload[]>([])
const loading = ref(true)
const loadError = ref<string>()
let inFlight = false
// Bumped when a local change lands, so an older list response cannot undo it.
let generation = 0
let timer: ReturnType<typeof setInterval> | undefined

async function load(quiet = false) {
  if (inFlight) return
  inFlight = true
  const started = generation
  if (!quiet) {
    loading.value = true
    loadError.value = undefined
  }
  try {
    const res = await listUploads()
    if (res.ok) {
      if (started === generation) uploads.value = res.result
      loadError.value = undefined
      // A row that is no longer failed cannot be uploaded again.
      const current = target.value && uploads.value.find((u) => u.id === target.value!.id)
      if (target.value && current?.status !== 'ingestion_failed' && !sending.value) cancel()
    } else if (!quiet) loadError.value = res.error.message
  } finally {
    loading.value = false
    inFlight = false
  }
}

onMounted(() => {
  void load()
  // Rows still ingesting change on their own, so refresh quietly until none are left.
  timer = setInterval(() => {
    if (uploads.value.some((u) => u.status === 'ingesting')) void load(true)
  }, POLL_MS)
})
onBeforeUnmount(() => clearInterval(timer))

const rows = computed(() =>
  uploads.value.map((u) => ({
    id: u.id,
    brand_name: u.brand.name,
    types: u.battery_types.map((t) => t.name).join(', '),
    file_name: u.file_name,
    status: u.status,
    version_status: u.version_status ?? '',
    created_at: u.created_at,
    failure_message: u.failure_message ?? '',
  })),
)
const formatTime = (iso: string) => {
  const t = new Date(iso)
  return Number.isNaN(t.getTime()) ? iso : t.toLocaleString()
}
const label = (status: string, version?: string | null): PolicyStatus =>
  status !== 'ready_for_review' || !version ? (STATUS[status] ?? 'Ingesting') : (VERSION[version] ?? 'Ready for review')
const goUpload = () => router.push('/policies/upload')
// Only a policy that finished extracting can be opened.
const open = (id: string) => {
  const row = uploads.value.find((u) => u.id === id)
  if (!row?.openable) return
  const settled = row.version_status === 'approved' || row.version_status === 'archived'
  void router.push(settled ? `/policies/${id}/view` : `/policies/${id}`)
}

// Upload the file again, for a failed row. The failed attempt stays in the history.
const target = ref<PolicyUpload | null>(null)
const file = ref<File | null>(null)
const sending = ref(false)
const failed = ref(false)
const sendError = ref<string>()
let attempt: { sig: string; key: string } | null = null

function askReupload(id: string) {
  if (sending.value) return
  target.value = uploads.value.find((u) => u.id === id) ?? null
  file.value = null
  failed.value = false
  sendError.value = undefined
  attempt = null
}
function cancel() {
  if (sending.value) return
  target.value = null
  file.value = null
}
async function send() {
  const upload = target.value
  const chosen = file.value
  if (!upload || !chosen || sending.value) return
  // The same file (name, size, date) keeps its key so Retry is idempotent; another file is a new attempt.
  const sig = `${upload.id}|${chosen.name}|${chosen.size}|${chosen.lastModified}`
  if (!attempt || attempt.sig !== sig) attempt = { sig, key: newIdempotencyKey() }
  sending.value = true
  failed.value = false
  sendError.value = undefined
  const res = await reupload(upload.id, chosen, attempt.key)
  sending.value = false
  if (res.ok) {
    generation++
    uploads.value = uploads.value.map((u) => (u.id === upload.id ? res.result : u))
    target.value = null
    file.value = null
    attempt = null
  } else if (res.error.code === 'Validation') {
    sendError.value = res.error.message
    attempt = null
  } else {
    failed.value = true
    // Only a transient failure may replay the same key; any other answer is final for that key.
    if (res.error.code !== 'Transient') attempt = null
  }
}
</script>

<template>
  <main class="screen">
    <header class="head">
      <h1>Policies</h1>
      <Button v-if="uploads.length || loadError" label="Upload policy" @click="goUpload" />
    </header>

    <section v-if="target" class="reupload" aria-label="Upload the file again">
      <p>Upload the file again for {{ target.brand.name }}. The failed file stays in the history.</p>
      <FileDrop
        accept=".pdf,application/pdf"
        type-label="PDF"
        :max-bytes="MAX_PDF_BYTES"
        :file="file"
        :busy="sending"
        :failed="failed"
        @select="((file = $event), (failed = false), (sendError = undefined))"
        @clear="((file = null), (failed = false))"
        @retry="send"
      />
      <p v-if="sendError" class="send-error" role="alert">{{ sendError }}</p>
      <div class="reupload-actions">
        <Button :label="sending ? 'Uploading...' : 'Upload'" :disabled="!file || sending" @click="send" />
        <Button label="Cancel" severity="secondary" :disabled="sending" @click="cancel" />
      </div>
    </section>

    <DataTable :columns="columns" :rows="rows" sort-key="created_at" :loading="loading" :error="loadError" @retry="load()" @row-click="open">
      <template #cell-status="{ row }">
        <StatusBadge :status="label(String(row.status), String(row.version_status))" />
        <span v-if="row.status === 'ingestion_failed'" class="fail-note" role="alert" :title="String(row.failure_message)">{{ row.failure_message }}</span>
      </template>
      <template #cell-created_at="{ row }">{{ formatTime(String(row.created_at)) }}</template>
      <template #cell-actions="{ row }">
        <Button
          v-if="row.status === 'ingestion_failed'"
          label="Upload the file again"
          severity="secondary"
          size="small"
          @click.stop="askReupload(String(row.id))"
        />
      </template>
      <template #empty>
        <EmptyState v-bind="EMPTY_STATES.policies" @action="goUpload" />
      </template>
    </DataTable>
  </main>
</template>

<style scoped>
.screen {
  padding: var(--p-graphite-spacing-6);
}
.head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.reupload {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-2);
  margin-bottom: var(--p-graphite-spacing-4);
  padding: var(--p-graphite-spacing-3);
  border: 1px solid var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-md);
}
.reupload-actions {
  display: flex;
  gap: var(--p-graphite-spacing-2);
}
.send-error {
  margin: 0;
  color: var(--p-graphite-danger);
}
.fail-note {
  display: inline-block;
  max-width: 24rem;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  vertical-align: bottom;
  margin-left: var(--p-graphite-spacing-2);
  color: var(--p-graphite-danger);
  font-size: var(--p-graphite-typography-caption-font-size);
}
</style>

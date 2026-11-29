<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { getVersionView, listGuidance, type GuidanceItem, type VersionView } from '@/api/policies'
import Banner from '@/components/Banner.vue'
import EmptyState from '@/components/EmptyState.vue'
import StatusBadge from '@/components/StatusBadge.vue'

import { ANSWER_LABEL } from './ruleDraft'

/** Read-only view of an approved or archived version: nothing here can be edited or saved. */
const route = useRoute()
const router = useRouter()
const uploadId = String(route.params.id)

const view = ref<VersionView>()
const guidance = ref<GuidanceItem[]>([])
const loading = ref(true)
const loadError = ref<string>()

async function load() {
  loading.value = true
  loadError.value = undefined
  const res = await getVersionView(uploadId)
  if (!res.ok) {
    loadError.value = res.error.message
    loading.value = false
    return
  }
  // A version still being worked on belongs in the editor.
  if (res.result.status === 'draft' || res.result.status === 'in_review') {
    await router.replace(`/policies/${uploadId}`)
    return
  }
  view.value = res.result
  const g = await listGuidance(uploadId)
  guidance.value = g.ok ? g.result.guidance : []
  loading.value = false
}
onMounted(load)

const when = (iso?: string | null) => {
  if (!iso) return ''
  const t = new Date(iso)
  return Number.isNaN(t.getTime()) ? iso : t.toLocaleString()
}
const badge = computed(() => (view.value?.status === 'approved' ? 'Active' : 'Archived'))
const STATUS_TEXT: Record<string, string> = { draft: 'Ready for review', in_review: 'In review', approved: 'Active', archived: 'Archived' }
const range = (q: { unit?: string | null; valid_range?: { lower?: string | null; upper?: string | null } | null }) =>
  q.valid_range ? `${q.valid_range.lower ?? ''} to ${q.valid_range.upper ?? ''}${q.unit ? ` ${q.unit}` : ''}` : ''
const openClause = (id: string) => router.push(`/policies/${uploadId}?clause=${id}`)
</script>

<template>
  <div class="version">
    <p v-if="loading" class="muted" role="status">Loading...</p>
    <Banner v-else-if="loadError" variant="danger" :message="loadError" :action="{ label: 'Retry' }" @action="load" />
    <EmptyState v-else-if="!view" title="This policy version cannot be shown." :action="{ label: 'Back to policies' }" @action="router.push('/policies')" />
    <template v-else>
      <header class="head">
        <h1>{{ view.brand }}</h1>
        <span class="types">{{ view.battery_types.join(', ') }}</span>
        <StatusBadge :status="badge" />
      </header>
      <p class="meta">
        Approved by {{ view.approved_by ?? 'unknown' }} on <span class="mono">{{ when(view.approved_at) }}</span>
        <template v-if="view.replaced_by">
          · Replaced on <span class="mono">{{ when(view.archived_at) }}</span> by the version approved
          <span class="mono">{{ when(view.replaced_by.approved_at) }}</span>
          (<a href="#" @click.prevent="router.push(`/policies/${view.replaced_by.upload_id}/view`)">open it</a>)
        </template>
      </p>

      <section aria-label="Questions">
        <h2>Questions</h2>
        <EmptyState v-if="!view.content.questions.length" title="No questions." />
        <ol class="items">
          <li v-for="q in view.content.questions" :key="q.id">
            <p class="summary">{{ q.text }}</p>
            <p class="meta">
              {{ ANSWER_LABEL[q.answer_type] }}<template v-if="range(q)"> · {{ range(q) }}</template>
              <template v-if="q.options.length"> · {{ q.options.join(', ') }}</template>
              <template v-if="q.trigger_summary"> · ask only when {{ q.trigger_summary }}</template>
            </p>
            <a v-if="q.clause" href="#" @click.prevent="openClause(q.clause.id)">{{ q.clause.label }}</a>
          </li>
        </ol>
      </section>

      <section aria-label="Rules">
        <h2>Rules</h2>
        <EmptyState v-if="!view.content.rules.length" title="No rules." />
        <ol class="items">
          <li v-for="r in view.content.rules" :key="r.id">
            <p class="summary">{{ r.summary }}</p>
            <p class="meta"><strong>{{ r.outcome }}</strong> · priority <span class="mono">{{ r.priority }}</span></p>
            <a v-if="r.clause" href="#" @click.prevent="openClause(r.clause.id)">{{ r.clause.label }}</a>
          </li>
        </ol>
      </section>

      <section aria-label="Guidance">
        <h2>Guidance</h2>
        <p v-if="!guidance.length" class="muted">No guidance text.</p>
        <ol class="items">
          <li v-for="g in guidance" :key="g.clause_id">
            <p class="summary">{{ g.text }}</p>
            <a href="#" @click.prevent="openClause(g.clause_id)">{{ g.label }} · page {{ g.page }}</a>
          </li>
        </ol>
      </section>

      <section aria-label="Version history">
        <h2>Version history</h2>
        <ul class="items">
          <li v-for="h in view.history" :key="h.upload_id">
            <template v-if="h.current">{{ STATUS_TEXT[h.status] ?? h.status }} · this version</template>
            <a v-else href="#" @click.prevent="router.push(['draft', 'in_review'].includes(h.status) ? `/policies/${h.upload_id}` : `/policies/${h.upload_id}/view`)">{{ STATUS_TEXT[h.status] ?? h.status }}</a>
            <span class="meta"> · {{ h.approved_at ? `approved by ${h.approved_by ?? 'unknown'} on ${when(h.approved_at)}` : `created ${when(h.created_at)}` }}</span>
          </li>
        </ul>
      </section>
    </template>
  </div>
</template>

<style scoped>
.version {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-3);
}
.head {
  display: flex;
  align-items: center;
  gap: var(--p-graphite-spacing-3);
}
h1,
h2 {
  margin: 0;
}
.muted,
.meta,
.types {
  color: var(--p-graphite-muted);
}
.items {
  margin: 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-2);
}
.items li {
  padding: var(--p-graphite-spacing-2) var(--p-graphite-spacing-3);
  border: 1px solid var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-md);
  background: var(--p-graphite-surface);
}
.summary {
  margin: 0;
}
</style>

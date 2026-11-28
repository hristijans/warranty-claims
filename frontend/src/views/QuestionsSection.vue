<script setup lang="ts">
import Button from 'primevue/button'
import { computed, ref } from 'vue'

import {
  deleteQuestion,
  inUse,
  moveQuestion,
  newIdempotencyKey,
  type Clause,
  type FactView,
  type QuestionView,
  type RuleSet,
} from '@/api/policies'
import Banner from '@/components/Banner.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import EmptyState from '@/components/EmptyState.vue'

import { isStale } from './editorSave'
import FlagChip from './FlagChip.vue'
import QuestionForm from './QuestionForm.vue'
import { ANSWER_LABEL } from './ruleDraft'

const props = defineProps<{ uploadId: string; facts: FactView[]; questions: QuestionView[]; clauses: Clause[]; editable: boolean }>()
const emit = defineEmits<{ updated: [ruleSet: RuleSet]; 'open-clause': [clauseId: string]; stale: [message: string] }>()

const open = ref(false)
const editing = ref<QuestionView>()
const notice = ref<string>()

function startCreate() {
  notice.value = undefined
  editing.value = undefined
  open.value = true
}
function startEdit(q: QuestionView) {
  notice.value = undefined
  editing.value = q
  open.value = true
}
function saved(next: RuleSet) {
  open.value = false
  emit('updated', next)
}
function staleSave(message: string) {
  open.value = false
  emit('stale', message)
}

const moving = ref(false)
async function move(q: QuestionView, direction: 'up' | 'down') {
  if (moving.value) return
  moving.value = true
  const res = await moveQuestion(props.uploadId, q.id, direction, q.content_hash, newIdempotencyKey())
  moving.value = false
  if (res.ok) emit('updated', res.result)
  else if (isStale(res.error)) emit('stale', res.error.message)
  else notice.value = res.error.message
}

const target = ref<QuestionView | null>(null)
let deleteKey = ''
function askDelete(q: QuestionView) {
  deleteKey = newIdempotencyKey()
  target.value = q
}
async function confirmDelete() {
  const q = target.value
  if (!q) return
  const res = await deleteQuestion(props.uploadId, q.id, q.content_hash, deleteKey)
  if (res.ok) {
    target.value = null
    emit('updated', res.result)
    return
  }
  if (isStale(res.error)) {
    target.value = null
    emit('stale', res.error.message)
    return
  }
  const used = inUse(res.error)
  if (used) {
    notice.value = `In use by ${used.count} ${used.count === 1 ? 'question' : 'questions'}. Archive or reassign first.`
    target.value = null
    return
  }
  notice.value = res.error.message
  target.value = null
}
const dialogOpen = computed({
  get: () => target.value !== null,
  set: (v: boolean) => {
    if (!v) target.value = null
  },
})
</script>

<template>
  <section class="questions" aria-label="Questions">
    <header class="head">
      <h3>Questions</h3>
      <Button v-if="editable && questions.length && facts.length" label="Add question" size="small" @click="startCreate" />
    </header>

    <Banner v-if="notice" variant="warning" :message="notice" />

    <QuestionForm
      v-if="open"
      :key="editing?.id ?? 'new'"
      :upload-id="uploadId"
      :facts="facts"
      :questions="questions"
      :clauses="clauses"
      :question="editing"
      @saved="saved"
      @stale="staleSave"
      @cancel="open = false"
    />

    <template v-if="!questions.length && !open">
      <EmptyState v-if="facts.length" title="No questions yet." :action="editable ? { label: 'Add question' } : undefined" @action="startCreate" />
      <template v-else>
        <EmptyState title="No questions yet." />
        <p class="muted">Add a fact on the Rules tab first.</p>
      </template>
    </template>
    <table v-if="questions.length" class="table">
      <thead>
        <tr><th class="num">#</th><th>Question</th><th>Fact</th><th>Answer</th><th>Ask only when</th><th>Clause</th><th /></tr>
      </thead>
      <tbody>
        <tr v-for="(q, i) in questions" :key="q.id">
          <td class="num mono">{{ i + 1 }}</td>
          <td class="cut" :title="q.text">{{ q.text }}<FlagChip v-for="fl in q.flags" :key="fl.id" :resolved="fl.resolved" class="flag" :title="fl.note" /></td>
          <td class="cut">{{ q.fact_name }}</td>
          <td>{{ ANSWER_LABEL[q.answer_type] }}</td>
          <td class="cut muted" :title="q.trigger_summary ?? ''">{{ q.trigger_summary ?? 'Always' }}</td>
          <td><button v-if="q.clause" type="button" class="link mono" @click="emit('open-clause', q.clause.id)">{{ q.clause.label }}</button></td>
          <td class="row-actions">
            <template v-if="editable">
              <Button label="Up" text size="small" :aria-label="`Move ${q.text} up`" :disabled="i === 0 || moving" @click="move(q, 'up')" />
              <Button label="Down" text size="small" :aria-label="`Move ${q.text} down`" :disabled="i === questions.length - 1 || moving" @click="move(q, 'down')" />
              <Button label="Edit" text size="small" :aria-label="`Edit question ${q.id}`" @click="startEdit(q)" />
              <Button label="Delete" text size="small" severity="danger" :aria-label="`Delete question ${q.id}`" @click="askDelete(q)" />
            </template>
          </td>
        </tr>
      </tbody>
    </table>

    <ConfirmDialog
      v-model:open="dialogOpen"
      :title="`Delete question ${target?.id ?? ''}?`"
      :message="`${target?.text ?? ''} Technicians will no longer be asked it.`"
      action-label="Delete"
      destructive
      :action="confirmDelete"
    />
  </section>
</template>

<style scoped>
.questions {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-2);
}
.head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
h3 {
  margin: 0;
}
.table {
  width: 100%;
  border-collapse: collapse;
  table-layout: fixed;
}
.table th {
  text-align: left;
  color: var(--p-graphite-muted);
  font-weight: 500;
}
.table td {
  height: var(--p-graphite-spacing-row-height);
  padding: 0 var(--p-graphite-spacing-2);
  border-bottom: 1px solid var(--p-graphite-border);
}
.cut {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.num {
  width: 2.5rem;
  text-align: right;
}
.row-actions {
  width: 14rem;
  text-align: right;
  white-space: nowrap;
}
.link {
  background: none;
  border: 0;
  padding: 0;
  color: var(--p-graphite-accent);
  cursor: pointer;
}
.flag {
  margin-left: var(--p-graphite-spacing-2);
}
.muted {
  color: var(--p-graphite-muted);
}
.mono {
  font-family: var(--p-graphite-typography-mono-font-family, ui-monospace, monospace);
}
</style>

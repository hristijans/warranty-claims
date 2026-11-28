<script setup lang="ts">
import Button from 'primevue/button'
import Checkbox from 'primevue/checkbox'
import InputText from 'primevue/inputtext'
import Select from 'primevue/select'
import { computed, ref } from 'vue'

import {
  createFact,
  deleteFact,
  inUse,
  newIdempotencyKey,
  updateFact,
  type FactInput,
  type FactType,
  type FactView,
  type RuleSet,
} from '@/api/policies'
import Banner from '@/components/Banner.vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'

const props = defineProps<{ uploadId: string; facts: FactView[]; editable: boolean }>()
const emit = defineEmits<{ updated: [ruleSet: RuleSet] }>()

const TYPES: { value: FactType; label: string }[] = [
  { value: 'boolean', label: 'Yes/No' },
  { value: 'number', label: 'Number' },
  { value: 'choice', label: 'Single choice' },
  { value: 'multi_choice', label: 'Multi choice' },
  { value: 'text', label: 'Free text' },
  { value: 'file', label: 'File' },
]
const typeLabel = (t: FactType) => TYPES.find((x) => x.value === t)?.label ?? t

interface Draft {
  name: string
  type: FactType
  unit: string
  lower: string
  upper: string
  lowerClosed: boolean
  upperClosed: boolean
  options: string[]
}
const blank = (): Draft => ({ name: '', type: 'boolean', unit: '', lower: '', upper: '', lowerClosed: true, upperClosed: true, options: ['', ''] })

const open = ref(false)
const editingId = ref<string | null>(null)
const draft = ref<Draft>(blank())
const saving = ref(false)
const errors = ref<Record<string, string>>({})
const saveError = ref<string>()
const notice = ref<string>()
let attempt: { sig: string; key: string } | null = null

const isChoice = computed(() => draft.value.type === 'choice' || draft.value.type === 'multi_choice')

function startCreate() {
  draft.value = blank()
  editingId.value = null
  reset()
  open.value = true
}
function startEdit(f: FactView) {
  draft.value = {
    name: f.name,
    type: f.type,
    unit: f.unit ?? '',
    lower: f.valid_range?.lower ?? '',
    upper: f.valid_range?.upper ?? '',
    lowerClosed: f.valid_range?.lower_closed ?? true,
    upperClosed: f.valid_range?.upper_closed ?? true,
    options: f.options.length ? [...f.options] : ['', ''],
  }
  editingId.value = f.id
  reset()
  open.value = true
}
function reset() {
  errors.value = {}
  saveError.value = undefined
  notice.value = undefined
  attempt = null
}
function close() {
  if (!saving.value) open.value = false
}

function body(): FactInput {
  const d = draft.value
  const input: FactInput = { name: d.name, type: d.type, options: [] }
  if (d.type === 'number') {
    input.unit = d.unit
    input.valid_range = { lower: d.lower.trim(), upper: d.upper.trim(), lower_closed: d.lowerClosed, upper_closed: d.upperClosed }
  }
  if (isChoice.value) input.options = d.options
  return input
}

async function save() {
  if (saving.value) return
  const input = body()
  const sig = JSON.stringify([editingId.value, input])
  if (!attempt || attempt.sig !== sig) attempt = { sig, key: newIdempotencyKey() }
  saving.value = true
  errors.value = {}
  saveError.value = undefined
  const id = editingId.value
  const res = id === null ? await createFact(props.uploadId, input, attempt.key) : await updateFact(props.uploadId, id, input, attempt.key)
  saving.value = false
  if (res.ok) {
    attempt = null
    open.value = false
    emit('updated', res.result)
    return
  }
  const used = inUse(res.error)
  if (used) {
    attempt = null
    saveError.value = `In use by ${used.count} rules and questions. Change those first.`
  } else if (res.error.code === 'Validation') {
    attempt = null
    const next: Record<string, string> = {}
    const d = res.error.details
    for (const f of ['name', 'type', 'unit', 'valid_range', 'options']) {
      // Nested input errors arrive as "valid_range.lower"; show them under the whole field.
      const hit = Array.isArray(d) ? d.find((e) => e.field === f || e.field?.startsWith(`${f}.`)) : undefined
      if (hit) next[f] = hit.message
    }
    errors.value = next
    if (!Object.keys(next).length) saveError.value = res.error.message
  } else saveError.value = res.error.message
}

// Delete
const target = ref<FactView | null>(null)
let deleteKey = ''
const inUseNote = (n: number) => `In use by ${n} rules and questions. Archive or reassign first.`
function askDelete(f: FactView) {
  notice.value = undefined
  if (f.used_by > 0) {
    notice.value = inUseNote(f.used_by)
    return
  }
  deleteKey = newIdempotencyKey()
  target.value = f
}
async function confirmDelete() {
  const f = target.value
  if (!f) return
  const res = await deleteFact(props.uploadId, f.id, deleteKey)
  if (res.ok) {
    target.value = null
    emit('updated', res.result)
    return
  }
  const used = inUse(res.error)
  if (used) {
    notice.value = inUseNote(used.count)
    target.value = null
    return
  }
  throw new Error(res.error.message)
}
const dialogOpen = computed({
  get: () => target.value !== null,
  set: (v: boolean) => {
    if (!v) target.value = null
  },
})

const range = (f: FactView) => {
  const r = f.valid_range
  if (!r) return ''
  return `${r.lower_closed ? '[' : '('}${r.lower ?? ''}, ${r.upper ?? ''}${r.upper_closed ? ']' : ')'}${f.unit ? ` ${f.unit}` : ''}`
}
</script>

<template>
  <section class="facts" aria-label="Facts">
    <header class="head">
      <h3>Facts</h3>
      <Button v-if="editable" label="Add fact" severity="secondary" size="small" @click="startCreate" />
    </header>
    <Banner v-if="notice" variant="warning" :message="notice" />

    <form v-if="open" class="panel" novalidate @submit.prevent="save">
      <label class="field">
        <span>Name</span>
        <InputText v-model="draft.name" name="name" aria-label="Fact name" :invalid="!!errors.name" />
        <small v-if="errors.name" class="error" role="alert">{{ errors.name }}</small>
      </label>
      <label class="field">
        <span>Type</span>
        <Select v-model="draft.type" :options="TYPES" option-label="label" option-value="value" aria-label="Fact type" />
        <small v-if="errors.type" class="error" role="alert">{{ errors.type }}</small>
      </label>
      <template v-if="draft.type === 'number'">
        <label class="field">
          <span>Unit</span>
          <InputText v-model="draft.unit" name="unit" aria-label="Unit" />
          <small v-if="errors.unit" class="error" role="alert">{{ errors.unit }}</small>
        </label>
        <fieldset class="range">
          <legend>Valid range</legend>
          <InputText v-model="draft.lower" class="mono" name="lower" aria-label="Lower bound" />
          <label class="check"><Checkbox v-model="draft.lowerClosed" binary input-id="lower-closed" /> closed</label>
          <InputText v-model="draft.upper" class="mono" name="upper" aria-label="Upper bound" />
          <label class="check"><Checkbox v-model="draft.upperClosed" binary input-id="upper-closed" /> closed</label>
          <small v-if="errors.valid_range" class="error" role="alert">{{ errors.valid_range }}</small>
        </fieldset>
      </template>
      <fieldset v-if="isChoice" class="options">
        <legend>Options</legend>
        <div v-for="(_, i) in draft.options" :key="i" class="option">
          <InputText v-model="draft.options[i]" :aria-label="`Option ${i + 1}`" />
          <Button
            type="button"
            label="Remove"
            text
            size="small"
            :aria-label="`Remove option ${i + 1}`"
            :disabled="draft.options.length <= 2"
            @click="draft.options.splice(i, 1)"
          />
        </div>
        <Button type="button" label="Add option" text size="small" :disabled="draft.options.length >= 50" @click="draft.options.push('')" />
        <small v-if="errors.options" class="error" role="alert">{{ errors.options }}</small>
      </fieldset>
      <Banner v-if="saveError" variant="danger" :message="saveError" :action="{ label: 'Retry' }" @action="save" />
      <div class="actions">
        <Button type="button" label="Cancel" severity="secondary" :disabled="saving" @click="close" />
        <Button type="submit" :label="saving ? 'Saving...' : 'Save fact'" :disabled="saving" :aria-busy="saving" />
      </div>
    </form>

    <p v-if="!facts.length && !open" class="muted">No facts yet. Add the facts your rules will read.</p>
    <ul v-if="facts.length" class="list">
      <li v-for="f in facts" :key="f.id" class="fact">
        <span class="name">{{ f.name }}</span>
        <span class="muted">{{ typeLabel(f.type) }}</span>
        <span v-if="f.type === 'number'" class="mono muted">{{ range(f) }}</span>
        <span v-else-if="f.options.length" class="muted">{{ f.options.join(', ') }}</span>
        <span v-if="!f.asked" class="muted note">Not asked by a question</span>
        <span v-if="editable" class="row-actions">
          <Button label="Edit" text size="small" :aria-label="`Edit ${f.name}`" @click="startEdit(f)" />
          <Button label="Delete" text size="small" severity="danger" :aria-label="`Delete ${f.name}`" @click="askDelete(f)" />
        </span>
      </li>
    </ul>

    <ConfirmDialog
      v-model:open="dialogOpen"
      :title="`Delete ${target?.name ?? ''}?`"
      message="This cannot be undone."
      action-label="Delete"
      destructive
      :action="confirmDelete"
    />
  </section>
</template>

<style scoped>
.facts {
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
.panel {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-3);
  padding: var(--p-graphite-spacing-3);
  border: 1px solid var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-md);
}
.field {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-1);
}
.range,
.options {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--p-graphite-spacing-2);
  border: 0;
  padding: 0;
  margin: 0;
}
.option {
  display: flex;
  gap: var(--p-graphite-spacing-2);
  width: 100%;
}
.check {
  display: inline-flex;
  align-items: center;
  gap: var(--p-graphite-spacing-1);
}
.error {
  color: var(--p-graphite-danger);
  width: 100%;
}
.actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--p-graphite-spacing-2);
}
.list {
  list-style: none;
  margin: 0;
  padding: 0;
}
.fact {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--p-graphite-spacing-3);
  min-height: var(--p-graphite-spacing-row-height);
  border-bottom: 1px solid var(--p-graphite-border);
}
.name {
  font-weight: 600;
}
.row-actions {
  margin-left: auto;
}
.muted {
  color: var(--p-graphite-muted);
}
.note {
  font-size: 0.85em;
}
.mono {
  font-family: var(--p-graphite-typography-mono-font-family, ui-monospace, monospace);
}
</style>

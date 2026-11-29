<script setup lang="ts">
import Button from 'primevue/button'
import InputText from 'primevue/inputtext'
import { computed, onMounted, ref, watch } from 'vue'

import {
  fieldMessage,
  inspectionState,
  newIdempotencyKey,
  submitAnswer,
  type InspectionState,
} from '@/api/claims'

import Banner from './Banner.vue'
import OptionChips from './OptionChips.vue'

const props = defineProps<{ inspectionId: string }>()
const emit = defineEmits<{ answered: [count: number] }>()

const state = ref<InspectionState>()
const loadError = ref<string>()
const choice = ref<string[]>([])
const text = ref('')
const fieldError = ref<string>()
const failure = ref<string>()
const busy = ref(false)
let key = newIdempotencyKey()

async function load() {
  loadError.value = undefined
  const res = await inspectionState(props.inspectionId)
  if (res.ok) {
    state.value = res.result
    emit('answered', res.result.answered.length)
  } else loadError.value = res.error.message
}
onMounted(load)
watch(() => props.inspectionId, () => { state.value = undefined; reset(); load() })

function reset() {
  choice.value = []
  text.value = ''
  fieldError.value = undefined
  failure.value = undefined
  key = newIdempotencyKey()
}

const current = computed(() => state.value?.current ?? null)
const supported = computed(() => current.value?.type === 'boolean' || current.value?.type === 'number')
const ready = computed(() =>
  current.value?.type === 'boolean' ? choice.value.length === 1 : text.value.trim().length > 0,
)

async function next() {
  const q = current.value
  const s = state.value
  if (!q || !s || busy.value || !ready.value) return
  busy.value = true
  fieldError.value = undefined
  failure.value = undefined
  const value = q.type === 'boolean' ? choice.value[0] === 'Yes' : text.value
  const res = await submitAnswer(props.inspectionId, { question_id: q.id, value, expected_answer_seq: s.answer_seq }, key)
  busy.value = false
  if (res.ok) {
    state.value = res.result
    emit('answered', res.result.answered.length)
    reset()
    return
  }
  const code = res.error.code as string
  if (code === 'StaleClaimState' || code === 'NotAskable') {
    // Someone else moved the inspection on: show the current question instead.
    reset()
    await load()
    failure.value = 'The inspection changed. Check the question and answer again.'
    return
  }
  const inline = res.error.code === 'Validation' ? fieldMessage(res.error, 'value') : undefined
  if (inline) {
    fieldError.value = inline
    key = newIdempotencyKey()
    return
  }
  failure.value = res.error.message
  if (res.error.code !== 'Transient') key = newIdempotencyKey()
}

const display = (value: boolean | string, unit: string | null | undefined) =>
  typeof value === 'boolean' ? (value ? 'Yes' : 'No') : unit ? `${value} ${unit}` : value
</script>

<template>
  <div class="questions">
    <p v-if="!state && !loadError" aria-busy="true">Loading...</p>
    <Banner v-else-if="loadError" variant="danger" :message="loadError" :action="{ label: 'Retry' }" @action="load" />
    <template v-else-if="state">
      <aside class="progress-sidebar" aria-label="Progress">
        <p class="count"><strong>{{ state.answered.length }} answered</strong></p>
        <div
          class="track"
          role="progressbar"
          :aria-valuenow="state.answered.length"
          aria-valuemin="0"
          :aria-label="`${state.answered.length} answered`"
        >
          <div class="fill" :style="{ width: state.done ? '100%' : `${Math.min(100, state.answered.length * 10)}%` }" />
        </div>
        <ul class="topics">
          <li v-for="a in state.answered" :key="a.answer_id" class="topic done-topic"><span aria-hidden="true">✓</span> {{ a.text }}</li>
          <li v-if="current" class="topic current-topic" aria-current="step"><span class="dot" aria-hidden="true" /> {{ current.text }}</li>
        </ul>
      </aside>
      <div class="main">
        <Banner v-if="failure" variant="warning" :message="failure" />
        <div v-for="a in state.answered" :key="a.answer_id" class="question-row">
          <span class="q">{{ a.text }}</span>
          <strong :class="['a', { mono: a.type === 'number' }]">{{ display(a.value, a.unit) }}</strong>
        </div>
        <p v-if="state.done" class="muted done">All questions answered.</p>
        <section v-else-if="current" class="active-question-card" aria-label="Current question">
          <h2 class="question">{{ current.text }}</h2>
          <template v-if="current.type === 'boolean'">
            <OptionChips v-model="choice" :options="['Yes', 'No']" label="Answer" :disabled="busy" />
          </template>
          <template v-else-if="current.type === 'number'">
            <div class="numeric">
              <InputText
                v-model="text"
                class="mono"
                inputmode="decimal"
                autocomplete="off"
                aria-label="Value"
                :invalid="!!fieldError"
                :disabled="busy"
                @keydown.enter.prevent="next"
              />
              <span v-if="current.unit" class="unit">{{ current.unit }}</span>
            </div>
            <p v-if="!fieldError && current.help" class="help">{{ current.help }}</p>
          </template>
          <p v-else class="muted">This kind of question is answered in a later release.</p>
          <p v-if="fieldError" class="error" role="alert">{{ fieldError }}</p>
          <div class="actions">
            <Button
              :label="busy ? 'Saving...' : 'Next question'"
              type="button"
              :disabled="!supported || !ready || busy"
              :loading="busy"
              @click="next"
            />
          </div>
        </section>
      </div>
    </template>
  </div>
</template>

<style scoped>
.questions {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 3fr);
  gap: var(--p-graphite-spacing-5);
}
.track {
  height: var(--p-graphite-spacing-2);
  background: var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-md);
  overflow: hidden;
}
.fill {
  height: 100%;
  background: var(--p-graphite-accent);
}
.topics {
  list-style: none;
  margin: var(--p-graphite-spacing-3) 0 0;
  padding: 0;
}
.topic {
  display: flex;
  align-items: center;
  gap: var(--p-graphite-spacing-2);
  padding: var(--p-graphite-spacing-1) 0;
  color: var(--p-graphite-muted);
}
.current-topic {
  color: inherit;
}
.dot {
  width: var(--p-graphite-spacing-2);
  aspect-ratio: 1;
  border-radius: var(--p-graphite-radii-md);
  background: var(--p-graphite-accent);
}
.question-row {
  display: flex;
  justify-content: space-between;
  gap: var(--p-graphite-spacing-4);
  min-height: var(--p-graphite-spacing-row-height);
  align-items: center;
  border-bottom: 1px solid var(--p-graphite-border);
}
.mono {
  font-family: var(--p-graphite-typography-mono-strong-font-family);
}
.active-question-card {
  margin-top: var(--p-graphite-spacing-4);
  padding: var(--p-graphite-spacing-4);
  border: 1px solid var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-md);
}
.question {
  margin: 0 0 var(--p-graphite-spacing-3);
  font-size: inherit;
  font-weight: 600;
}
.numeric {
  display: flex;
  align-items: center;
  gap: var(--p-graphite-spacing-2);
}
.unit,
.help,
.muted {
  color: var(--p-graphite-muted);
}
.error {
  color: var(--p-graphite-danger);
}
.actions {
  display: flex;
  justify-content: flex-end;
  margin-top: var(--p-graphite-spacing-3);
}
</style>

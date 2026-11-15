<script setup lang="ts">
import Button from 'primevue/button'
import InputText from 'primevue/inputtext'
import { ref } from 'vue'

const name = ref('')
const withError = ref('bad value')
const busy = ref(false)
</script>

<template>
  <main class="sample">
    <h1>Theme sample</h1>
    <section class="row">
      <Button label="Primary" />
      <Button label="Secondary" severity="secondary" />
      <Button label="Delete" severity="danger" />
      <Button label="Disabled" disabled />
      <Button :label="busy ? 'Saving...' : 'Save'" :disabled="busy" @click="busy = true" />
    </section>
    <section class="stack">
      <label class="field-label" for="sample-name">Name</label>
      <InputText id="sample-name" v-model="name" />
      <label class="field-label" for="sample-error">Serial</label>
      <InputText
        id="sample-error"
        v-model="withError"
        class="mono"
        :invalid="true"
        aria-describedby="sample-error-msg"
      />
      <small id="sample-error-msg" class="field-error">Serial is not valid.</small>
    </section>
  </main>
</template>

<style scoped>
.sample {
  padding: var(--p-graphite-spacing-6);
}
.row {
  display: flex;
  gap: var(--p-graphite-spacing-2);
  margin-bottom: var(--p-graphite-spacing-4);
}
.stack {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-2);
  max-width: var(--p-graphite-spacing-dialog-width);
}
</style>

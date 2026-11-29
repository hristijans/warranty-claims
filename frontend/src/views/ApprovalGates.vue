<script setup lang="ts">
import { type ApprovalCheck, type ApprovalGate } from '@/api/policies'
import Banner from '@/components/Banner.vue'

defineProps<{ state: 'loading' | 'ok' | 'failed'; check?: ApprovalCheck }>()
const emit = defineEmits<{ retry: []; goto: [gate: ApprovalGate] }>()
</script>

<template>
  <section class="gates" aria-label="Approval check">
    <Banner v-if="state === 'failed'" variant="warning" message="Approval check failed." :action="{ label: 'Retry' }" @action="emit('retry')" />
    <p v-else-if="state === 'loading' && !check" class="muted" role="status">Checking approval...</p>
    <template v-else-if="check">
      <p v-if="check.ready" class="ready" role="status">Ready to approve.</p>
      <div v-else class="before">
        <p class="title">Before approval</p>
        <ul>
          <li v-for="g in check.gates" :key="g.code">
            <button v-if="g.ids.length" type="button" class="link" @click="emit('goto', g)">{{ g.label }}</button>
            <span v-else>{{ g.label }}</span>
          </li>
        </ul>
      </div>
    </template>
  </section>
</template>

<style scoped>
.gates {
  display: flex;
  flex-direction: column;
}
.muted,
.before {
  color: var(--p-graphite-muted);
}
.title {
  margin: 0 0 var(--p-graphite-spacing-1);
  font-weight: 600;
}
ul {
  margin: 0;
  padding-left: var(--p-graphite-spacing-4);
}
.ready {
  margin: 0;
  color: var(--p-graphite-success);
  font-weight: 600;
}
.link {
  padding: 0;
  border: 0;
  background: none;
  color: inherit;
  text-decoration: underline;
  cursor: pointer;
  font: inherit;
}
</style>

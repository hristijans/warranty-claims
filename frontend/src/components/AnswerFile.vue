<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'

import { photoUrl } from '@/api/claims'

/** An answered file row: a small thumbnail (a short-lived signed URL) and the display name. */
const props = defineProps<{ file: { id: string; name: string } }>()
const src = ref<string>()

async function load() {
  const res = await photoUrl(props.file.id)
  if (res.ok) src.value = res.result.url
}
onMounted(load)
watch(() => props.file.id, load)
</script>

<template>
  <span class="answer-file">
    <img v-if="src" class="thumb" :src="src" :alt="`Thumbnail of ${props.file.name}`" />
    <span class="name">{{ props.file.name }}</span>
  </span>
</template>

<style scoped>
.answer-file {
  display: inline-flex;
  align-items: center;
  gap: var(--p-graphite-spacing-2);
  min-width: 0;
}
.thumb {
  height: var(--p-graphite-spacing-row-height);
  aspect-ratio: 1;
  object-fit: cover;
  border-radius: var(--p-graphite-radii-md);
}
.name {
  font-weight: 600;
  overflow-wrap: anywhere;
}
</style>

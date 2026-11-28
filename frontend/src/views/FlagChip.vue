<script setup lang="ts">
/** The `ambiguity-flag` chip: "Ambiguous" in the warning pair, "Resolved" in the success pair. */
defineProps<{ resolved: boolean; label?: string }>()
</script>

<template>
  <span :class="['flag-chip', resolved ? 'flag-resolved' : 'flag-open']">{{ resolved ? 'Resolved' : (label ?? 'Ambiguous') }}</span>
</template>

<style scoped>
.flag-chip {
  display: inline-block;
  padding: 0 var(--p-graphite-spacing-2);
  border: 1px solid;
  border-radius: var(--p-graphite-radii-sm);
}
.flag-open {
  border-color: var(--p-graphite-warning);
  background: var(--p-graphite-warning-tint);
  color: var(--p-graphite-warning);
}
.flag-resolved {
  border-color: var(--p-graphite-success);
  color: var(--p-graphite-success);
}
</style>

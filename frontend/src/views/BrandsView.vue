<script setup lang="ts">
import { nextTick, ref } from 'vue'

import BatteryTypesPanel from './BatteryTypesPanel.vue'
import BrandsPanel from './BrandsPanel.vue'

const TABS = [
  { id: 'brands', label: 'Brands' },
  { id: 'types', label: 'Battery types' },
] as const
type TabId = (typeof TABS)[number]['id']

const active = ref<TabId>('brands')
const tabEls = ref<HTMLElement[]>([])

function select(id: TabId) {
  active.value = id
}
async function onKey(e: KeyboardEvent, index: number) {
  const step = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0
  if (!step) return
  e.preventDefault()
  const next = (index + step + TABS.length) % TABS.length
  select(TABS[next]!.id)
  await nextTick()
  tabEls.value[next]?.focus()
}
</script>

<template>
  <main class="screen">
    <h1>Brands and types</h1>
    <div class="tabs" role="tablist" aria-label="Brands and types">
      <button
        v-for="(tab, i) in TABS"
        :id="`tab-${tab.id}`"
        :key="tab.id"
        :ref="(el) => (tabEls[i] = el as HTMLElement)"
        type="button"
        role="tab"
        :class="['tab', { 'tab-active': active === tab.id }]"
        :aria-selected="active === tab.id"
        :aria-controls="active === tab.id ? `tabpanel-${tab.id}` : undefined"
        :tabindex="active === tab.id ? 0 : -1"
        @click="select(tab.id)"
        @keydown="onKey($event, i)"
      >
        {{ tab.label }}
      </button>
    </div>
    <div :id="`tabpanel-${active}`" role="tabpanel" :aria-labelledby="`tab-${active}`">
      <BrandsPanel v-if="active === 'brands'" />
      <BatteryTypesPanel v-else />
    </div>
  </main>
</template>

<style scoped>
.screen {
  display: flex;
  flex-direction: column;
  gap: var(--p-graphite-spacing-3);
}
h1 {
  margin: 0;
}
.tabs {
  display: flex;
  gap: var(--p-graphite-spacing-4);
  border-bottom: 1px solid var(--p-graphite-border);
}
.tab {
  padding: var(--p-graphite-spacing-2) 0;
  background: none;
  border: 0;
  border-bottom: 2px solid transparent;
  margin-bottom: -1px;
  color: var(--p-graphite-muted);
  font: inherit;
  cursor: pointer;
}
.tab-active {
  color: var(--p-graphite-text);
  border-bottom-color: var(--p-graphite-accent);
}
</style>

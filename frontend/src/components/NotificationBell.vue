<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import { listNotifications, markRead, newIdempotencyKey, noticePath, relativeTime, unreadCount, type Notice } from '@/api/notifications'

const POLL_MS = 30_000
const router = useRouter()
const unread = ref(0)
const items = ref<Notice[]>([])
const open = ref(false)
const failed = ref(false)
const root = ref<HTMLElement | null>(null)
const bell = ref<HTMLButtonElement | null>(null)
let timer: ReturnType<typeof setInterval> | undefined

async function refreshCount() {
  const res = await unreadCount()
  if (res.ok) unread.value = res.result.unread
}

async function refreshList() {
  const res = await listNotifications()
  failed.value = !res.ok
  if (res.ok) {
    items.value = res.result.items
    unread.value = res.result.unread
  }
}

function visibleRefresh() {
  if (document.visibilityState === 'visible') void refreshCount()
}

function close(returnFocus = true) {
  open.value = false
  if (returnFocus) void nextTick(() => bell.value?.focus())
}

async function toggle() {
  if (open.value) return close()
  open.value = true
  await refreshList()
}

async function choose(n: Notice) {
  close(false)
  if (!n.read) {
    n.read = true
    unread.value = Math.max(0, unread.value - 1)
    void markRead(n.id, newIdempotencyKey()) // a notice that is gone must not stop the navigation
  }
  await router.push(noticePath(n))
}

function onKey(e: KeyboardEvent) {
  if (e.key === 'Escape' && open.value) {
    e.preventDefault()
    close()
  }
}
function onPointer(e: MouseEvent) {
  if (open.value && root.value && !root.value.contains(e.target as Node)) close(false)
}

onMounted(() => {
  void refreshCount()
  timer = setInterval(visibleRefresh, POLL_MS)
  document.addEventListener('visibilitychange', visibleRefresh)
  window.addEventListener('focus', visibleRefresh)
  document.addEventListener('keydown', onKey)
  document.addEventListener('mousedown', onPointer)
})
onBeforeUnmount(() => {
  clearInterval(timer)
  document.removeEventListener('visibilitychange', visibleRefresh)
  window.removeEventListener('focus', visibleRefresh)
  document.removeEventListener('keydown', onKey)
  document.removeEventListener('mousedown', onPointer)
})
</script>

<template>
  <div ref="root" class="bell-wrap">
    <button
      ref="bell"
      type="button"
      class="bell"
      :aria-label="unread ? `Notifications, ${unread} unread` : 'Notifications'"
      aria-haspopup="true"
      :aria-expanded="open"
      @click="toggle"
    >
      <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2">
        <path d="M6 9a6 6 0 1 1 12 0c0 6 2 7 2 7H4s2-1 2-7Z" />
        <path d="M10 20a2 2 0 0 0 4 0" />
      </svg>
      <span v-if="unread > 0" class="pill" data-testid="unread-count">{{ unread }}</span>
    </button>
    <div v-if="open" class="panel" role="region" aria-label="Notifications">
      <p v-if="failed" class="empty" role="alert">Could not load notifications.</p>
      <p v-else-if="!items.length" class="empty">No notifications.</p>
      <ul v-else class="list">
        <li v-for="n in items" :key="n.id">
          <button type="button" class="item" @click="choose(n)">
            <span :class="['dot', { on: !n.read }]" :aria-label="n.read ? undefined : 'Unread'" />
            <span class="text">{{ n.label }}</span>
            <span class="when">{{ relativeTime(n.created_at) }}</span>
          </button>
        </li>
      </ul>
    </div>
  </div>
</template>

<style scoped>
.bell-wrap {
  position: relative;
  padding: 0 var(--p-graphite-spacing-3);
}
.bell {
  position: relative;
  display: inline-flex;
  align-items: center;
  padding: var(--p-graphite-spacing-1);
  border: 0;
  background: none;
  color: var(--p-graphite-muted);
  cursor: pointer;
}
.pill {
  margin-left: var(--p-graphite-spacing-1);
  padding: 0 var(--p-graphite-spacing-2);
  border-radius: var(--p-graphite-radii-full);
  background: var(--p-graphite-accent);
  color: var(--p-graphite-surface);
  font-size: var(--p-graphite-typography-caption-font-size);
  line-height: var(--p-graphite-typography-caption-line-height);
}
.panel {
  position: absolute;
  z-index: 900;
  top: 100%;
  left: var(--p-graphite-spacing-3);
  width: 320px;
  max-height: 60vh;
  overflow-y: auto;
  background: var(--p-graphite-surface);
  border: 1px solid var(--p-graphite-border);
  border-radius: var(--p-graphite-radii-lg);
  box-shadow: var(--p-graphite-shadows-menu);
}
.list {
  list-style: none;
  margin: 0;
  padding: 0;
}
.item {
  display: grid;
  grid-template-columns: auto 1fr auto;
  align-items: center;
  gap: var(--p-graphite-spacing-2);
  width: 100%;
  min-height: var(--p-graphite-spacing-row-height);
  padding: var(--p-graphite-spacing-2) var(--p-graphite-spacing-3);
  border: 0;
  background: none;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
}
.item:hover {
  background: var(--p-graphite-accent-tint);
}
.dot {
  width: var(--p-graphite-spacing-2);
  height: var(--p-graphite-spacing-2);
  border-radius: var(--p-graphite-radii-full);
}
.dot.on {
  background: var(--p-graphite-accent);
}
.when {
  color: var(--p-graphite-muted);
  font-size: var(--p-graphite-typography-caption-font-size);
}
.empty {
  margin: 0;
  padding: var(--p-graphite-spacing-3);
  color: var(--p-graphite-muted);
}
</style>

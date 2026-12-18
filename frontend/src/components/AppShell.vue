<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'

import { useAuthStore } from '@/stores/auth'
import NotificationBell from './NotificationBell.vue'
import { navFor } from './nav'

const auth = useAuthStore()
const router = useRouter()
const busy = ref(false)
const sections = computed(() => navFor(auth.user?.role))

async function signOut() {
  busy.value = true
  try {
    await auth.logout()
    await router.replace({ name: 'login' })
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="shell">
    <nav class="shell-nav" aria-label="Main">
      <div class="shell-brand">Warranty Claims</div>
      <NotificationBell />
      <template v-for="(section, i) in sections" :key="i">
        <div v-if="section.label" class="nav-label">{{ section.label }}</div>
        <ul class="nav-list">
          <li v-for="item in section.items" :key="item.to">
            <RouterLink :to="item.to" class="nav-item" :exact-active-class="'nav-item-active'" :active-class="''">
              {{ item.label }}
            </RouterLink>
          </li>
        </ul>
      </template>
      <button type="button" class="nav-item nav-signout" :disabled="busy" @click="signOut">Sign out</button>
    </nav>
    <div class="shell-main">
      <slot />
    </div>
  </div>
</template>

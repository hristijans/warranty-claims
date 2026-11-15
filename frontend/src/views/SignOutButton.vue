<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'

import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const router = useRouter()
const busy = ref(false)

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
  <button type="button" :disabled="busy" @click="signOut">Sign out</button>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { landingFor } from '@/router'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

const username = ref('')
const password = ref('')
const busy = ref(false)
const error = ref('')

async function submit() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    if (await auth.login(username.value, password.value)) {
      const redirect = route.query.redirect
      const target =
        typeof redirect === 'string' && redirect.startsWith('/') && !redirect.startsWith('//')
          ? redirect
          : landingFor(auth.user?.role)
      await router.replace(target)
    } else {
      error.value = 'Invalid credentials'
      password.value = ''
    }
  } catch {
    error.value = 'Could not sign in. Try again.'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <main>
    <h1>Sign in</h1>
    <form @submit.prevent="submit">
      <div>
        <label for="username">Username</label>
        <input id="username" v-model="username" name="username" autocomplete="username" required />
      </div>
      <div>
        <label for="password">Password</label>
        <input
          id="password"
          v-model="password"
          name="password"
          type="password"
          autocomplete="current-password"
          required
        />
      </div>
      <button type="submit" :disabled="busy">{{ busy ? 'Saving...' : 'Sign in' }}</button>
      <p v-if="error" role="alert" style="color: #d93025">{{ error }}</p>
    </form>
  </main>
</template>

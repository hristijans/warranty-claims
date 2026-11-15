<script setup lang="ts">
import Button from 'primevue/button'
import InputText from 'primevue/inputtext'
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
  <main class="login">
    <h1>Sign in</h1>
    <form @submit.prevent="submit">
      <div class="login-field">
        <label class="field-label" for="username">Username</label>
        <InputText id="username" v-model="username" name="username" autocomplete="username"
          :invalid="!!error"
          :aria-describedby="error ? 'login-error' : undefined"
          required
        />
      </div>
      <div class="login-field">
        <label class="field-label" for="password">Password</label>
        <InputText
          id="password"
          v-model="password"
          name="password"
          type="password"
          autocomplete="current-password"
          :invalid="!!error"
          :aria-describedby="error ? 'login-error' : undefined"
          required
        />
      </div>
      <Button type="submit" :disabled="busy" :label="busy ? 'Saving...' : 'Sign in'" />
      <p v-if="error" id="login-error" role="alert" class="field-error">{{ error }}</p>
    </form>
  </main>
</template>

<style scoped>
.login {
  padding: var(--p-graphite-spacing-6);
}
.login-field {
  margin-bottom: var(--p-graphite-spacing-3);
}
</style>

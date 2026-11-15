import { defineStore } from 'pinia'
import { ref } from 'vue'

import { client } from '@/api/client'

export type Role = 'technician' | 'admin' | 'builder' | 'store_manager'
export interface User {
  username: string
  role: string
}

export const useAuthStore = defineStore('auth', () => {
  const user = ref<User | null>(null)
  const restored = ref(false)

  function clear(): void {
    user.value = null
  }

  async function restore(): Promise<void> {
    try {
      const { data } = await client.GET('/api/auth/me')
      user.value = data ?? null
    } catch {
      user.value = null
    }
    restored.value = true
  }

  /** Returns true on success; false for rejected credentials. */
  async function login(username: string, password: string): Promise<boolean> {
    await client.GET('/api/auth/csrf')
    const { data, response } = await client.POST('/api/auth/login', { body: { username, password } })
    if (response.status === 401) return false
    if (!data) throw new Error(`Login failed with status ${response.status}`)
    user.value = data
    restored.value = true
    return true
  }

  async function logout(): Promise<void> {
    try {
      await client.GET('/api/auth/csrf')
      await client.POST('/api/auth/logout')
    } catch {
      // local state is cleared regardless
    } finally {
      clear()
    }
  }

  return { user, restored, restore, login, logout, clear }
})

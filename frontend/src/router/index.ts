import {
  createRouter,
  createWebHistory,
  type RouteLocationNormalized,
  type RouteLocationRaw,
  type RouterHistory,
} from 'vue-router'

import { setUnauthorizedHandler } from '@/api/client'
import { useAuthStore } from '@/stores/auth'

export function landingFor(role: string | undefined): RouteLocationRaw {
  if (role === 'technician') return '/claims/new'
  if (role === 'admin') return '/customers'
  return '/forbidden'
}

export const routes = [
  { path: '/', name: 'home', component: () => import('@/views/ForbiddenView.vue'), meta: {} },
  { path: '/login', name: 'login', component: () => import('@/views/LoginView.vue'), meta: { public: true } },
  { path: '/forbidden', name: 'forbidden', component: () => import('@/views/ForbiddenView.vue'), meta: {} },
  {
    path: '/claims/new',
    name: 'new-claim',
    component: () => import('@/views/NewClaimView.vue'),
    meta: { roles: ['technician'] },
  },
  {
    path: '/customers',
    name: 'customers',
    component: () => import('@/views/CustomersView.vue'),
    meta: { roles: ['admin'] },
  },
  ...(import.meta.env.DEV
    ? [{ path: '/theme-sample', name: 'theme-sample', component: () => import('@/views/ThemeSampleView.vue'), meta: {} }]
    : []),
  { path: '/:pathMatch(.*)*', redirect: { name: 'home' } },
]

declare module 'vue-router' {
  interface RouteMeta {
    public?: boolean
    roles?: string[]
  }
}

export async function authGuard(to: RouteLocationNormalized): Promise<boolean | RouteLocationRaw> {
  const auth = useAuthStore()
  if (!auth.restored) await auth.restore()
  const role = auth.user?.role

  if (to.name === 'home') return auth.user ? landingFor(role) : { name: 'login' }
  if (to.meta.public) return auth.user ? landingFor(role) : true
  if (!auth.user) {
    return { name: 'login', query: { redirect: to.fullPath } }
  }
  if (to.meta.roles && !to.meta.roles.includes(auth.user.role)) return { name: 'forbidden' }
  return true
}

export function createAppRouter(history: RouterHistory = createWebHistory()) {
  const router = createRouter({ history, routes })
  router.beforeEach(authGuard)
  setUnauthorizedHandler(() => {
    useAuthStore().clear()
    const current = router.currentRoute.value
    if (current.name === 'login') return
    void router.replace({ name: 'login', query: { redirect: current.fullPath } })
  })
  return router
}

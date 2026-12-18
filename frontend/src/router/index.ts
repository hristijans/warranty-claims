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
  ...[
    { path: '/review', name: 'review', title: 'Awaiting review', roles: ['admin'] },
  ].map(({ path, name, title, roles }) => ({
    path,
    name,
    component: () => import('@/views/PlaceholderView.vue'),
    meta: { title, roles },
  })),
  {
    path: '/all-claims',
    name: 'all-claims',
    component: () => import('@/views/AllClaimsView.vue'),
    meta: { title: 'All claims', roles: ['admin'] },
  },
  {
    path: '/claims',
    name: 'my-claims',
    component: () => import('@/views/MyClaimsView.vue'),
    meta: { title: 'My claims', roles: ['technician'] },
  },
  {
    path: '/claims/new',
    name: 'new-claim',
    component: () => import('@/views/NewClaimView.vue'),
    meta: { title: 'New claim', roles: ['technician'] },
  },
  {
    path: '/claims/:id',
    name: 'claim',
    component: () => import('@/views/ClaimView.vue'),
    meta: { title: 'Claim', roles: ['technician', 'admin'] },
  },
  {
    path: '/claims/:id/outcome',
    name: 'claim-outcome',
    component: () => import('@/views/OutcomeView.vue'),
    meta: { title: 'Outcome', roles: ['technician', 'admin'] },
  },
  {
    path: '/claims/:id/policy',
    name: 'claim-policy',
    component: () => import('@/views/ClaimPolicyView.vue'),
    meta: { title: 'Policy', roles: ['technician'] },
  },
  {
    path: '/customers',
    name: 'customers',
    component: () => import('@/views/CustomersView.vue'),
    meta: { title: 'Customers', roles: ['technician', 'admin'] },
  },
  {
    path: '/customers/:id',
    name: 'customer',
    component: () => import('@/views/CustomerDetailView.vue'),
    meta: { title: 'Customer', roles: ['technician', 'admin'] },
  },
  {
    path: '/policies',
    name: 'policies',
    component: () => import('@/views/PoliciesView.vue'),
    meta: { title: 'Policies', roles: ['admin'] },
  },
  {
    path: '/policies/upload',
    name: 'policy-upload',
    component: () => import('@/views/PolicyUploadView.vue'),
    meta: { title: 'Upload policy', roles: ['admin'] },
  },
  {
    path: '/policies/:id/view',
    name: 'policy-version',
    component: () => import('@/views/PolicyVersionView.vue'),
    meta: { title: 'Policy version', roles: ['admin'] },
  },
  {
    path: '/policies/:id',
    name: 'policy-source',
    component: () => import('@/views/PolicySourceView.vue'),
    meta: { title: 'Policy', roles: ['admin'] },
  },
  {
    path: '/brands',
    name: 'brands',
    component: () => import('@/views/BrandsView.vue'),
    meta: { title: 'Brands and types', roles: ['admin'] },
  },
  ...(import.meta.env.DEV
    ? [
        { path: '/theme-sample', name: 'theme-sample', component: () => import('@/views/ThemeSampleView.vue'), meta: {} },
        {
          path: '/dev/components',
          name: 'dev-components',
          component: () => import('@/views/ComponentGalleryView.vue'),
          meta: {},
        },
      ]
    : []),
  { path: '/:pathMatch(.*)*', redirect: { name: 'home' } },
]

declare module 'vue-router' {
  interface RouteMeta {
    public?: boolean
    roles?: string[]
    title?: string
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

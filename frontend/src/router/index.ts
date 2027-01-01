import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import { afterLoginPath, loginPath } from '../services/session'
import ChecklistsPage from '../pages/ChecklistsPage.vue'
import ExecutionPage from '../pages/ExecutionPage.vue'
import ResultPage from '../pages/ResultPage.vue'

const routes: RouteRecordRaw[] = [
  {
    path: '/login',
    name: 'Login',
    component: () => import('../pages/LoginPage.vue'),
    meta: { requiresAuth: false },
  },
  {
    path: '/',
    redirect: '/cases',
  },
  {
    path: '/cases',
    name: 'Cases',
    component: () => import('../pages/CasesPage.vue'),
    meta: { requiresAuth: true },
  },
  {
    path: '/cases/new',
    name: 'CaseCreate',
    component: () => import('../pages/CaseCreatePage.vue'),
    meta: { requiresAuth: true, requiresEditor: true },
  },
  {
    path: '/cases/:id',
    name: 'CaseDetail',
    component: () => import('../pages/CaseDetailPage.vue'),
    meta: { requiresAuth: true },
  },
  {
    path: '/checklists',
    name: 'Checklists',
    component: ChecklistsPage,
    meta: { requiresAuth: true },
  },
  {
    path: '/checklists/:id',
    name: 'ChecklistDetail',
    component: () => import('../pages/ChecklistDetailPage.vue'),
    meta: { requiresAuth: true },
  },
  {
    path: '/checklists/:id/cases',
    name: 'ChecklistCases',
    component: () => import('../pages/ChecklistCasesPage.vue'),
    meta: { requiresAuth: true, requiresEditor: true },
  },
  {
    path: '/schedules',
    name: 'Schedules',
    component: () => import('../pages/SchedulesPage.vue'),
    meta: { requiresAuth: true },
  },
  {
    path: '/executions/:id',
    name: 'Execution',
    component: ExecutionPage,
    meta: { requiresAuth: true },
  },
  {
    path: '/results/:id',
    name: 'Result',
    component: ResultPage,
    meta: { requiresAuth: true },
  },
  {
    path: '/db-connections',
    name: 'DBConnections',
    component: () => import('../pages/DBConnectionPage.vue'),
    meta: { requiresAuth: true },
  },
  {
    path: '/dashboard',
    name: 'Dashboard',
    component: () => import('../pages/DashboardPage.vue'),
    meta: { requiresAuth: true, requiresAdmin: true },
  },
  {
    path: '/runner-environments',
    name: 'RunnerEnvironments',
    component: () => import('../pages/RunnerEnvironmentsPage.vue'),
    meta: { requiresAuth: true, requiresAdmin: true },
  },
  {
    path: '/admin',
    name: 'Admin',
    component: () => import('../pages/AdminPage.vue'),
    meta: { requiresAuth: true, requiresAdmin: true },
  },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

router.beforeEach((to) => {
  const token = localStorage.getItem('access_token')
  const userRole = localStorage.getItem('user_role')

  if (to.meta.requiresAuth !== false && !token) {
    return loginPath(to.path)
  }

  if (to.meta.requiresAdmin && userRole !== 'admin') {
    return '/'
  }

  if (to.meta.requiresEditor && userRole === 'viewer') {
    return '/'
  }

  if (to.path === '/login' && token) {
    return afterLoginPath(to.query.report)
  }
})

export default router

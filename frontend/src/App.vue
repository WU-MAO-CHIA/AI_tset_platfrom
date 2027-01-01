<template>
  <div class="app-layout" :class="{ workspace: !isLoginPage, collapsed: compactNav }">
    <template v-if="!isLoginPage">
      <header v-if="mobile" class="mobile-bar">
        <button class="toggle" aria-label="選單" aria-controls="navigation" :aria-expanded="menuOpen"
          @click="openMenu">
          <AppIcon name="menu" :size="21" />
        </button>
        <RouterLink to="/" class="brand"><img src="/favicon.svg" alt="" />自動化測試平台</RouterLink>
      </header>

      <component :is="mobile ? 'dialog' : 'aside'" id="navigation" ref="navigation"
        class="sidebar" aria-label="主選單" @close="menuOpen = false" @click.self="closeMenu">
        <div class="sidebar-content">
          <div class="brand-row">
            <RouterLink to="/" class="brand" aria-label="自動化測試平台" @click="closeMenu">
              <img src="/favicon.svg" alt="" />
              <span v-if="!compactNav">自動化測試平台</span>
            </RouterLink>
            <button v-if="mobile" class="toggle" aria-label="關閉選單" @click="closeMenu">
              <AppIcon name="close" />
            </button>
            <button v-else class="toggle" :aria-expanded="!collapsed" :title="collapsed ? '展開側欄' : '收合側欄'"
              @click="collapsed = !collapsed">
              <AppIcon name="panel" />
            </button>
          </div>
          <nav aria-label="平台導覽">
            <section v-for="group in groups" :key="group.label" :aria-label="group.label">
              <h2 v-if="!compactNav">{{ group.label }}</h2>
              <RouterLink v-for="item in group.links" :key="item.path" :to="item.path"
                :title="compactNav ? item.name : undefined" :aria-label="item.name"
                :class="{ active: isSection(item.path) }" @click="closeMenu">
                <AppIcon :name="item.icon" />
                <span v-if="!compactNav">{{ item.name }}</span>
              </RouterLink>
            </section>
          </nav>
          <div v-if="authStore.isLoggedIn" class="nav-user">
            <template v-if="!compactNav">
              <AppIcon name="account" />
              <span class="username" :title="authStore.username ?? undefined">{{ authStore.username }}</span>
            </template>
            <button class="toggle" title="登出" aria-label="登出" @click="authStore.logout()">
              <AppIcon name="logout" />
            </button>
          </div>
        </div>
      </component>
    </template>
    <main class="app-main">
      <RouterView v-slot="{ Component }">
        <!-- 往返案例和結果時保留當前編輯器，離開這兩頁即釋放草稿。 -->
        <KeepAlive v-if="route.name === 'CaseDetail' || route.name === 'Result'" include="CaseDetailPage" :max="1">
          <component :is="Component" :key="route.path" />
        </KeepAlive>
        <component v-else :is="Component" />
      </RouterView>
    </main>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { useLocalStorage, useMediaQuery } from '@vueuse/core'
import { RouterView, RouterLink, useRoute } from 'vue-router'
import { useAuthStore } from './stores/authStore'
import AppIcon from './components/AppIcon.vue'
import { useChecklistOverviewStore } from './stores/checklistOverviewStore'

const authStore = useAuthStore()
const overview = useChecklistOverviewStore()
watch(() => authStore.token, token => {
  overview.clear()
  // 不阻塞登入，預載失敗時進入清單頁會再試一次。
  if (token) void overview.refresh().catch(() => {})
}, { immediate: true })
const route = useRoute()
const isLoginPage = computed(() => route.path === '/login')
const collapsed = useLocalStorage('platform.sidebar.collapsed', false)
const mobile = useMediaQuery('(max-width: 1023px)')
const compactNav = computed(() => !mobile.value && collapsed.value)
const navigation = ref<HTMLElement>()
const menuOpen = ref(false)

const groups = computed(() => [
  {
    label: '測試管理',
    links: [
      { path: '/cases', name: '測試案例', icon: 'cases' },
      { path: '/checklists', name: '測試清單', icon: 'checklists' },
      { path: '/schedules', name: '排程', icon: 'schedules' },
    ],
  },
  {
    label: '系統與資源',
    links: [
      { path: '/db-connections', name: '資料庫連線', icon: 'database' },
      ...(authStore.isAdmin ? [
        { path: '/dashboard', name: '監控', icon: 'dashboard' },
        { path: '/runner-environments', name: '執行環境', icon: 'runner' },
        { path: '/admin', name: '管理後台', icon: 'admin' },
      ] as const : []),
    ],
  },
] as const)

function openMenu() {
  if (navigation.value instanceof HTMLDialogElement) {
    navigation.value.showModal()
    menuOpen.value = true
  }
}
function closeMenu() {
  if (navigation.value instanceof HTMLDialogElement) navigation.value.close()
  menuOpen.value = false
}
watch([mobile, () => route.path], closeMenu)

function isSection(prefix: string) {
  return route.path === prefix || route.path.startsWith(`${prefix}/`)
}
</script>

<style scoped>
.workspace {
  display: grid;
  grid-template-columns: 224px minmax(0, 1fr);
  align-items: start;
  min-height: 100vh;
}
.workspace.collapsed { grid-template-columns: 64px minmax(0, 1fr); }
.sidebar {
  position: sticky;
  top: 0;
  height: 100dvh;
  color: var(--ink);
  background: var(--surface);
  border: 0;
  border-right: 1px solid var(--line);
  overflow: auto;
}
.sidebar-content { min-height: 100%; display: flex; flex-direction: column; }
.brand-row, .brand, .nav-user, .toggle, .mobile-bar, nav a { display: flex; align-items: center; }
.brand-row { justify-content: space-between; padding: 20px 12px 22px 20px; }
.brand { gap: 10px; font-weight: 600; font-size: 1rem; color: var(--ink); text-decoration: none; }
.brand img { width: 23px; height: 23px; }
.toggle {
  justify-content: center;
  width: 32px;
  height: 32px;
  padding: 0;
  background: transparent;
  border: 0;
  color: var(--ink-muted);
}
.toggle:hover, nav a:hover { background: #eaeef4; color: var(--ink); }
nav { padding: 0 12px 20px; }
section + section { margin-top: 28px; }
h2 { font-size: var(--fs-12); font-weight: 500; color: var(--ink-faint); margin: 0 10px 8px; }
nav a {
  min-height: 38px;
  margin-top: 3px;
  padding-inline: 10px;
  gap: 11px;
  border-radius: var(--radius);
  color: #404b5d;
  text-decoration: none;
}
nav a.active { background: #e4eaf8; color: var(--brand-strong); font-weight: 600; }
.nav-user { margin-top: auto; gap: 10px; border-top: 1px solid var(--line); padding: 14px 12px 14px 22px; }
.username { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.collapsed .brand-row { flex-direction: column; padding: 24px 0 12px; gap: 12px; }
.collapsed .nav-user, .collapsed nav a { padding-inline: 0; justify-content: center; }
.collapsed section + section { margin-top: 14px; padding-top: 12px; border-top: 1px solid var(--line); }

@media (max-width: 1023px) {
  .workspace { display: block; }
  .mobile-bar {
    gap: 10px;
    padding-inline: 8px;
    height: var(--nav-h);
    background: var(--paper);
    border-bottom: 1px solid var(--line);
    position: sticky;
    top: 0;
    z-index: 100;
  }
  .sidebar {
    position: fixed;
    margin: 0;
    width: min(294px, 90vw);
    max-height: none;
    background: var(--paper);
  }
  .sidebar::backdrop { background: rgb(23 32 51 / 35%); }
  .toggle, nav a { min-height: 44px; }
  .toggle { width: 44px; }
  .brand-row { padding-block: 10px 20px; }
}
</style>

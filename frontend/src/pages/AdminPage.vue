<template>
  <div class="page admin-page">
    <div class="page-heading section-toolbar">
      <h1>管理後台</h1>
      <button v-if="activeTab === 'users'" class="btn-primary" @click="openCreateUser"><AppIcon name="plus" />新增帳號</button>
      <button v-if="activeTab === 'categories'" class="btn-primary" @click="openCreateCat"><AppIcon name="plus" />新增系統別</button>
    </div>

    <div class="tabs case-tabs" role="group" aria-label="管理項目">
      <button
        v-for="tab in tabs"
        :key="tab.key"
        :class="['tab-btn', { active: activeTab === tab.key }]"
        :aria-pressed="activeTab === tab.key"
        @click="activeTab = tab.key"
      >{{ tab.label }}</button>
    </div>

    <p v-if="errors[activeTab]" class="error-text inline-actions" role="alert">
      {{ errors[activeTab] }}<button class="btn-secondary btn-sm" @click="reload(activeTab)">重新整理</button>
    </p>
    <p v-if="busy[activeTab]" role="status" class="muted">載入中…</p>

    <!-- 帳號管理 -->
    <section v-if="activeTab === 'users'" class="tab-content">
      <ListToolbar v-model="searchUser" label="搜尋帳號" :total="filteredUsers.length" />
      <p v-if="!busy.users && !errors.users && !filteredUsers.length" class="empty-state">
        {{ searchUser ? '沒有符合的帳號' : '尚無帳號' }}
      </p>
      <table v-if="filteredUsers.length" class="data-table responsive-table">
        <thead>
          <tr>
            <th>帳號</th><th>角色</th><th>狀態</th><th>建立時間</th><th class="align-end">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="u in filteredUsers" :key="u.id">
            <td class="cell-title">{{ u.username }}</td>
            <td data-label="角色">
              <select :value="u.role" :aria-label="u.username + ' 的角色'" @change="onRoleChange(u, $event)">
                <option v-for="(label, role) in roles" :key="role" :value="role">{{ label }}</option>
              </select>
            </td>
            <td data-label="狀態">
              <span class="badge" :class="{ 'badge-pass': u.is_active }">{{ u.is_active ? '已啟用' : '已停用' }}</span>
            </td>
            <td data-label="建立時間" class="mono muted">{{ formatDate(u.created_at) }}</td>
            <td class="actions cell-actions text-actions">
              <button class="btn-secondary btn-sm" @click="openResetPw(u)">重設密碼</button>
              <button class="btn-secondary btn-sm" @click="toggleActive(u)">{{ u.is_active ? '停用' : '啟用' }}</button>
              <button class="btn-danger btn-sm" @click="onDeleteUser(u)">刪除</button>
            </td>
          </tr>
        </tbody>
      </table>

      <!-- 新增帳號 modal -->
      <dialog v-if="showCreateUser" v-dialog aria-labelledby="showCreateUser-title" @cancel="showCreateUser = false" @click.self="showCreateUser = false">
        <form class="modal" @submit.prevent="submitCreateUser">
          <h2 id="showCreateUser-title">新增帳號</h2>
          <div class="field"><label for="create-username">帳號</label><input id="create-username" v-model="newUser.username" autocomplete="off" /></div>
          <div class="field">
            <label for="create-password">密碼</label>
            <input id="create-password" v-model="newUser.password" type="password" autocomplete="new-password" aria-describedby="create-password-hint" />
            <small id="create-password-hint" class="hint">至少 8 個字元</small>
          </div>
          <div class="field">
            <label for="create-role">角色</label>
            <select id="create-role" v-model="newUser.role">
              <option v-for="(label, role) in roles" :key="role" :value="role">{{ label }}</option>
            </select>
          </div>
          <p v-if="userError" class="error-text" role="alert">{{ userError }}</p>
          <div class="modal-actions">
            <button class="btn-secondary" type="button" @click="showCreateUser = false">取消</button>
            <button type="submit" class="btn-primary">建立</button>
          </div>
        </form>
      </dialog>

      <!-- 重設密碼 modal -->
      <dialog v-if="resetPwTarget" v-dialog aria-labelledby="resetPwTarget-title" @cancel="resetPwTarget = null" @click.self="resetPwTarget = null">
        <form class="modal" @submit.prevent="submitResetPw">
          <h2 id="resetPwTarget-title">重設密碼 — {{ resetPwTarget.username }}</h2>
          <div class="field">
            <label for="reset-password">新密碼</label>
            <input id="reset-password" v-model="newPassword" type="password" autocomplete="new-password" aria-describedby="reset-password-hint" />
            <small id="reset-password-hint" class="hint">至少 8 個字元</small>
          </div>
          <p v-if="userError" class="error-text" role="alert">{{ userError }}</p>
          <div class="modal-actions">
            <button class="btn-secondary" type="button" @click="resetPwTarget = null">取消</button>
            <button type="submit" class="btn-primary">確認</button>
          </div>
        </form>
      </dialog>
    </section>

    <!-- 系統別管理 -->
    <section v-if="activeTab === 'categories'" class="tab-content">
      <ListToolbar v-model="searchCat" label="搜尋系統別" :total="filteredCats.length" />
      <p v-if="!busy.categories && !errors.categories && !filteredCats.length" class="empty-state">
        {{ searchCat ? '沒有符合的系統別' : '尚無系統別' }}
      </p>
      <table v-if="filteredCats.length" class="data-table responsive-table">
        <thead><tr><th>名稱</th><th>建立時間</th><th class="align-end">操作</th></tr></thead>
        <tbody>
          <tr v-for="c in filteredCats" :key="c.id">
            <td class="cell-title">
              <span v-if="editingCatId !== c.id">{{ c.name }}</span>
              <input v-else v-focus v-model.trim="editingCatName" aria-label="系統別名稱" @keyup.esc="editingCatId = null" @keyup.enter="submitRename(c)" />
            </td>
            <td data-label="建立時間" class="mono muted">{{ formatDate(c.created_at) }}</td>
            <td class="actions cell-actions text-actions">
              <template v-if="editingCatId === c.id">
                <button class="btn-secondary btn-sm" @click="editingCatId = null">取消</button>
                <button class="btn-primary btn-sm" :disabled="!editingCatName" @click="submitRename(c)">儲存</button>
              </template>
              <template v-else>
                <button class="btn-secondary btn-sm" @click="startRename(c)">重新命名</button>
                <button class="btn-danger btn-sm" @click="onDeleteCat(c)">刪除</button>
              </template>
            </td>
          </tr>
        </tbody>
      </table>

      <dialog v-if="showCreateCat" v-dialog aria-labelledby="showCreateCat-title" @cancel="showCreateCat = false" @click.self="showCreateCat = false">
        <form class="modal" @submit.prevent="submitCreateCat">
          <h2 id="showCreateCat-title">新增系統別</h2>
          <div class="field"><label for="new-cat">名稱</label><input id="new-cat" v-model.trim="newCatName" /></div>
          <p v-if="catError" class="error-text" role="alert">{{ catError }}</p>
          <div class="modal-actions">
            <button class="btn-secondary" type="button" @click="showCreateCat = false">取消</button>
            <button class="btn-primary" type="submit" :disabled="!newCatName">建立</button>
          </div>
        </form>
      </dialog>
    </section>

    <section v-if="activeTab === 'llm'">
      <div class="section-heading model">
        <div>
          <h2><label for="active-model">目前使用模型</label></h2>
          <p class="muted">切換後立即套用到所有 AI 補齊、預覽與對話。</p>
        </div>
        <select
          id="active-model"
          data-testid="active-model-select"
          :disabled="savingModel || busy.llm || !groupedModels.length"
          :value="activeModel"
          @change="onActiveModelChange($event)"
        >
          <option v-if="!groupedModels.length" value="">{{ busy.llm ? '載入中…' : '沒有可用的模型' }}</option>
          <option v-else-if="!availableModels.some(m => m.id === activeModel)" disabled :value="activeModel">請選擇允許的模型</option>
          <optgroup v-for="group in groupedModels" :key="group.provider" :label="group.label">
            <option v-for="m in group.models" :key="m.id" :value="m.id">{{ m.name }}</option>
          </optgroup>
        </select>
      </div>
      <p v-if="activeModelSaved" role="status" class="success-msg">已切換為 {{ activeModel }}</p>
      <h2>服務連線</h2>
      <p class="muted">金鑰和連線網址由伺服器的 <code>.env</code> 設定，這裡僅供查閱。</p>
      <table v-if="llmStatus" class="data-table responsive-table">
        <thead><tr><th>服務供應商</th><th>狀態</th><th>金鑰或連線網址</th></tr></thead>
        <tbody>
          <tr v-for="provider in providers" :key="provider.name">
            <td class="cell-title">{{ provider.name }}</td>
            <td data-label="狀態"><span class="badge" :class="{ 'badge-pass': provider.ready }">{{ provider.ready ? '已設定' : '未設定' }}</span></td>
            <td data-label="金鑰或連線網址"><code>{{ provider.ready ? provider.value : '—' }}</code></td>
          </tr>
        </tbody>
      </table>
    </section>
    <NotificationHistory v-if="activeTab === 'notifications'" />
    <AIPolicyForm v-if="activeTab === 'policy'" :active-model="activeModel" @saved="reload('llm')" />
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import * as adminApi from '../services/adminApi'
import type { UserRecord, SystemCategory, LlmModel } from '../services/adminApi'
import { confirmAction } from '../composables/useConfirm'
import { formatDate } from '../utils/format'
import NotificationHistory from '../components/NotificationHistory.vue'
import AIPolicyForm from '../components/AIPolicyForm.vue'
import ListToolbar from '../components/ListToolbar.vue'
import AppIcon from '../components/AppIcon.vue'

const vDialog = { mounted: (el: HTMLDialogElement) => el.showModal?.() }
const vFocus = { mounted: (el: HTMLInputElement) => el.focus() }
const roles = { admin: '管理員', editor: '編輯者', viewer: '檢視者' }
const tabs = [
  { key: 'users', label: '帳號管理' },
  { key: 'categories', label: '系統別管理' },
  { key: 'llm', label: 'LLM 設定' },
  { key: 'policy', label: 'AI 資料政策' },
  { key: 'notifications', label: '執行通知' },
]
const activeTab = ref('users')

// ─── 帳號管理 ───
const users = ref<UserRecord[]>([])
const searchUser = ref('')
const filteredUsers = computed(() => users.value.filter(u => u.username.toLowerCase().includes(searchUser.value.trim().toLowerCase())))
const showCreateUser = ref(false)
const newUser = ref({ username: '', password: '', role: 'viewer' })
const userError = ref('')
const resetPwTarget = ref<UserRecord | null>(null)
const newPassword = ref('')

async function loadUsers() {
  users.value = await adminApi.listUsers()
}

function openCreateUser() {
  userError.value = ''
  newUser.value = { username: '', password: '', role: 'viewer' }
  showCreateUser.value = true
}

function passwordError(password: string): string {
  if ([...password].length < 8) return '密碼至少需要 8 個字元'
  if (new TextEncoder().encode(password).length > 72) return '密碼最多可使用 72 個 UTF-8 位元組'
  return ''
}

async function submitCreateUser() {
  const username = newUser.value.username.trim()
  if (!username || [...username].length > 64) {
    userError.value = '帳號需為 1–64 個字元'
    return
  }
  userError.value = passwordError(newUser.value.password)
  if (userError.value) return
  try {
    await adminApi.createUser({ ...newUser.value, username })
    showCreateUser.value = false
    newUser.value = { username: '', password: '', role: 'viewer' }
    searchUser.value = ''
    await reload('users')
  } catch (e: any) {
    userError.value = e.message || '建立失敗'
  }
}

async function onRoleChange(u: UserRecord, event: Event) {
  const select = event.target as HTMLSelectElement
  const role = select.value
  select.value = u.role
  await change('users', () => adminApi.updateUser(u.id, { role }))
}

async function toggleActive(u: UserRecord) {
  await change('users', () => adminApi.updateUser(u.id, { is_active: !u.is_active }))
}

function openResetPw(u: UserRecord) {
  resetPwTarget.value = u
  newPassword.value = ''
  userError.value = ''
}

async function submitResetPw() {
  userError.value = passwordError(newPassword.value)
  if (userError.value) return
  try {
    await adminApi.updateUser(resetPwTarget.value!.id, { new_password: newPassword.value })
    resetPwTarget.value = null
  } catch (e: any) {
    userError.value = e.message || '更新失敗'
  }
}

async function onDeleteUser(u: UserRecord) {
  const ok = await confirmAction({
    title: `刪除帳號「${u.username}」？`,
    message: '刪除後這個帳號將無法登入，且無法復原。',
    confirmLabel: '刪除',
    danger: true,
  })
  if (!ok) return
  await change('users', () => adminApi.deleteUser(u.id))
}

// ─── 系統別管理 ───
const categories = ref<SystemCategory[]>([])
const searchCat = ref('')
const filteredCats = computed(() => categories.value.filter(c => c.name.toLowerCase().includes(searchCat.value.trim().toLowerCase())))
const showCreateCat = ref(false)
const newCatName = ref('')
const catError = ref('')
const editingCatId = ref<string | null>(null)
const editingCatName = ref('')

async function loadCategories() {
  categories.value = await adminApi.listSystemCategories()
}

function openCreateCat() {
  catError.value = ''
  newCatName.value = ''
  showCreateCat.value = true
}

async function submitCreateCat() {
  if (!newCatName.value.trim()) return
  catError.value = ''
  try {
    await adminApi.createSystemCategory(newCatName.value)
    showCreateCat.value = false
    newCatName.value = ''
    searchCat.value = ''
    await reload('categories')
  } catch (e: any) {
    catError.value = e.message || '建立失敗'
  }
}

function startRename(c: SystemCategory) {
  editingCatId.value = c.id
  editingCatName.value = c.name
}

async function submitRename(c: SystemCategory) {
  const name = editingCatName.value.trim()
  if (!name) return
  await change('categories', async () => {
    await adminApi.renameSystemCategory(c.id, name)
    editingCatId.value = null
  })
}

async function onDeleteCat(c: SystemCategory) {
  const ok = await confirmAction({
    title: `刪除系統別「${c.name}」？`,
    message: '刪除後將無法再選用這個系統別。請先確認是否仍有案例使用它。',
    confirmLabel: '刪除',
    danger: true,
  })
  if (ok) await change('categories', () => adminApi.deleteSystemCategory(c.id))
}

// ─── LLM 設定（金鑰唯讀 + 啟用模型可切換）───
const llmStatus = ref<adminApi.LlmKeyStatus | null>(null)
const availableModels = ref<LlmModel[]>([])
const activeModel = ref('')
const activeModelSaved = ref(false)

const PROVIDER_LABELS: Record<string, string> = {
  anthropic: 'Anthropic (Claude)',
  openai: 'OpenAI (GPT)',
  ollama: '本地 Ollama',
}

// 僅列可用模型（requires_setup=false），依 provider 分組
const groupedModels = computed(() => {
  const groups: { provider: string; label: string; models: LlmModel[] }[] = []
  for (const m of availableModels.value) {
    if (m.requires_setup) continue
    let g = groups.find((x) => x.provider === m.provider)
    if (!g) {
      g = { provider: m.provider, label: PROVIDER_LABELS[m.provider] || m.provider, models: [] }
      groups.push(g)
    }
    g.models.push(m)
  }
  return groups
})

async function loadLlmStatus() {
  llmStatus.value = await adminApi.getLlmKeyStatus()
}

async function loadLlmModels() {
  const res = await adminApi.getLlmModels()
  availableModels.value = res.models
}

async function loadActiveModel() {
  const res = await adminApi.getActiveModel()
  activeModel.value = res.model
}

const providers = computed(() => {
  const status = llmStatus.value
  if (!status) return []
  return [
    { name: PROVIDER_LABELS.anthropic, ready: status.anthropic_key_set, value: status.anthropic_key_masked },
    { name: PROVIDER_LABELS.openai, ready: status.openai_key_set, value: status.openai_key_masked },
    { name: PROVIDER_LABELS.ollama, ready: status.ollama_configured, value: status.ollama_base_url },
  ]
})

const savingModel = ref(false)
async function onActiveModelChange(event: Event) {
  const select = event.target as HTMLSelectElement
  const model = select.value
  select.value = activeModel.value
  savingModel.value = true
  activeModelSaved.value = false
  errors.value.llm = ''
  try {
    await adminApi.setActiveModel(model)
    activeModel.value = model
    activeModelSaved.value = true
  } catch {
    select.value = activeModel.value
    errors.value.llm = '無法切換模型，請稍後再試。'
  } finally {
    savingModel.value = false
  }
}

const errors = ref<Record<string, string>>({})
const busy = ref<Record<string, boolean>>({})
const loaders: Record<string, () => Promise<unknown>> = {
  users: loadUsers,
  categories: loadCategories,
  llm: () => Promise.all([loadLlmStatus(), loadLlmModels(), loadActiveModel()]),
}

async function reload(tab: string) {
  errors.value[tab] = ''
  busy.value[tab] = true
  try {
    await loaders[tab]()
  } catch {
    errors.value[tab] = '無法載入資料，請重新整理。'
  } finally {
    busy.value[tab] = false
  }
}

async function change(tab: string, action: () => Promise<unknown>) {
  try {
    await action()
    await reload(tab)
  } catch {
    errors.value[tab] = '無法儲存變更，請重新整理後再試。'
  }
}

onMounted(() => Object.keys(loaders).forEach(reload))
</script>

<style scoped>
.tabs { overflow-x: auto; white-space: nowrap; }
.tabs .tab-btn:focus-visible { outline-offset: -2px; }
.cell-title { font-weight: 500; }
.cell-title input { max-width: 100%; min-width: 0; }
.data-table select { font-size: 13px; padding: 5px 24px 5px 10px; }
dialog { margin: auto; width: min(420px, 100% - 32px); border: 0; border-radius: var(--radius-lg); }
dialog::backdrop { background: rgb(24 33 43 / 40%); }
.field { display: grid; gap: 6px; min-width: 0; }
.field input { min-width: 0; }
.hint, p.muted { font-size: 13px; color: var(--ink-muted); }
p.muted { margin-top: 4px; margin-bottom: 16px; }
p.error-text, .success-msg { margin-bottom: 12px; }
.success-msg { color: var(--pass); }
.model { padding-bottom: 20px; border-bottom: 1px solid var(--line); margin-bottom: 24px; }
.model p { margin-bottom: 0; }
.model select { width: min(320px, 100%); }
code { font: 13px var(--font-mono); overflow-wrap: anywhere; }
@media (max-width: 767px) {
  .tabs { gap: 16px; }
  .tabs .tab-btn { font-size: 13px; }
}
</style>

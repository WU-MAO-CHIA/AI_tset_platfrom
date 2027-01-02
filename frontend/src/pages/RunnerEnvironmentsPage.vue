<template>
  <ElConfigProvider :locale="zhTw">
    <div class="page runner-envs">
      <header class="page-heading">
        <h1>執行環境</h1>
        <div class="inline-actions">
          <button class="btn-secondary" :disabled="loading" data-testid="btn-refresh" @click="load">
            <AppIcon name="refresh" :size="16" />重新整理
          </button>
          <button class="btn-primary" data-testid="btn-add" @click="openCreate"><AppIcon name="plus" />新增環境</button>
        </div>
      </header>
      <p class="muted">網頁測試使用 Linux 容器，桌面應用程式測試使用 Windows 環境。</p>
      <p v-if="errorMsg" class="error-text" role="alert" data-testid="env-error">{{ errorMsg }}</p>
      <p v-if="!environments.length && !errorMsg" class="empty-state" role="status">{{ loading ? '載入中…' : '尚未登記執行環境' }}</p>

      <table v-if="environments.length" class="data-table responsive-table" data-testid="env-table">
        <thead><tr><th>名稱</th><th>類型</th><th>位址</th><th>狀態</th><th class="align-end">操作</th></tr></thead>
        <tbody>
          <tr v-for="row in environments" :key="row.id">
            <td class="cell-title">{{ row.name }}</td>
            <td data-label="類型">{{ KIND_LABEL[row.kind] }}</td>
            <td data-label="位址">
              <span v-if="row.is_builtin" class="muted">Docker Compose 內建</span>
              <code v-else class="mono">{{ row.url }}</code>
            </td>
            <td data-label="狀態">
              <span v-if="!row.enabled" class="badge">已停用</span>
              <span v-else class="badge" :class="statusTone[row.status]" :data-testid="`status-${row.id}`">
                {{ STATUS_LABEL[row.status] }}
              </span>
            </td>
            <td class="cell-actions text-actions">
              <button class="btn-secondary btn-sm" :data-testid="`btn-check-${row.id}`" @click="onCheck(row)">重新檢查</button>
              <button v-if="row.enabled" class="btn-secondary btn-sm" @click="openReadiness(row)">部署健檢</button>
              <button class="btn-secondary btn-sm" @click="variableTarget = row">RF 變數</button>
              <template v-if="!row.is_builtin">
                <button class="btn-secondary btn-sm" :data-testid="`btn-edit-${row.id}`" @click="openEdit(row)">編輯</button>
                <button class="btn-danger btn-sm" :data-testid="`btn-delete-${row.id}`" @click="onDelete(row)">刪除</button>
              </template>
            </td>
          </tr>
        </tbody>
      </table>

      <ElDialog :model-value="!!variableTarget" :title="'RF 變數 · ' + variableTarget?.name"
        width="min(640px, 100% - 32px)" @update:model-value="variableTarget = null">
        <RunnerVariables v-if="variableTarget" :key="variableTarget.id" :environment-id="variableTarget.id" />
      </ElDialog>

      <ElDialog v-model="readinessOpen" :title="`部署健檢 · ${readinessTarget?.name || ''}`" width="min(480px, 100% - 32px)">
        <p v-if="readinessLoading" role="status">正在檢查執行環境…</p>
        <p v-if="readinessError" role="alert" class="error-text">{{ readinessError }}</p>
        <dl v-if="readiness">
          <dt>Runner 狀態</dt><dd>{{ STATUS_LABEL[readiness.runner_status] }}</dd>
          <dt>Runner 相容性</dt><dd>{{ readiness.runner_compatible ? '相容' : '無法確認，請核對平台及 Runner 版本' }}</dd>
          <dt>報告目錄</dt><dd>{{ readiness.reports_writable ? '可寫入' : '無法寫入' }}</dd>
          <dt>受測端點</dt><dd>{{ readiness.target_configured ? '首跑時檢查 TCP 連線' : '未設定，首跑僅確認 Robot Framework' }}</dd>
          <dt v-if="readiness.smoke_status">首跑結果</dt>
          <dd v-if="readiness.smoke_status">{{ smokeLabels[readiness.smoke_status] || readiness.smoke_status }}</dd>
        </dl>
        <template #footer>
          <ElButton :loading="readinessLoading" :disabled="!readiness?.ready" type="primary" @click="loadReadiness(true)">執行首跑驗收</ElButton>
        </template>
      </ElDialog>

      <ElDialog v-model="dialogOpen" :title="editingId ? '編輯執行環境' : '新增執行環境'" width="min(480px, 100% - 32px)">
        <ElForm label-position="top" @submit.prevent>
          <ElFormItem label="名稱" required>
            <ElInput v-model="form.name" maxlength="100" placeholder="例如：Windows 測試機 A" data-testid="input-name" />
          </ElFormItem>
          <ElFormItem label="類型" required>
            <ElRadioGroup v-model="form.kind" :disabled="!!editingId" data-testid="input-kind">
              <ElRadio value="linux">{{ KIND_LABEL.linux }}</ElRadio>
              <ElRadio value="windows">{{ KIND_LABEL.windows }}</ElRadio>
            </ElRadioGroup>
            <div v-if="editingId" class="hint">類型建立後不能修改。</div>
          </ElFormItem>
          <ElFormItem label="位址" required>
            <ElInput v-model="form.url" placeholder="http://10.0.0.5:9000" data-testid="input-url" />
          </ElFormItem>
          <ElFormItem label="Token" :required="!editingId">
            <ElInput
              v-model="form.token"
              type="password"
              show-password
              autocomplete="new-password"
              :placeholder="editingId ? '留空表示不變' : 'runner 的 RUNNER_TOKEN'"
              data-testid="input-token"
            />
          </ElFormItem>
          <ElFormItem label="啟用">
            <ElSwitch v-model="form.enabled" data-testid="input-enabled" />
          </ElFormItem>
        </ElForm>
        <div v-if="formError" class="error-text" data-testid="form-error">{{ formError }}</div>
        <template #footer>
          <ElButton @click="dialogOpen = false">取消</ElButton>
          <ElButton type="primary" :loading="saving" data-testid="btn-save" @click="onSave">儲存</ElButton>
        </template>
      </ElDialog>
    </div>
  </ElConfigProvider>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import RunnerVariables from '../components/RunnerVariables.vue'
import {
  ElButton, ElConfigProvider, ElDialog, ElForm, ElFormItem, ElInput, ElRadio, ElRadioGroup, ElSwitch,
} from 'element-plus'
import 'element-plus/es/components/button/style/css'
import 'element-plus/es/components/dialog/style/css'
import 'element-plus/es/components/form/style/css'
import 'element-plus/es/components/form-item/style/css'
import 'element-plus/es/components/input/style/css'
import 'element-plus/es/components/radio/style/css'
import 'element-plus/es/components/radio-group/style/css'
import 'element-plus/es/components/switch/style/css'
import zhTw from 'element-plus/es/locale/lang/zh-tw'
import AppIcon from '../components/AppIcon.vue'
import { confirmAction } from '../composables/useConfirm'
import {
  KIND_LABEL, STATUS_LABEL, checkDeploymentReadiness, checkEnvironment, createEnvironment, deleteEnvironment, listEnvironments,
  updateEnvironment, type DeploymentReadiness, type EnvironmentKind, type EnvironmentStatus, type RunnerEnvironment,
} from '../services/runnerEnvironmentApi'

const environments = ref<RunnerEnvironment[]>([])
const variableTarget = ref<RunnerEnvironment | null>(null)
const loading = ref(false)
const errorMsg = ref('')
const readinessOpen = ref(false)
const readinessLoading = ref(false)
const readinessTarget = ref<RunnerEnvironment | null>(null)
const readiness = ref<DeploymentReadiness | null>(null)
const readinessError = ref('')
const smokeLabels: Record<string, string> = { passed: '通過', failed: '未通過', error: '執行錯誤', timeout: '逾時', blocked: '環境尚未就緒' }

async function openReadiness(row: unknown) {
  if (readinessLoading.value) return
  readinessTarget.value = row as RunnerEnvironment
  readiness.value = null
  readinessOpen.value = true
  await loadReadiness()
}

async function loadReadiness(smoke = false) {
  if (!readinessTarget.value || readinessLoading.value) return
  readinessLoading.value = true
  readinessError.value = ''
  try {
    readiness.value = await checkDeploymentReadiness(readinessTarget.value.id, smoke)
  } catch {
    readinessError.value = '無法取得部署健檢結果'
  } finally {
    readinessLoading.value = false
  }
}

const statusTone: Record<EnvironmentStatus, string> = {
  online: 'badge-pass', local: 'badge-pass', busy: 'badge-running', offline: 'badge-fail',
  unauthorized: 'badge-fail', desktop_locked: 'badge-queued', unknown: '',
}
const dialogOpen = ref(false)
const editingId = ref<string | null>(null)
const saving = ref(false)
const formError = ref('')
const form = reactive({ name: '', kind: 'linux' as EnvironmentKind, url: '', token: '', enabled: true })

async function load() {
  loading.value = true
  try {
    environments.value = await listEnvironments()
    errorMsg.value = ''
  } catch (e: any) {
    errorMsg.value = `無法載入執行環境：${e.message}`
  } finally {
    loading.value = false
  }
}

onMounted(load)

function openCreate() {
  editingId.value = null
  Object.assign(form, { name: '', kind: 'linux', url: '', token: '', enabled: true })
  formError.value = ''
  dialogOpen.value = true
}

function openEdit(r: unknown) {
  const row = r as RunnerEnvironment
  editingId.value = row.id
  Object.assign(form, { name: row.name, kind: row.kind, url: row.url ?? '', token: '', enabled: row.enabled })
  formError.value = ''
  dialogOpen.value = true
}

function replace(updated: RunnerEnvironment) {
  const idx = environments.value.findIndex((e) => e.id === updated.id)
  if (idx >= 0) environments.value[idx] = updated
  else environments.value.push(updated)
}

async function onSave() {
  if (!form.name.trim() || !form.url.trim() || (!editingId.value && !form.token)) {
    formError.value = '請填寫名稱、位址與 token'
    return
  }
  saving.value = true
  formError.value = ''
  try {
    if (editingId.value) {
      const { name, url, token, enabled } = form
      replace(await updateEnvironment(editingId.value, { name, url, token, enabled }))
    } else {
      replace(await createEnvironment({ ...form }))
    }
    dialogOpen.value = false
  } catch (e: any) {
    formError.value = e.message
  } finally {
    saving.value = false
  }
}

async function onCheck(r: unknown) {
  const row = r as RunnerEnvironment
  try {
    replace(await checkEnvironment(row.id))
  } catch (e: any) {
    errorMsg.value = e.message
  }
}

async function onDelete(r: unknown) {
  const row = r as RunnerEnvironment
  const fallback = row.kind === 'linux'
    ? '使用這個環境的案例會改回「預設容器」。'
    : '使用這個環境的案例需要重新選擇執行環境。'
  const ok = await confirmAction({ title: `刪除「${row.name}」？`, message: fallback, confirmLabel: '刪除', danger: true })
  if (!ok) return
  try {
    await deleteEnvironment(row.id)
    environments.value = environments.value.filter((e) => e.id !== row.id)
  } catch (e: any) {
    errorMsg.value = e.message
  }
}
</script>

<style scoped>
.runner-envs {
  --el-color-primary: var(--brand);
  --el-color-primary-light-3: var(--brand-hover);
  --el-color-primary-light-9: var(--brand-soft);
  --el-text-color-primary: var(--ink);
  --el-border-color: var(--control-line);
  --el-border-radius-base: var(--radius);
}
p { margin-bottom: 16px; }
.hint { color: var(--ink-muted); font-size: var(--fs-12); }
dl { display: grid; grid-template-columns: auto 1fr; gap: 12px; }
dt { color: var(--ink-muted); }
.runner-envs :deep(.el-dialog) { border-radius: var(--radius-lg); padding: 22px; }
.runner-envs :deep(.el-dialog__title) { font-size: var(--fs-16); font-weight: 600; }
.runner-envs :deep(.el-input__inner::placeholder) { color: var(--ink-faint); }
@media (min-width: 768px) {
  th:last-child { width: 254px; }
}
</style>

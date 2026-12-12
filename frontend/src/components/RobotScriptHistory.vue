<template>
  <div>
    <button type="button" :disabled="working" @click="load()">重新整理</button>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <RouterLink v-if="trialResultId" :to="{ path: '/results/' + trialResultId }" target="_blank" rel="noopener">查看試跑結果</RouterLink>
    <p v-if="!working && !revisions.length">尚無腳本版本。</p>
    <ol v-else>
      <li v-for="revision in revisions" :key="revision.id">
        <button type="button" :disabled="working" @click="view(revision.id)">
          版本 {{ revision.id }} · {{ actions[revision.action] || revision.action }} · {{ formatDateTime(revision.created_at) }}
        </button>
        <span>{{ revision.saved_by || '系統' }}</span>
        <code v-if="revision.sha256">{{ revision.sha256.slice(0, 12) }}</code>
      </li>
    </ol>
    <button v-if="nextBefore" type="button" :disabled="working" @click="load(nextBefore)">載入較早版本</button>
    <section v-if="selected">
      <h3>版本 {{ selected.id }} 與目前腳本的差異</h3>
      <pre v-if="selected.diff">{{ selected.diff }}</pre>
      <p v-else>內容相同。</p>
      <button v-if="selected.rf_code" type="button" :disabled="working" @click="trial">試跑此版本</button>
      <button v-if="selected.rf_code && selected.diff" type="button" :disabled="working" @click="restore">回復此版本</button>
    </section>
    <section>
      <h3>AI 定位器修補</h3>
      <p v-if="!failedExecutionId">請先用目前已儲存的腳本試跑。</p>
      <template v-else>
        <form @submit.prevent="createRepair(true)">
          <label for="repair-page-url">失敗步驟的測試頁面網址</label>
          <input id="repair-page-url" v-model.trim="pageUrl" type="url" maxlength="2000" :disabled="working" required />
          <button type="submit" :disabled="working || !pageUrl">重新探勘並產生修補</button>
        </form>
        <button v-if="explorationId" type="button" :disabled="working" @click="createRepair(false)">使用既有元素目錄產生修補</button>
      </template>
      <template v-if="proposal">
        <pre>{{ proposal.diff }}</pre>
        <button type="button" :disabled="working" @click="trialCode(proposal.rf_code)">先試跑修補</button>
        <button type="button" :disabled="working" @click="applyRepair">套用並重跑</button>
      </template>
    </section>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { confirmAction } from '../composables/useConfirm'
import apiClient from '../services/apiClient'
import { caseApi } from '../services/caseApi'
import { formatDateTime } from '../utils/format'

interface Revision {
  id: number
  created_at: string
  saved_by: string | null
  action: string
  sha256: string | null
}

interface RevisionDetails extends Revision {
  rf_code: string | null
  current_sha256: string | null
  diff: string
}

interface RepairProposal {
  old_locator: string
  new_locator: string
  expected_sha256: string
  rf_code: string
  diff: string
}

interface RepairContext {
  execution_id: string
  exploration_id: string
}

const props = defineProps<{ caseId: string; caseName: string; failedExecutionId?: string; explorationId?: string }>()
const emit = defineEmits<{ restored: [code: string] }>()
const url = `/cases/${encodeURIComponent(props.caseId)}/robot-script/revisions`
const scriptUrl = `/cases/${encodeURIComponent(props.caseId)}/robot-script`
const actions: Record<string, string> = {
  baseline: '初始', generated: 'AI 生成', saved: '編輯儲存', uploaded: '上傳', restored: '回復版本', deleted: '刪除腳本', repaired: 'AI 定位器修補',
  template: '從驗收範本建立',
}
const revisions = ref<Revision[]>([])
const selected = ref<RevisionDetails | null>(null)
const nextBefore = ref<number | null>(null)
const notice = ref('')
const error = ref('')
const working = ref(false)
const proposal = ref<(RepairProposal & RepairContext) | null>(null)
const trialResultId = ref<string | null>(null)
const pageUrl = ref('')

async function run(action: () => Promise<void>) {
  error.value = ''
  working.value = true
  try {
    await action()
  } catch (err: any) {
    const detail = err?.response?.data?.detail
    error.value = typeof detail === 'string' ? detail : '無法完成腳本版本操作。'
  } finally {
    working.value = false
  }
}

async function read(before?: number | null) {
  const { data } = await apiClient.get<{ items: Revision[]; next_before: number | null }>(url, { params: { before } })
  revisions.value = before ? [...revisions.value, ...data.items] : data.items
  nextBefore.value = data.next_before
  if (!before) selected.value = null
}

async function load(before?: number | null) {
  await run(() => read(before))
}

async function view(id: number) {
  await run(async () => { selected.value = (await apiClient.get<RevisionDetails>(`${url}/${id}`)).data })
}

async function trial() {
  const code = selected.value?.rf_code
  if (!code) return
  await trialCode(code)
}

async function trialCode(code: string) {
  await run(async () => {
    const { data } = await caseApi.runTrialFromCode(props.caseId, code, props.caseName)
    trialResultId.value = data.execution_id
  })
}

async function createRepair(refreshCatalog: boolean) {
  const executionId = props.failedExecutionId
  if (!executionId) return
  await run(async () => {
    proposal.value = null
    let explorationId = props.explorationId
    if (refreshCatalog) {
      const { data } = await apiClient.post<{ exploration_id: string }>(`${scriptUrl}/repair-exploration`, {
        execution_id: executionId, page_url: pageUrl.value,
      }, { timeout: 45_000 })
      explorationId = data.exploration_id
    }
    if (!explorationId) return
    const context = { execution_id: executionId, exploration_id: explorationId }
    const { data } = await apiClient.post<RepairProposal>(`${scriptUrl}/repair-proposal`, context)
    proposal.value = { ...data, ...context }
  })
}

async function applyRepair() {
  const repair = proposal.value
  if (!repair || !await confirmAction({ title: '套用定位器修補？', message: '套用後會保留一筆新腳本版本。' })) return
  await run(async () => {
    const { diff: _diff, rf_code: _code, ...change } = repair
    const { data } = await apiClient.post<{ rf_code: string }>(`${scriptUrl}/apply-repair`, change)
    proposal.value = null
    emit('restored', data.rf_code)
    notice.value = '已套用定位器修補。'
    const run = await caseApi.runTrialFromCode(props.caseId, data.rf_code, props.caseName)
    trialResultId.value = run.data.execution_id
    await read()
  })
}

async function restore() {
  const version = selected.value
  if (!version?.rf_code || !await confirmAction({ title: `回復版本 ${version.id}？`, message: '回復會建立一筆新版本。' })) return
  await run(async () => {
    const { data } = await apiClient.post<{ rf_code: string }>(`${url}/${version.id}/restore`, {
      expected_sha256: version.current_sha256,
    })
    emit('restored', data.rf_code)
    notice.value = `已回復版本 ${version.id}。`
    await read()
  })
}

onMounted(() => load())
</script>

<style scoped>
li { display: flex; gap: .75rem; align-items: center; margin: .3rem 0; flex-wrap: wrap; }
form { display: flex; gap: .75rem; align-items: center; flex-wrap: wrap; margin-bottom: .75rem; }
pre { overflow: auto; max-height: 24rem; border: 1px solid var(--border, #ddd); padding: .75rem; }
</style>

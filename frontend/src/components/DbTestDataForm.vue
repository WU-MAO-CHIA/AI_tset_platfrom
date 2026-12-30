<template>
  <form class="db-data-form" @submit.prevent="save">
    <h2>資料庫動態測資</h2>
    <p v-if="loading" role="status">讀取資料來源…</p>
    <fieldset v-else :disabled="working || !loaded">
      <label>
        資料庫連線
        <select v-model="source.connection_id" required>
          <option value="" disabled>選擇資料庫連線</option>
          <option v-for="connection in connections" :key="connection.id" :value="connection.id">
            {{ connection.name }}
          </option>
        </select>
      </label>
      <label>唯讀 SQL<textarea class="sql-input" spellcheck="false" v-model.trim="source.sql" rows="4" maxlength="20000" required /></label>
      <label>執行筆數上限<input v-model.number="source.row_limit" type="number" min="1" max="30" required /></label>
      <div v-for="(mapping, index) in mappings" :key="index" class="mapping">
        <label>查詢欄位<input v-model.trim="mapping.column" required maxlength="128" /></label>
        <label>RF 變數名稱<input v-model.trim="mapping.variable" required pattern="[A-Za-z_][A-Za-z0-9_]*" /></label>
        <button v-if="mappings.length > 1" type="button" @click="mappings.splice(index, 1)">移除欄位</button>
      </div>
      <div class="actions">
        <button class="btn-secondary" type="button" :disabled="mappings.length >= 25" @click="mappings.push(emptyMapping())">新增欄位</button>
        <button class="btn-primary" type="submit">儲存測資設定</button>
        <button class="btn-secondary" type="button" @click="validate($event)">驗證查詢</button>
        <button class="btn-danger" v-if="saved" type="button" @click="clear">停用動態測資</button>
      </div>
    </fieldset>
    <p v-if="message" role="status">{{ message }}</p>
    <p v-if="error" role="alert">{{ error }}</p>
  </form>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import apiClient from '../services/apiClient'
import { confirmAction } from '../composables/useConfirm'

interface Source {
  connection_id: string
  sql: string
  row_limit: number
  column_variables: Record<string, string>
}

const props = defineProps<{ caseId: string }>()
const url = `/cases/${encodeURIComponent(props.caseId)}/db-test-data`
const emptyMapping = () => ({ column: '', variable: '' })
const source = reactive({ connection_id: '', sql: '', row_limit: 10 })
const mappings = ref([emptyMapping()])
const connections = ref<Array<{ id: string; name: string }>>([])
const loading = ref(true)
const loaded = ref(false)
const working = ref(false)
const saved = ref(false)
const message = ref('')
const error = ref('')

onMounted(async () => {
  try {
    const [dbs, config] = await Promise.all([
      apiClient.get<{ items: typeof connections.value }>('/db-connections'),
      apiClient.get<Source | null>(url),
    ])
    connections.value = dbs.data.items
    if (config.data) {
      const { column_variables, ...fields } = config.data
      Object.assign(source, fields)
      mappings.value = Object.entries(column_variables).map(([column, variable]) => ({ column, variable }))
      saved.value = true
    }
    loaded.value = true
  } catch {
    error.value = '無法載入動態測資設定'
  } finally {
    loading.value = false
  }
})

function payload(): Source {
  const columnVariables = Object.fromEntries(mappings.value.map(({ column, variable }) => [column, variable]))
  if (Object.keys(columnVariables).length !== mappings.value.length) {
    throw new Error('查詢欄位名稱不得重複')
  }
  return { ...source, column_variables: columnVariables }
}

async function run(action: () => Promise<string>) {
  message.value = ''
  error.value = ''
  working.value = true
  try {
    message.value = await action()
  } catch (err: any) {
    const data = err?.response?.data
    error.value = data?.message || (typeof data?.detail === 'string' ? data.detail : err?.message) || '操作失敗'
  } finally {
    working.value = false
  }
}

async function save() {
  await run(async () => {
    await apiClient.put(url, payload())
    saved.value = true
    return '已儲存動態測資設定'
  })
}

async function validate(event: MouseEvent) {
  const form = (event.currentTarget as HTMLButtonElement).form
  if (!form?.reportValidity()) return
  await run(async () => {
    const { data } = await apiClient.post<{ row_count: number }>(`${url}/validate`, payload())
    return `查詢與欄位對應有效，共 ${data.row_count} 筆測資`
  })
}

async function clear() {
  if (!await confirmAction({ title: '停用此案例的資料庫動態測資？' })) return
  await run(async () => {
    await apiClient.delete(url)
    saved.value = false
    Object.assign(source, { connection_id: '', sql: '', row_limit: 10 })
    mappings.value = [emptyMapping()]
    return '已停用動態測資'
  })
}
</script>

<style scoped>
.db-data-form fieldset { display: grid; gap: 16px; min-width: 0; }
.db-data-form label { display: grid; gap: 6px; min-width: 0; }
.db-data-form :is(input, textarea, select) { min-width: 0; max-width: 100%; }
.mapping label { flex: 1 1 180px; }
.db-data-form fieldset { border: 0; padding: 0; margin: 0; }
.mapping, .actions { display: flex; flex-wrap: wrap; align-items: end; gap: .75rem; }
.db-data-form [role='alert'] { color: var(--fail); }
</style>

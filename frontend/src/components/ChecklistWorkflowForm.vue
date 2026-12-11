<template>
  <form @submit.prevent="save">
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="saved" role="status">已儲存流程設定。</p>
    <fieldset :disabled="working || !loaded">
      <label><input v-model="enabled" type="checkbox" /> 依清單順序執行，階段未通過時停止</label>
      <div v-if="enabled">
        <p>填入各階段要提供給後續案例的 RF 變數名稱，以逗號分隔。</p>
        <ol>
          <li v-for="item in items" :key="item.id">
            <label>
              {{ item.test_case?.case_number || item.test_case_id }} · {{ item.test_case?.name || '案例' }}
              <input v-model.trim="names[item.test_case_id]" placeholder="ORDER_ID" />
            </label>
          </li>
        </ol>
        <h3>交易對帳</h3>
        <label><input v-model="reconcile" type="checkbox" /> 所有階段通過後比對交易欄位</label>
        <template v-if="reconcile">
          <div v-for="(check, index) in checks" :key="index" class="check-row">
            <label>欄位名稱<input v-model.trim="check.label" placeholder="訂單狀態" maxlength="128" required /></label>
            <label>來源流程變數<input v-model.trim="check.left_variable" placeholder="ERP_STATE" required /></label>
            <label>比對來源<select v-model="check.right_source"><option value="workflow">流程變數</option><option value="database">資料庫欄位</option></select></label>
            <label>變數或欄位名稱<input v-model.trim="check.right_field" :placeholder="check.right_source === 'database' ? 'state' : 'WEB_STATE'" required /></label>
            <label>比對方式<select v-model="check.compare_as"><option value="text">文字</option><option value="number">數值</option></select></label>
            <button v-if="checks.length > 1" type="button" @click="checks.splice(index, 1)">移除</button>
          </div>
          <button type="button" :disabled="checks.length >= 20" @click="checks.push(newCheck())">新增對帳欄位</button>
          <div v-if="usesDatabase" class="lookup">
            <label>資料庫連線<select v-model="lookup.connection_id" required>
              <option value="" disabled>選擇已登記連線</option>
              <option v-for="connection in connections" :key="connection.id" :value="connection.id">{{ connection.name }}</option>
            </select></label>
            <label>唯讀 SQL<textarea v-model.trim="lookup.sql" rows="3" maxlength="20000" placeholder="SELECT state FROM orders WHERE order_id = :id" required /></label>
            <label>查詢參數對應<textarea v-model.trim="bindingLines" rows="2" placeholder="id=ORDER_ID" required /></label>
            <p>每行填一組「查詢參數=流程變數」。查詢須回傳一筆交易。</p>
          </div>
        </template>
      </div>
      <button type="submit" :disabled="enabled && !items.length">儲存流程設定</button>
    </fieldset>
  </form>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import apiClient from '../services/apiClient'
import type { ChecklistItem } from '../services/checklistApi'

interface Workflow {
  enabled: boolean
  outputs: Record<string, string[]>
  reconciliation?: Reconciliation
}

interface Check {
  label: string
  left_variable: string
  right_source: 'workflow' | 'database'
  right_field: string
  compare_as: 'text' | 'number'
}

interface Reconciliation {
  checks: Check[]
  lookup?: { connection_id: string; sql: string; bindings: Record<string, string> }
}

const props = defineProps<{ checklistId: string; items: ChecklistItem[] }>()
const path = `/checklists/${encodeURIComponent(props.checklistId)}/workflow`
const names = reactive<Record<string, string>>({})
const enabled = ref(false)
const loaded = ref(false)
const working = ref(false)
const saved = ref(false)
const error = ref('')
const reconcile = ref(false)
const newCheck = (): Check => ({ label: '', left_variable: '', right_source: 'workflow', right_field: '', compare_as: 'text' })
const checks = ref<Check[]>([newCheck()])
const lookup = reactive({ connection_id: '', sql: '' })
const bindingLines = ref('')
const usesDatabase = computed(() => reconcile.value && checks.value.some(check => check.right_source === 'database'))
const connections = ref<Array<{ id: string; name: string }>>([])

watch(usesDatabase, async (needed) => {
  if (!needed || connections.value.length) return
  try {
    const { data } = await apiClient.get<{ items: typeof connections.value }>('/db-connections')
    connections.value = data.items
  } catch {
    error.value = '無法載入資料庫連線'
  }
})

onMounted(async () => {
  try {
    const { data } = await apiClient.get<Workflow>(path)
    enabled.value = data.enabled
    for (const [caseId, outputs] of Object.entries(data.outputs)) names[caseId] = outputs.join(', ')
    if (data.reconciliation) {
      reconcile.value = true
      checks.value = data.reconciliation.checks
      if (data.reconciliation.lookup) {
        const { bindings, ...fields } = data.reconciliation.lookup
        Object.assign(lookup, fields)
        bindingLines.value = Object.entries(bindings).map(([parameter, variable]) => `${parameter}=${variable}`).join('\n')
      }
    }
    loaded.value = true
  } catch {
    error.value = '無法載入流程設定'
  }
})

async function save() {
  error.value = ''
  saved.value = false
  const outputs: Workflow['outputs'] = {}
  const used = new Set<string>()
  if (enabled.value) {
    for (const item of props.items) {
      const values = (names[item.test_case_id] || '').split(/[,，]/).map(value => value.trim().toUpperCase()).filter(Boolean)
      for (const value of values) {
        const key = value.replace(/_/g, '')
        if (!/^[A-Z][A-Z0-9_]{0,63}$/.test(value) || used.has(key)) {
          error.value = '流程變數需以英文字母開頭，只能含英文字母、數字與底線，且名稱不得重複。'
          return
        }
        used.add(key)
      }
      if (values.length) outputs[item.test_case_id] = values
    }
  }
  working.value = true
  try {
    const body: Workflow = { enabled: enabled.value, outputs }
    if (enabled.value && reconcile.value) {
      const defined = new Set(Object.values(outputs).flat())
      const fields = checks.value.map(check => ({
        ...check, left_variable: check.left_variable.toUpperCase(),
        right_field: check.right_source === 'workflow' ? check.right_field.toUpperCase() : check.right_field,
      }))
      if (fields.some(check => !defined.has(check.left_variable) || (check.right_source === 'workflow' && !defined.has(check.right_field)))) {
        error.value = '對帳引用的流程變數須先設定為案例輸出。'
        return
      }
      body.reconciliation = { checks: fields }
      if (usesDatabase.value) {
        const bindings: Record<string, string> = Object.create(null)
        for (const line of bindingLines.value.split('\n').map(line => line.trim()).filter(Boolean)) {
          const match = /^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*([A-Za-z][A-Za-z0-9_]*)$/.exec(line)
          const variable = match?.[2]?.toUpperCase()
          if (!match || !variable || !defined.has(variable) || bindings[match[1]]) {
            error.value = '請檢查查詢參數的格式、重複項目和流程變數。'
            return
          }
          bindings[match[1]] = variable
        }
        body.reconciliation.lookup = { ...lookup, bindings }
      }
    }
    await apiClient.put(path, body)
    if (!enabled.value) for (const caseId of Object.keys(names)) delete names[caseId]
    saved.value = true
  } catch {
    error.value = '無法儲存流程設定'
  } finally {
    working.value = false
  }
}
</script>

<style scoped>
fieldset { border: 0; padding: 0; margin: 0; }
li label { display: flex; flex-wrap: wrap; gap: .5rem; align-items: center; padding: .25rem; }
.check-row { display: flex; flex-wrap: wrap; gap: .5rem; align-items: end; margin: .75rem 0; }
.check-row label, .lookup, .lookup label { display: grid; gap: .4rem; }
.lookup { max-width: 42rem; margin: .75rem 0; }
</style>

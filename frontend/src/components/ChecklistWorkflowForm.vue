<template>
  <form @submit.prevent="save">
    <p>Runner 是實際執行測試的環境。啟用流程後，案例會依清單順序逐一執行，即使分別使用網頁和桌面環境也一樣。任一階段未通過，後續案例會略過。</p>
    <p v-if="items.length < 2">目前清單少於兩個案例，沒有下一階段要接收資料，可保持關閉。</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="saved" role="status">已儲存流程設定。</p>
    <fieldset :disabled="working || !loaded">
      <label><input v-model="enabled" type="checkbox" /> 依清單順序執行，階段未通過時停止</label>
      <div v-if="enabled">
        <p>例如網頁案例建立訂單後，可將訂單編號傳給桌面案例查核。只有需要傳值的階段才要填入輸出名稱，多個名稱用逗號分隔。</p>
        <details>
          <summary>如何傳遞訂單編號</summary>
          <p>在建立訂單的案例下方填入 <code>ORDER_ID</code>。在該案例的 Robot Framework 腳本匯入以下函式庫，取得訂單編號後呼叫 <code>Set Workflow Output</code>。</p>
          <pre>*** Settings ***
Library    ${CURDIR}/../libs/WorkflowOutputLibrary.py

*** Test Cases ***
輸出訂單編號
    Set Workflow Output    ORDER_ID    SO-098</pre>
          <p>將範例的 SO-098 換成實際訂單編號。後續案例用 <code>${ORDER_ID}</code> 取值。若已設定的輸出缺漏，流程會停止。</p>
        </details>
        <ol>
          <li v-for="item in items" :key="item.id">
            <label>
              {{ item.test_case?.case_number || item.test_case_id }} · {{ item.test_case?.name || '案例' }}
              <input v-model.trim="names[item.test_case_id]" placeholder="ORDER_ID" />
            </label>
          </li>
        </ol>
      </div>
      <button class="btn-secondary" type="submit" :disabled="enabled && !items.length">儲存流程設定</button>
    </fieldset>
  </form>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import apiClient from '../services/apiClient'
import type { ChecklistItem } from '../services/checklistApi'

interface Workflow {
  enabled: boolean
  outputs: Record<string, string[]>
}

const props = defineProps<{ checklistId: string; items: ChecklistItem[] }>()
const path = `/checklists/${encodeURIComponent(props.checklistId)}/workflow`
const names = reactive<Record<string, string>>({})
const enabled = ref(false)
const loaded = ref(false)
const working = ref(false)
const saved = ref(false)
const error = ref('')

onMounted(async () => {
  try {
    const { data } = await apiClient.get<Workflow>(path)
    enabled.value = data.enabled
    for (const [caseId, outputs] of Object.entries(data.outputs)) names[caseId] = outputs.join(', ')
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
    await apiClient.put(path, { enabled: enabled.value, outputs })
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
form { margin-top: 8px; max-width: 760px; line-height: 1.6; }
fieldset { border: 0; padding: 0; margin: 0; min-width: 0; }
p, details, button { margin: 8px 0; }
summary { cursor: pointer; color: var(--brand-strong); }
pre { background: var(--table-head); overflow-x: auto; padding: 12px; }
ol { padding-left: 24px; }
li label { display: flex; flex-wrap: wrap; gap: .5rem; align-items: center; padding: .25rem; }
</style>

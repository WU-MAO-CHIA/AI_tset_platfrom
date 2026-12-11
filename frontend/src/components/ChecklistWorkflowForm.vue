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
      </div>
      <button type="submit" :disabled="enabled && !items.length">儲存流程設定</button>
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
fieldset { border: 0; padding: 0; margin: 0; }
li label { display: flex; flex-wrap: wrap; gap: .5rem; align-items: center; padding: .25rem; }
</style>

<template>
  <form @submit.prevent="save" @input="saved = false">
    <p class="muted">適用於在此環境執行的案例。值會出現在 RF 腳本或報告中，請勿填入密碼或金鑰。</p>
    <p v-if="error" role="alert" class="error-text">{{ error }}</p>
    <p v-if="!ready && !error" role="status">載入中…</p>
    <button v-if="!ready && error" type="button" class="btn-secondary" @click="load">重試</button>
    <fieldset v-if="ready" :disabled="saving">
      <div v-for="(row, i) in rows" :key="i" class="variable">
        <input v-model.trim="row.key" required maxlength="64" placeholder="BASE_URL" :aria-label="'變數名稱 ' + (i+1)" />
        <input v-model="row.value" maxlength="2048" placeholder="https://qa.example.test" :aria-label="'變數值 ' + (i+1)" />
        <button type="button" class="btn-secondary" @click="rows.splice(i,1); saved = false">移除</button>
      </div>
      <div class="inline-actions">
        <button class="btn-secondary" type="button" :disabled="rows.length >= 50" @click="rows.push({key: '', value: ''}); saved = false">新增變數</button>
        <button class="btn-primary">{{ saving ? '儲存中…' : '儲存變數' }}</button>
        <span v-if="saved" role="status">已儲存</span>
      </div>
    </fieldset>
  </form>
</template>
<script setup lang="ts">
import { onMounted, ref } from 'vue'
import apiClient from '../services/apiClient'
const props = defineProps<{ environmentId: string }>()
const path = '/admin/runner-variables/' + encodeURIComponent(props.environmentId)
const rows = ref<{key: string; value: string}[]>([])
const saved = ref(false)
const saving = ref(false)
const ready = ref(false)
const error = ref('')
async function load() {
  error.value = ''
  try {
    const { data } = await apiClient.get<{variables: Record<string, string>}>(path)
    rows.value = Object.entries(data.variables).map(([key, value]) => ({ key, value }))
    ready.value = true
  } catch (e) { error.value = (e as Error).message }
}
async function save() {
  saved.value = false
  const keys = rows.value.map(r => r.key.toLowerCase().replace(/_/g, ''))
  if (new Set(keys).size !== keys.length) {
    error.value = '變數名稱重複，RF 會忽略大小寫及底線。'
    return
  }
  saving.value = true
  error.value = ''
  try {
    await apiClient.put(path, { variables: Object.fromEntries(rows.value.map(r => [r.key, r.value])) })
    saved.value = true
  } catch (e) { error.value = (e as Error).message }
  finally { saving.value = false }
}
onMounted(load)
</script>
<style scoped>
form, fieldset { display: grid; gap: 14px; min-width: 0; border: none; }
.variable { display: grid; gap: 8px; grid-template-columns: 2fr 3fr auto; }
.variable input { min-width: 0; width: 100%; }
@media(max-width: 540px) { .variable { grid-template-columns: 1fr; } }
</style>

<template>
  <form @submit.prevent="save">
    <h2>專案 AI 資料政策</h2>
    <p class="muted">設定適用於此平台所有案例及使用者，儲存後從下一次請求生效。</p>
    <p v-if="error" class="error-text" role="alert">{{ error }}</p>
    <p v-if="!policy && !error" role="status">載入政策中…</p>
    <button v-if="!policy && error" type="button" class="btn-secondary" @click="load">重新載入</button>
    <fieldset v-if="policy" :disabled="busy" @input="saved = false">
      <label>可使用的 AI 服務
        <select v-model="policy.mode">
          <option value="all">已設定的服務</option>
          <option value="ollama">僅限指定的 Ollama 服務</option>
          <option value="off">停用 AI</option>
        </select>
      </label>
      <template v-if="policy.mode !== 'off'">
        <label>允許的模型 ID（每行一個，留空表示不限制模型）
          <textarea v-model="models" rows="3" placeholder="ollama:llama3.2" />
        </label>
        <label class="check"><input v-model="policy.text_only" type="checkbox" />只傳送本次輸入的文字</label>
        <p class="muted">啟用後不附加對話紀錄、既有 RF 腳本、附件或頁面元素，並停用 AI 頁面探索、驗證碼辨識和試跑失敗分析。使用者輸入的文字仍會送往模型，請勿填入機密。</p>
      </template>
      <p v-if="blocked" class="warning">目前模型 {{ activeModel }} 不在允許範圍內。儲存後請到「LLM 設定」選擇可用模型。</p>
      <div class="inline-actions">
        <button class="btn-primary" :disabled="busy">{{ busy ? '儲存中…' : '儲存政策' }}</button>
        <span v-if="saved" role="status">已儲存政策</span>
      </div>
    </fieldset>
  </form>
</template>
<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import apiClient from '../services/apiClient'
const props = defineProps<{ activeModel: string }>()
const emit = defineEmits<{ (e: 'saved'): void }>()
interface Policy { mode: 'all' | 'ollama' | 'off'; allowed_models: string[]; text_only: boolean }
const policy = ref<Policy>()
const models = ref('')
const saved = ref(false)
const busy = ref(false)
const error = ref('')
const allowed = computed(() => models.value.split('\n').map(s => s.trim()).filter(Boolean))
const blocked = computed(() => props.activeModel && policy.value?.mode !== 'off' && (
  (policy.value?.mode === 'ollama' && !props.activeModel.startsWith('ollama:')) ||
  (allowed.value.length && !allowed.value.includes(props.activeModel))))
async function load() {
  error.value = ''
  try {
    const { data } = await apiClient.get<Policy>('/admin/ai-policy')
    models.value = data.allowed_models.join('\n')
    policy.value = data
  } catch { error.value = '無法讀取 AI 資料政策' }
}
async function save() {
  busy.value = true
  error.value = ''
  saved.value = false
  try {
    await apiClient.put('/admin/ai-policy', { ...policy.value, allowed_models: allowed.value })
    saved.value = true
    emit('saved')
  } catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}
onMounted(load)
</script>
<style scoped>
form, fieldset, label { display: grid; gap: 12px; max-width: 640px; }
fieldset { border: 0; gap: 18px; margin-top: 10px; min-width: 0; }
.check { display: flex; align-items: center; gap: 8px; }
.warning { color: var(--queued); }
</style>

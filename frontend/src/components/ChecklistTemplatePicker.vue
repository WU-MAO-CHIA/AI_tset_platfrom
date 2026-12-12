<template>
  <div class="modal-overlay" @click.self="close">
    <form class="modal" role="dialog" aria-modal="true" aria-labelledby="template-title" @submit.prevent="create">
      <h2 id="template-title">從驗收範本建立</h2>
      <p v-if="error" role="alert">{{ error }}</p>
      <p v-if="loading" role="status">載入驗收範本…</p>
      <template v-else-if="selected">
        <label for="acceptance-template">驗收範本</label>
        <select id="acceptance-template" v-model="templateId" :disabled="saving">
          <option v-for="item in templates" :key="item.id" :value="item.id">{{ item.name }}</option>
        </select>
        <p>{{ selected.description }}</p>
        <label for="acceptance-name">清單名稱</label>
        <input id="acceptance-name" v-model="name" :disabled="saving" maxlength="255" required />
        <label for="acceptance-linux">Linux Runner</label>
        <select id="acceptance-linux" v-model="linuxId" :disabled="saving">
          <option v-for="runner in linuxRunners" :key="runner.id" :value="runner.id">{{ runner.name }}</option>
        </select>
        <template v-if="selected.requires_windows">
          <label for="acceptance-windows">Windows Runner</label>
          <select id="acceptance-windows" v-model="windowsId" :disabled="saving" required>
            <option disabled value="">選擇 Windows Runner</option>
            <option v-for="runner in windowsRunners" :key="runner.id" :value="runner.id">{{ runner.name }}</option>
          </select>
          <p v-if="!windowsRunners.length">請先在執行環境啟用一台 Windows Runner。</p>
        </template>
        <details>
          <summary>執行前要設定的變數</summary>
          <dl>
            <template v-for="stage in selected.stages" :key="stage.name">
              <dt>{{ stage.name }}</dt>
              <dd><code v-for="variable in stage.variables" :key="variable">{{ variable }}</code></dd>
            </template>
          </dl>
        </details>
      </template>
      <div class="modal-actions">
        <button type="button" class="btn-secondary" :disabled="saving" @click="close">取消</button>
        <button type="submit" class="btn-primary" :disabled="!canCreate">{{ saving ? '建立中…' : '建立清單' }}</button>
      </div>
    </form>
  </div>
</template>

<script setup lang="ts">
import { isAxiosError } from 'axios'
import { computed, onMounted, ref, watch } from 'vue'
import apiClient from '../services/apiClient'
import { BUILTIN_ENVIRONMENT_ID, listEnvironments, type RunnerEnvironment } from '../services/runnerEnvironmentApi'

interface AcceptanceTemplate {
  id: string
  name: string
  description: string
  requires_windows: boolean
  stages: Array<{ name: string; variables: string[] }>
}

const emit = defineEmits<{ close: []; created: [id: string] }>()
const templates = ref<AcceptanceTemplate[]>([])
const runners = ref<RunnerEnvironment[]>([])
const templateId = ref('')
const name = ref('')
const linuxId = ref(BUILTIN_ENVIRONMENT_ID)
const windowsId = ref('')
const loading = ref(true)
const saving = ref(false)
const error = ref('')
const selected = computed(() => templates.value.find(item => item.id === templateId.value))
const linuxRunners = computed(() => runners.value.filter(runner => runner.enabled && runner.kind === 'linux'))
const windowsRunners = computed(() => runners.value.filter(runner => runner.enabled && runner.kind === 'windows'))
const canCreate = computed(() => !loading.value && !saving.value && selected.value && name.value.trim()
  && linuxId.value && (!selected.value.requires_windows || windowsId.value))

watch(selected, item => { name.value = item?.name ?? '' })

function close() {
  if (!saving.value) emit('close')
}

onMounted(async () => {
  try {
    const [response, environments] = await Promise.all([
      apiClient.get<{ items: AcceptanceTemplate[] }>('/checklist-templates'),
      listEnvironments(),
    ])
    templates.value = response.data.items
    runners.value = environments
    templateId.value = templates.value[0]?.id ?? ''
    linuxId.value = linuxRunners.value.find(runner => runner.is_builtin)?.id ?? linuxRunners.value[0]?.id ?? ''
  } catch {
    error.value = '無法載入驗收範本或執行環境。'
  } finally {
    loading.value = false
  }
})

async function create() {
  if (!canCreate.value || !selected.value) return
  saving.value = true
  error.value = ''
  try {
    const { data } = await apiClient.post<{ id: string }>(
      `/checklist-templates/${encodeURIComponent(selected.value.id)}/instantiate`,
      { name: name.value.trim(), linux_environment_id: linuxId.value,
        windows_environment_id: selected.value.requires_windows ? windowsId.value : null },
    )
    emit('created', data.id)
  } catch (err) {
    const detail = isAxiosError(err) ? err.response?.data?.detail : undefined
    error.value = typeof detail === 'string' ? detail : '無法從範本建立清單。'
  } finally {
    saving.value = false
  }
}
</script>

<style scoped>
.modal { max-height: 90vh; overflow: auto; }
dd { display: flex; flex-wrap: wrap; gap: .3rem .6rem; margin: .3rem 0 .8rem; }
code { overflow-wrap: anywhere; }
</style>

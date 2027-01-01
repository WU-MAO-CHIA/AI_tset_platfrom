<template>
  <p v-if="loading" role="status" class="muted">正在載入 RF 日誌…</p>
  <p v-if="failed" role="alert">無法載入 RF 日誌，請再點一次 LOG 重試。</p>
  <iframe
    ref="frame"
    :srcdoc="logHtml || reportHtml"
    referrerpolicy="no-referrer"
    class="rf-iframe"
    title="RF 測試報告"
    sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox"
  />
</template>

<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { getRfReportHtml } from '../services/executionApi'

const props = defineProps<{ executionId: string; reportPath: string; reportHtml: string }>()
const frame = ref<HTMLIFrameElement>()
const logHtml = ref('')
const loading = ref(false)
const failed = ref(false)

async function navigate(event: MessageEvent) {
  // sandbox 文件的 origin 為 null。僅接受目前框架，目錄由主頁決定。
  if (!frame.value?.contentWindow || event.source !== frame.value.contentWindow || event.origin !== 'null'
    || event.data?.type !== 'rf-navigate' || loading.value) return
  const file = event.data.file
  if (file === 'report.html') {
    logHtml.value = ''
    failed.value = false
    return
  }
  if (typeof file !== 'string' || !/^log\.html(?:#[\w-]+)?$/.test(file)) return
  loading.value = true
  failed.value = false
  try {
    const path = props.reportPath.replace(/report\.html$/, 'log.html')
    logHtml.value = await getRfReportHtml(props.executionId, path, file.slice('log.html'.length))
  } catch {
    failed.value = true
  } finally {
    loading.value = false
  }
}

onMounted(() => window.addEventListener('message', navigate))
onUnmounted(() => window.removeEventListener('message', navigate))
</script>

<style scoped>
.rf-iframe { width: 100%; height: 80vh; border: 1px solid var(--line); border-radius: var(--radius-lg); }
</style>

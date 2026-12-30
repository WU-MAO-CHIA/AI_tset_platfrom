<template>
  <dialog ref="dialog" aria-labelledby="script-title" @cancel.prevent="cancel">
    <div class="editor-shell">
      <header>
        <AppIcon name="code" />
        <h2 id="script-title">編輯 Robot Framework 腳本</h2>
      </header>
      <RFCodeEditor v-model="draft" :read-only="saving" />
      <p v-if="source !== initial" role="alert">原始腳本已更新。請先複製需要保留的內容，關閉後再編輯。</p>
      <p v-else-if="error" role="alert">{{ error }}</p>
      <footer>
        <span>{{ draft.split('\n').length }} 行</span>
        <button type="button" :disabled="saving" @click="cancel">取消</button>
        <button type="button" class="btn-primary" :disabled="saving || !draft.trim() || source !== initial"
          @click="$emit('apply', draft)">
          {{ saving ? '儲存中…' : persist ? '儲存腳本' : '套用至案例' }}
        </button>
      </footer>
    </div>
  </dialog>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import AppIcon from './AppIcon.vue'
import RFCodeEditor from './RFCodeEditor/index.vue'

const props = defineProps<{ source: string; saving: boolean; persist: boolean; error: string }>()
const emit = defineEmits<{ cancel: []; apply: [value: string] }>()
const dialog = ref<HTMLDialogElement>()
const initial = props.source
const draft = ref(initial)

function cancel() {
  if (props.saving) return
  if (draft.value !== initial && !window.confirm('放棄尚未套用的腳本變更？')) return
  emit('cancel')
}
onMounted(() => dialog.value?.showModal())
onBeforeUnmount(() => dialog.value?.close())
</script>

<style scoped>
dialog {
  margin: auto;
  width: min(1080px, 100% - 32px);
  height: min(840px, 100dvh - 48px);
  border: none;
  border-radius: var(--radius-lg);
  color: var(--editor-text);
  background: var(--editor-bg);
}
dialog::backdrop { background: rgb(12 17 28 / 50%); }
.editor-shell { display: flex; flex-direction: column; height: 100%; }
header, footer { display: flex; align-items: center; padding: 12px 16px; background: var(--editor-bar); gap: 10px; }
header { border-bottom: 1px solid var(--editor-line); }
header svg { color: var(--editor-blue); }
h2 { font-size: var(--fs-14); }
footer { border-top: 1px solid var(--editor-line); }
footer span { color: var(--editor-muted); font-size: var(--fs-12); margin-right: auto; }
button:not(.btn-primary) { background: transparent; border-color: #536076; color: var(--editor-text); }
button:not(.btn-primary):hover { background: var(--editor-line); }
button:focus-visible { outline-color: var(--editor-blue); }
p { padding: 8px 16px; color: #ffabb3; }
</style>

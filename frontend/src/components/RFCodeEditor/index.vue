<template>
  <div ref="editorContainer" class="rf-editor" data-testid="rf-editor" :aria-busy="loading">
    <div v-if="failed" class="editor-message" role="alert">
      無法載入編輯器。<button type="button" @click="loadEditor">重試</button>
    </div>
    <div v-else-if="loading" class="editor-message" role="status">載入編輯器中…</div>
  </div>
</template>

<script setup lang="ts">
defineOptions({ name: 'RFCodeEditor' })

import { ref, computed, onMounted, onBeforeUnmount, watch, nextTick } from 'vue'
import type { editor as MonacoEditor } from 'monaco-editor/esm/vs/editor/editor.api.js'

const props = defineProps<{
  modelValue: string
  readOnly?: boolean
  original?: string
  language?: string
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', value: string): void
}>()

const editorContainer = ref<HTMLElement | null>(null)
let editor: MonacoEditor.IStandaloneCodeEditor | null = null
let diff: MonacoEditor.IStandaloneDiffEditor | undefined
let ignoreModelChange = false

const language = computed(() => props.language || 'robotframework')

const loading = ref(false)
const failed = ref(false)
let observer: IntersectionObserver | undefined

async function loadEditor() {
  if (loading.value || editor || diff || !editorContainer.value) return
  observer?.disconnect()
  failed.value = false
  loading.value = true
  try {
    const monaco = await import('./monaco')
    loading.value = false
    await nextTick()
    // 網路較慢時，使用者可能已關閉對話框或切換案例。
    if (editorContainer.value) initEditor(monaco, editorContainer.value)
  } catch (error) {
    console.error('Unable to load Monaco', error)
    loading.value = false
    failed.value = true
  }
}

function initEditor(monaco: typeof import('./monaco'), container: HTMLElement) {
  // 切到報告時 KeepAlive 會暫時移除容器，仍須從 :root 取得完整主題色。
  const styles = getComputedStyle(document.documentElement)
  const color = (name: string) => styles.getPropertyValue('--editor-' + name).trim()
  monaco.editor.defineTheme('platform-dark', {
    base: 'vs-dark',
    inherit: true,
    rules: [
      { token: 'keyword', foreground: color('violet') },
      { token: 'keyword.section', foreground: color('blue'), fontStyle: 'bold' },
      { token: 'variable', foreground: color('gold') },
      { token: 'string', foreground: color('mint') },
      { token: 'entity.name.testcase', foreground: color('text'), fontStyle: 'bold' },
      { token: 'comment', foreground: '#95a2b8', fontStyle: 'italic' },
    ],
    colors: {
      'editor.background': color('bg'),
      'editor.foreground': color('text'),
      'editorGutter.background': color('bg'),
      'editorLineNumber.foreground': '#8996ab',
      'editorLineNumber.activeForeground': color('text'),
      'editorCursor.foreground': color('blue'),
      'editor.lineHighlightBackground': color('bar'),
      'editor.selectionBackground': '#354e78',
      'editorIndentGuide.background1': color('line'),
      'editorWidget.background': color('bar'),
      'focusBorder': color('blue'),
    },
  })
  const options: MonacoEditor.IStandaloneEditorConstructionOptions = {
    theme: 'platform-dark',
    readOnly: props.readOnly,
    ariaLabel: props.readOnly ? 'Robot Framework 程式碼預覽' : 'Robot Framework 程式碼編輯器',
    fontFamily: styles.getPropertyValue('--font-mono'),
    fontSize: 14,
    lineHeight: 24,
    padding: { top: 16, bottom: 16 },
    lineNumbersMinChars: 3,
    minimap: { enabled: false },
    scrollBeyondLastLine: false,
    automaticLayout: true,
    bracketPairColorization: { enabled: false },
    tabSize: 4,
    insertSpaces: true,
    wordWrap: 'on',
    wrappingIndent: 'same',
    renderLineHighlight: props.readOnly ? 'none' : 'line',
    scrollbar: { alwaysConsumeMouseWheel: false },
  }

  if (props.original !== undefined) {
    diff = monaco.editor.createDiffEditor(container, {
      ...options, readOnly: true, renderSideBySide: false, renderOverviewRuler: false,
      ignoreTrimWhitespace: false, originalEditable: false,
    })
    diff.setModel({
      original: monaco.editor.createModel(props.original, language.value),
      modified: monaco.editor.createModel(props.modelValue, language.value),
    })
    return
  }

  editor = monaco.editor.create(container, {
    ...options, value: props.modelValue, language: language.value,
  })

  editor.onDidChangeModelContent(() => {
    if (!ignoreModelChange && editor) {
      emit('update:modelValue', editor.getValue())
    }
  })
  if (!props.readOnly) editor.focus()
}

watch(() => props.modelValue, (newVal) => {
  if (editor && !ignoreModelChange && editor.getValue() !== newVal) {
    ignoreModelChange = true
    editor.setValue(newVal)
    ignoreModelChange = false
  }
})

watch(() => props.readOnly, (newVal) => {
  if (editor) {
    editor.updateOptions({ readOnly: newVal })
  }
})

onMounted(() => {
  // v-show 會先掛載隱藏的預覽。首次可見才載入，之後保留捲動位置和選取範圍。
  if (props.readOnly && editorContainer.value && typeof IntersectionObserver !== 'undefined') {
    observer = new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting)) loadEditor()
    })
    observer.observe(editorContainer.value)
  } else {
    loadEditor()
  }
})

onBeforeUnmount(() => {
  observer?.disconnect()
  const models = diff?.getModel()
  diff?.dispose()
  models?.original.dispose()
  models?.modified.dispose()
  editor?.dispose()
  editor = null
})
</script>

<style scoped>
.rf-editor {
  width: 100%;
  height: 100%;
  min-height: 0;
  overflow: hidden;
  color-scheme: dark;
  background: var(--editor-bg);
}
.editor-message {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 16px;
  color: var(--editor-muted);
  font-size: 13px;
}
.editor-message button { color: var(--editor-blue); background: none; border-color: var(--editor-line); }
</style>

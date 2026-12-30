<template>
  <div ref="workspace" class="script-workspace" :style="{ '--split': split + '%' }">
    <section aria-label="測試對話"><slot name="chat" /></section>
    <div role="separator" aria-label="調整對話欄寬" aria-orientation="vertical" tabindex="0"
      :aria-valuenow="split" :aria-valuemin="30" :aria-valuemax="60" class="divider"
      @pointerdown="startDrag" @pointermove="resize" @dblclick="split = 40"
      @keydown.left.prevent="adjust(split - 2)" @keydown.right.prevent="adjust(split + 2)"
      @keydown.home.prevent="split = 30" @keydown.end.prevent="split = 60" />
    <section aria-label="腳本預覽"><slot name="script" /></section>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useLocalStorage } from '@vueuse/core'

const workspace = ref<HTMLElement>()
const split = useLocalStorage('platform.chat.width', 40)

function adjust(percent: number) {
  split.value = Math.max(30, Math.min(60, Math.round(percent)))
}
function startDrag(event: PointerEvent) {
  if (event.button !== 0) return
  const handle = event.currentTarget as HTMLElement
  handle.setPointerCapture(event.pointerId)
}
function resize(event: PointerEvent) {
  const handle = event.currentTarget as HTMLElement
  if (!workspace.value || !handle.hasPointerCapture(event.pointerId)) return
  const bounds = workspace.value.getBoundingClientRect()
  adjust(100 * (event.clientX - bounds.left) / bounds.width)
}
</script>

<style scoped>
.script-workspace {
  display: grid;
  grid-template-columns: clamp(285px, var(--split), 100% - 365px) 18px minmax(0, 1fr);
  grid-template-rows: minmax(0, 1fr);
  height: max(450px, 100dvh - var(--nav-h) - 222px);
}
section { min-width: 0; min-height: 0; }
.divider { cursor: col-resize; display: grid; place-items: center; touch-action: none; user-select: none; }
.divider::after { content: ''; width: 3px; height: 36px; border-radius: 3px; background: var(--control-line); }
.divider:hover::after, .divider:focus-visible::after, .divider:active::after { background: var(--brand); }
@media (max-width: 767px) {
  .script-workspace {
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: max(360px, 52dvh) max(420px, 66dvh);
    height: auto;
    gap: 16px;
  }
  .divider { display: none; }
}
</style>

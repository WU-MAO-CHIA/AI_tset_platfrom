<template>
  <dialog ref="dialog" aria-labelledby="dialog-title" @cancel.prevent="dismiss" @click.self="dismiss">
    <div class="modal">
      <h2 id="dialog-title">{{ title }}</h2>
      <slot />
    </div>
  </dialog>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'

const props = defineProps<{ title: string; busy: boolean }>()
const emit = defineEmits<{ dismiss: [] }>()
const dialog = ref<HTMLDialogElement>()

function dismiss() {
  if (!props.busy) emit('dismiss')
}

onMounted(() => dialog.value?.showModal())
onBeforeUnmount(() => dialog.value?.close())
</script>

<style scoped>
dialog {
  margin: auto;
  width: min(420px, 100% - 32px);
  border: 0;
  border-radius: var(--radius-lg);
  color: var(--ink);
}
dialog::backdrop { background: rgb(20 35 62 / 38%); }
.modal { box-shadow: none; }
</style>

import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { resolve } from 'path'

export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: [
      { find: '@', replacement: resolve(__dirname, 'src') },
      // Robot Framework 使用自訂語法，僅需編輯器核心，不載入其他程式語言套件。
      { find: /^monaco-editor$/, replacement: 'monaco-editor/esm/vs/editor/edcore.main.js' },
    ],
  },
  build: {
    rollupOptions: {
      output: {
        // 依編輯器模組拆分，讓 Rollup 一起分配相依套件，避免載入循環。
        manualChunks(id) {
          if (!id.includes('/monaco-editor/esm/vs/')) return
          const entry = id.split('/').pop()?.replace(/\.js$/, '')
          if (entry && [
            'dom', 'textModel', 'viewModelImpl', 'viewLines', 'pointerHandler', 'textAreaHandler',
            'view', 'codeEditorWidget', 'diffEditorWidget', 'standaloneServices', 'editor.api',
            'suggestController', 'inlineCompletions.contribution', 'findController',
            'codeActionContributions', 'stickyScrollContribution', 'folding', 'hoverContribution',
          ].includes(entry)) return 'monaco-' + entry
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
})

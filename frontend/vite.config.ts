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
        // 以 Monaco 自己的模組入口和相依關係分包。不要把所有 node_modules
        // 合併為共用 vendor，否則非編輯頁面也會預載編輯器。
        manualChunks: {
          'monaco-commands': ['monaco-editor/esm/vs/editor/browser/coreCommands.js'],
          'monaco-model': ['monaco-editor/esm/vs/editor/common/viewModel/viewModelImpl.js'],
          'monaco-view': ['monaco-editor/esm/vs/editor/browser/widget/codeEditor/codeEditorWidget.js'],
          'monaco-diff': ['monaco-editor/esm/vs/editor/browser/widget/diffEditor/diffEditorWidget.js'],
          'monaco-navigation': [
            'monaco-editor/esm/vs/editor/contrib/gotoSymbol/browser/goToCommands.js',
            'monaco-editor/esm/vs/editor/contrib/find/browser/findController.js',
            'monaco-editor/esm/vs/editor/contrib/folding/browser/folding.js',
          ],
          'monaco-suggest': [
            'monaco-editor/esm/vs/editor/contrib/suggest/browser/suggestController.js',
            'monaco-editor/esm/vs/editor/contrib/inlineCompletions/browser/inlineCompletions.contribution.js',
            'monaco-editor/esm/vs/editor/contrib/hover/browser/hoverContribution.js',
          ],
          'monaco-actions': ['monaco-editor/esm/vs/editor/editor.all.js'],
          'monaco-standalone': ['monaco-editor/esm/vs/editor/edcore.main.js'],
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

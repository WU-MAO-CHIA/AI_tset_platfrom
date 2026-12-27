import js from '@eslint/js'
import ts from '@typescript-eslint/eslint-plugin'
import parser from '@typescript-eslint/parser'
import vue from 'eslint-plugin-vue'

const files = ['**/*.{ts,tsx,vue}']

export default [
  { ignores: ['dist/**', 'playwright-report/**', 'test-results/**'] },
  js.configs.recommended,
  { ...ts.configs['flat/eslint-recommended'], files },
  ...vue.configs['flat/essential'],
  {
    files,
    languageOptions: { parserOptions: { parser } },
    plugins: { '@typescript-eslint': ts },
    rules: {
      'no-unused-vars': 'off',
      '@typescript-eslint/no-unused-vars': ['error', { argsIgnorePattern: '^_' }],
    },
  },
  { files: ['**/*.{ts,tsx}'], languageOptions: { parser } },
]

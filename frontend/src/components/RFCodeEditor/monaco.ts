/// <reference types="vite/client" />
// edcore 保留搜尋、摺疊、快捷鍵和 diff，略過 editor.main 的內建語言包。
import 'monaco-editor/esm/vs/editor/edcore.main.js'
import { editor, languages } from 'monaco-editor/esm/vs/editor/editor.api.js'
import EditorWorker from 'monaco-editor/esm/vs/editor/editor.worker?worker'

window.MonacoEnvironment ??= { getWorker: () => new EditorWorker() }

/** Register Robot Framework language with Monaco */
function registerRobotFrameworkLanguage() {
  if (languages.getLanguages().some(l => l.id === 'robotframework')) {
    return
  }

  languages.register({ id: 'robotframework' })

  languages.setMonarchTokensProvider('robotframework', {
    tokenizer: {
      root: [
        [/^\s*\*\*\*\s*(Settings|Variables|Test Cases|Keywords)\s*\*\*\*/i, 'keyword.section'],
        [/^\s*\[Documentation\]/i, 'keyword.documentation'],
        [/^\s*\[Tags\]/i, 'keyword.tags'],
        [/^\s*\[Setup\]|\[Teardown\]/i, 'keyword.setup'],
        [/^\s*Library\s+/i, 'keyword.library'],
        [/^\s*Resource\s+/i, 'keyword.resource'],
        [/^\s*Variables\s+/i, 'keyword.variables'],
        [/^\s*Test Setup|Test Teardown/i, 'keyword.hook'],
        [/^\s*Suite Setup|Suite Teardown/i, 'keyword.hook'],
        [/[$@&%]\{[^}]+\}/, 'variable'],
        [/#.*$/, 'comment'],
        [/https?:\/\/\S+/, 'string'],
        [/^[^\s#]+(?: [^\s]+)*(?=\s{2}|$)/, 'entity.name.testcase'],
        [/^\s+(?:IF|ELSE|END|FOR|WHILE|RETURN|TRY|EXCEPT|FINALLY|BREAK|CONTINUE)\b/, 'keyword.control'],
        [/\s{2,}[-+]?\d+(?:\.\d+)?(?=\s|$)/, 'number'],
      ],
    },
  })

  languages.setLanguageConfiguration('robotframework', {
    comments: { lineComment: '#' },
    brackets: [
      ['${', '}'],
      ['@{', '}'],
      ['&{', '}'],
      ['[', ']'],
      ['(', ')'],
    ],
    autoClosingPairs: [
      { open: '${', close: '}' },
      { open: '@{', close: '}' },
      { open: '&{', close: '}' },
      { open: '[', close: ']' },
      { open: '(', close: ')' },
      { open: '"', close: '"' },
      { open: "'", close: "'" },
    ],
    surroundingPairs: [
      { open: '${', close: '}' },
      { open: '@{', close: '}' },
      { open: '&{', close: '}' },
    ],
    folding: {
      markers: {
        start: /^\s*\*\*\*\s*(Settings|Variables|Test Cases|Keywords)\s*\*\*\*/i,
        end: /^\s*\*\*\*\s*(Settings|Variables|Test Cases|Keywords)\s*\*\*\*/i,
      },
    },
  })
}

registerRobotFrameworkLanguage()

export { editor }

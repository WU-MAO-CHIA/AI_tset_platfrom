export const languages = {
  register: vi.fn(),
  getLanguages: vi.fn(() => []),
  setMonarchTokensProvider: vi.fn(),
  setLanguageConfiguration: vi.fn(),
}

export const editor = {
  defineTheme: vi.fn(),
  createModel: vi.fn((value: string, language: string) => ({ value, language, dispose: vi.fn() })),
  createDiffEditor: vi.fn(() => {
    let models: unknown
    return {
      setModel: vi.fn(value => { models = value }),
      getModel: () => models,
      dispose: vi.fn(),
    }
  }),
  create: vi.fn(() => ({
    onDidChangeModelContent: vi.fn(),
    setValue: vi.fn(),
    getValue: vi.fn(() => '*** Test ***\nLog    Hello'),
    updateOptions: vi.fn(),
    focus: vi.fn(),
    dispose: vi.fn(),
  })),
}

export default {
  languages,
  editor,
}

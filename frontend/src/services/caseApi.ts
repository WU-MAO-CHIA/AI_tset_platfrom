import apiClient from './apiClient'

export interface TestCaseSummary {
  id: string
  case_number: string
  name: string
  system_category: string | null
  tags: string[]
  version: number
  created_by: string
  updated_at: string | null
  // 預設執行環境（spec 005）；null 表示原本的環境已被刪除、需要重新選擇
  runner_environment_id: string | null
}

export interface TestDataItem {
  id: string
  field_name: string
  rf_variable: string | null
  field_value: string | null
  description: string | null
  row_index: number | null
  source?: string
}

export interface TestCaseDetail extends TestCaseSummary {
  description: string | null
  precondition_steps: string | null
  main_steps: string
  modified_by: string | null
  created_at: string | null
  test_data: TestDataItem[]
}

export interface CreateCaseRequest {
  case_number?: string
  name: string
  main_steps: string
  description?: string
  precondition_steps?: string
  system_category?: string
  tags?: string[]
  runner_environment_id?: string | null
}

export interface UpdateCaseRequest {
  name?: string
  main_steps?: string
  description?: string
  precondition_steps?: string
  system_category?: string
  tags?: string[]
  runner_environment_id?: string | null
  test_data?: Array<{
    field_name: string
    rf_variable?: string | null
    field_value?: string | null
    description?: string | null
    row_index?: number
  }>
}

export interface AttachmentRecord {
  id: string
  attachment_type: string
  filename: string | null
  url: string | null
  file_path?: string | null
  download_url?: string | null
  file_size_bytes: number | null
  mime_type: string | null
}

export interface CaseListResponse {
  items: TestCaseSummary[]
  total: number
  page: number
  page_size: number
}

export interface AICompleteRequest {
  partial_steps: string
  llm_model?: string
  description?: string
}

export interface AICompleteResponse {
  completed_steps: string
  model_used: string
}

export interface PreviewRFRequest {
  main_steps: string
  llm_model?: string
  system_category?: string
  case_id?: string
}

export interface PreviewRFResponse {
  rf_code: string
}

export interface ChatResponse {
  assistant_message: string
  rf_code: string
}

export interface ChatPreviewRequest {
  message: string
  llm_model?: string
  rf_context_mode?: 'full' | 'summary' | 'none'
  history?: Array<{ role: string; content: string }>
  rf_code?: string | null
  catalog?: Array<Record<string, any>> | null
  system_category?: string
}

export interface ExploreElement {
  goal: string
  status: string
  note: string
  ref: string
  role: string
  name: string
  recommended: string
  xpath: string
  css: string
  xpath_unique: boolean
}

export interface ExploreSession {
  session_id: string
  case_id: string
  url: string
  status: string
  steps: number
  log: Array<{ step: number; action: string; narrative?: string }>
  catalog: ExploreElement[]
  note: string
}

export interface ExplorePageRequest {
  url: string
  goals: string[]
  variables?: string[]
  llm_model?: string
  max_steps?: number
}

export interface ChatMessage {
  role: 'user' | 'assistant' | 'system'
  type?: 'chat' | 'trial_run_result'  // Phase 27: Message type
  content: string
  created_at: string
}

export interface ChatHistoryResponse {
  messages: ChatMessage[]
}

export const caseApi = {
  createCase(data: CreateCaseRequest) {
    return apiClient.post<{ id: string; case_number: string; version: number; created_at: string }>('/cases', data)
  },

  listCases(params?: { system_category?: string; keyword?: string; page?: number; page_size?: number; sort_by?: string; order?: string }) {
    return apiClient.get<CaseListResponse>('/cases', { params })
  },

  getCase(id: string) {
    return apiClient.get<TestCaseDetail>(`/cases/${id}`)
  },

  updateCase(id: string, data: UpdateCaseRequest) {
    return apiClient.put<TestCaseDetail>(`/cases/${id}`, data)
  },

  deleteCase(id: string) {
    return apiClient.delete(`/cases/${id}`)
  },

  aiComplete(id: string, data: AICompleteRequest) {
    return apiClient.post<AICompleteResponse>(`/cases/${id}/ai-complete`, data)
  },

  aiCompletePreview(data: AICompleteRequest) {
    return apiClient.post<AICompleteResponse>('/cases/ai-complete', data)
  },

  previewRfCode(data: PreviewRFRequest) {
    return apiClient.post<PreviewRFResponse>('/cases/preview-rf', data)
  },

  uploadAttachment(id: string, file: File) {
    const form = new FormData()
    form.append('file', file)
    return apiClient.post(`/cases/${id}/attachments`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  uploadAttachmentUrl(id: string, url: string) {
    return apiClient.post(`/cases/${id}/attachments`, null, { params: { url } })
  },

  listAttachments(id: string) {
    return apiClient.get<{ items: AttachmentRecord[] }>(`/cases/${id}/attachments`)
  },

  deleteAttachment(id: string, attachmentId: string) {
    return apiClient.delete(`/cases/${id}/attachments/${attachmentId}`)
  },

  // environmentId：這次改用的執行環境（須與案例預設環境同類型），未指定時用案例的預設環境
  trialRun(id: string, environmentId?: string | null) {
    return apiClient.post<{ execution_id: string; stream_url: string }>(
      `/cases/${id}/trial-run`,
      environmentId ? { environment_id: environmentId } : undefined,
    )
  },

  // Phase 27: Trial run with RF code from preview area
  runTrialFromCode(id: string, rfCode: string, caseName?: string, environmentId?: string | null) {
    return apiClient.post<{ execution_id: string; stream_url: string }>(`/cases/${id}/trial-run`, {
      rf_code: rfCode,
      case_name: caseName || undefined,
      environment_id: environmentId || undefined,
    })
  },

  getExecutionHistory(id: string, params?: { page?: number; page_size?: number }) {
    return apiClient.get(`/cases/${id}/execution-history`, { params })
  },

  importTestData(id: string, file: File) {
    const form = new FormData()
    form.append('file', file)
    return apiClient.post(`/cases/${id}/import-test-data`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  confirmImportTestData(id: string, importToken: string) {
    return apiClient.post(`/cases/${id}/import-test-data/confirm`, { import_token: importToken })
  },

  chatWithAI(caseId: string, message: string, model: string, rfContextMode: 'full' | 'summary' | 'none' = 'full', catalog?: Array<Record<string, any>>) {
    return apiClient.post<ChatResponse>(`/cases/${caseId}/chat`, { message, llm_model: model, rf_context_mode: rfContextMode, catalog: catalog ?? null })
  },

  // Stateless chat for the case-creation page (no caseId, nothing persisted)
  chatPreview(data: ChatPreviewRequest) {
    return apiClient.post<ChatResponse>('/cases/chat-preview', data)
  },

  getChatHistory(caseId: string) {
    return apiClient.get<ChatHistoryResponse>(`/cases/${caseId}/chat-history`)
  },

  saveRobotScript(caseId: string, rfCode: string) {
    return apiClient.put<{ case_number: string; file_path: string }>(`/cases/${caseId}/robot-script`, { rf_code: rfCode })
  },

  uploadRobotScript(caseId: string, file: File) {
    const form = new FormData()
    form.append('file', file)
    return apiClient.post<{ rf_code: string; case_number: string; file_path: string; size_bytes: number; encoding: string }>(`/cases/${caseId}/robot-script/upload`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  getRobotScript(caseId: string) {
    return apiClient.get<{ rf_code: string; case_number: string }>(`/cases/${caseId}/robot-script`)
  },

  // Autonomous page exploration (AI drives headless Chromium)
  explorePage(caseId: string, data: ExplorePageRequest) {
    return apiClient.post<{ session_id: string; status_url: string }>(`/cases/${caseId}/explore-page`, data)
  },

  getExploreSession(caseId: string, sessionId: string) {
    return apiClient.get<ExploreSession>(`/cases/${caseId}/explore-sessions/${sessionId}`)
  },

  listCategories() {
    return apiClient.get<{ items: string[] }>('/cases/categories')
  },
}

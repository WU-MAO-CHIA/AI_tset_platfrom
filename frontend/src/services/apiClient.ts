import axios, { type AxiosError } from 'axios'
import { RENEWED_TOKEN_HEADER, clearSession, loginPath, storeRenewedToken } from './session'

interface ApiErrorPayload {
  detail?: string | { message?: string } | { msg?: string }[]
  message?: string
}

const apiClient = axios.create({
  baseURL: '/api/v1',
  headers: {
    'Content-Type': 'application/json',
  },
  timeout: 30000,
  withCredentials: true,
})

apiClient.interceptors.request.use((config) => {
  const token = localStorage.getItem('access_token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

let _redirectingToLogin = false

apiClient.interceptors.response.use(
  (response) => {
    storeRenewedToken(response.headers[RENEWED_TOKEN_HEADER])
    return response
  },
  (error: AxiosError<ApiErrorPayload>) => {
    if (error.response?.status === 401) {
      if (!_redirectingToLogin) {
        _redirectingToLogin = true
        clearSession()
        window.location.href = loginPath(window.location.pathname)
        // reset flag after navigation (2s buffer)
        setTimeout(() => { _redirectingToLogin = false }, 2000)
      }
      return Promise.reject(new Error('Unauthorized'))
    }
    const data = error.response?.data
    const detail = data?.detail
    const message = Array.isArray(detail)
      ? detail.find((item) => typeof item?.msg === 'string')?.msg?.replace(/^Value error, /, '')
      : typeof detail === 'string' ? detail : detail?.message
    // 保留結構化錯誤，例如刪除案例時需要列出仍在引用它的清單。
    return Promise.reject(Object.assign(new Error(message ?? data?.message ?? error.message), { detail }))
  }
)

export default apiClient

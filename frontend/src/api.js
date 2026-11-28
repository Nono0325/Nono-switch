// ============================================================================
//  Rack Master v2.0 - 統一前端 API 客戶端 (自動攜帶 Cookie / Bearer 與 401 攔截)
// ============================================================================

let authToken = localStorage.getItem('rm_token') || ''
let onUnauthorizedCallback = null

export function setAuthToken(tok) {
  authToken = tok || ''
  if (authToken) {
    localStorage.setItem('rm_token', authToken)
  } else {
    localStorage.removeItem('rm_token')
  }
}

export function getAuthToken() {
  return authToken
}

export function onUnauthorized(cb) {
  onUnauthorizedCallback = cb
}

export async function apiFetch(url, options = {}) {
  const headers = { ...(options.headers || {}) }
  if (options.body && typeof options.body === 'object' && !(options.body instanceof FormData)) {
    headers['Content-Type'] = 'application/json'
    options.body = JSON.stringify(options.body)
  }
  if (authToken) {
    headers['Authorization'] = `Bearer ${authToken}`
  }
  const resp = await fetch(url, {
    credentials: 'include',
    ...options,
    headers
  })
  if (resp.status === 401 && !url.includes('/api/auth/login')) {
    if (onUnauthorizedCallback) onUnauthorizedCallback()
    const errData = await resp.json().catch(() => ({}))
    throw new Error(errData.detail || '請先登入系統')
  }
  const contentType = resp.headers.get('content-type') || ''
  const data = contentType.includes('application/json')
    ? await resp.json()
    : await resp.text()
  if (!resp.ok) {
    throw new Error((data && data.detail) || `請求失敗 (${resp.status})`)
  }
  return data
}

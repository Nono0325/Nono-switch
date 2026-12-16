// ============================================================================
//  Rack Master v4.0 - 極速統一前端 API 客戶端
//  功能：自動攜帶 Cookie / Bearer、401 攔截、GET 並發去重與短效微快取 (變更時自動失效)
// ============================================================================

let authToken = localStorage.getItem('rm_token') || ''
let onUnauthorizedCallback = null

const GET_CACHE_TTL_MS = 2500
const getCache = new Map()
const inFlight = new Map()

export function clearApiCache() {
  getCache.clear()
}

export function setAuthToken(tok) {
  authToken = tok || ''
  getCache.clear()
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
  const method = String(options.method || 'GET').toUpperCase()
  const isCacheableGet =
    method === 'GET' &&
    !options.noCache &&
    !url.includes('refresh=true') &&
    !url.includes('/api/system/logs')

  if (method !== 'GET') {
    getCache.clear()
  }

  if (isCacheableGet) {
    const hit = getCache.get(url)
    if (hit && Date.now() - hit.ts < GET_CACHE_TTL_MS) {
      return hit.data
    }
    if (inFlight.has(url)) {
      return inFlight.get(url)
    }
  }

  const headers = { ...(options.headers || {}) }
  const fetchOpts = { ...options }
  if (fetchOpts.body && typeof fetchOpts.body === 'object' && !(fetchOpts.body instanceof FormData)) {
    headers['Content-Type'] = 'application/json'
    fetchOpts.body = JSON.stringify(fetchOpts.body)
  } else if (typeof fetchOpts.body === 'string' && !headers['Content-Type'] && !headers['content-type']) {
    const trimmed = fetchOpts.body.trim()
    if (trimmed.startsWith('{') || trimmed.startsWith('[')) {
      headers['Content-Type'] = 'application/json'
    }
  }
  if (authToken) {
    headers['Authorization'] = `Bearer ${authToken}`
  }

  const run = (async () => {
    const resp = await fetch(url, {
      credentials: 'include',
      ...fetchOpts,
      headers
    })
    if (resp.status === 401 && !url.includes('/api/auth/login')) {
      getCache.clear()
      if (onUnauthorizedCallback) onUnauthorizedCallback()
      const errData = await resp.json().catch(() => ({}))
      throw new Error(errData.detail || '請先登入系統')
    }
    const contentType = resp.headers.get('content-type') || ''
    const data = contentType.includes('application/json')
      ? await resp.json()
      : await resp.text()
    if (!resp.ok) {
      let errMsg = `請求失敗 (${resp.status})`
      if (data && data.detail) {
        if (typeof data.detail === 'string') {
          errMsg = data.detail
        } else if (Array.isArray(data.detail)) {
          errMsg = data.detail.map((d) => (typeof d === 'string' ? d : (d?.msg || JSON.stringify(d)))).join('；')
        } else if (typeof data.detail === 'object') {
          errMsg = data.detail.message || JSON.stringify(data.detail)
        }
      }
      throw new Error(errMsg)
    }
    if (isCacheableGet) {
      getCache.set(url, { ts: Date.now(), data })
    }
    return data
  })()

  if (isCacheableGet) {
    inFlight.set(url, run)
    try {
      return await run
    } finally {
      inFlight.delete(url)
    }
  }
  return run
}

// Rack Master v4.0 PWA Service Worker (App Shell Offline Cache + Network-First API)
const CACHE_NAME = 'rack-master-v4.0.0'
const APP_SHELL = ['/', '/index.html', '/manifest.json']

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(APP_SHELL)).catch(() => {})
  )
  self.skipWaiting()
})

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  )
  self.clients.claim()
})

self.addEventListener('fetch', (event) => {
  const req = event.request
  if (req.method !== 'GET') return
  const url = new URL(req.url)
  if (url.origin !== self.location.origin) return

  // Network-only for live API, WebSocket, and same-origin embedded proxies
  if (url.pathname.startsWith('/api/') || url.pathname.startsWith('/ws/') || url.pathname.startsWith('/embed/')) {
    return
  }

  // Cache-first for content-hashed static Vite chunks (/assets/*)
  if (url.pathname.startsWith('/assets/')) {
    event.respondWith(
      caches.match(req).then((cached) => {
        if (cached) return cached
        return fetch(req).then((resp) => {
          if (resp && resp.status === 200) {
            const copy = resp.clone()
            caches.open(CACHE_NAME).then((c) => c.put(req, copy)).catch(() => {})
          }
          return resp
        })
      })
    )
    return
  }

  // Network-first with offline fallback for HTML navigation
  event.respondWith(
    fetch(req)
      .then((resp) => {
        if (resp && resp.status === 200 && url.pathname === '/') {
          const copy = resp.clone()
          caches.open(CACHE_NAME).then((c) => c.put(req, copy)).catch(() => {})
        }
        return resp
      })
      .catch(() => caches.match(req).then((c) => c || caches.match('/index.html')))
  )
})

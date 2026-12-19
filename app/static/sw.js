/* iTEST Progressive Web App Service Worker (Caching + Web Push Notifications) */
const CACHE_NAME = 'itest-pwa-v7';
const SHELL_ASSETS = [
  '/static/css/tokens.css?v=3.3',
  '/static/css/app.css?v=3.3',
  '/static/css/landing.css?v=3.3',
  '/static/css/landing-v3.css?v=3.5',
  '/static/css/omr-runtime.css?v=3.7',
  '/static/js/omr-content.js?v=1',
  '/static/brand/itest-2-tick-color.svg',
  '/static/brand/itest-2-tick-reverse.svg',
  '/static/brand/itest-pwa-192.png'
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then((cache) => cache.addAll(SHELL_ASSETS).catch(() => {}))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith('/api/') || url.pathname.startsWith('/auth/')) return;

  // Cache-first for static brand/font/CSS assets
  if (url.pathname.startsWith('/static/')) {
    event.respondWith(
      caches.match(req).then((cached) => {
        if (cached) return cached;
        return fetch(req).then((res) => {
          if (res && res.status === 200) {
            const copy = res.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(req, copy));
          }
          return res;
        }).catch(() => cached);
      })
    );
    return;
  }

  // Network-first for HTML pages
  if (req.headers.get('accept') && req.headers.get('accept').includes('text/html')) {
    event.respondWith(
      fetch(req).catch(() => caches.match(req))
    );
  }
});

// Web Push Notification handler (Android Chrome + iOS Safari 16.4+ installed PWA)
self.addEventListener('push', (event) => {
  let payload = {
    title: 'iTEST',
    body: 'Time to practise your weak topics.',
    url: '/dashboard',
    tag: 'itest-notice'
  };
  if (event.data) {
    try {
      const parsed = event.data.json();
      payload = Object.assign(payload, parsed);
    } catch (_) {
      payload.body = event.data.text();
    }
  }
  event.waitUntil(
    self.registration.showNotification(payload.title || 'iTEST', {
      body: payload.body || '',
      icon: '/static/brand/itest-pwa-192.png',
      badge: '/static/brand/itest-2-tick-favicon-32.png',
      tag: payload.tag || 'itest-notice',
      data: { url: payload.url || '/dashboard' },
      vibrate: [120, 60, 120]
    })
  );
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const targetUrl = (event.notification.data && event.notification.data.url) || '/dashboard';
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((clientList) => {
      for (const client of clientList) {
        if (client.url.includes(self.location.origin) && 'focus' in client) {
          client.navigate(targetUrl);
          return client.focus();
        }
      }
      if (self.clients.openWindow) {
        return self.clients.openWindow(targetUrl);
      }
    })
  );
});

/* EdgeMind Dashboard Offline Service Worker
 *
 * Security & Caching Boundaries:
 * - Caches ONLY same-origin essential static application shell & hashed frontend assets.
 * - NEVER caches API requests (/api/, /health), auth headers, SSE streams, or private code.
 * - Ignores non-GET requests and Vite dev-server HMR/source endpoints.
 * - Deletes obsolete caches on activation via SW_CACHE_VERSION.
 */

const SW_CACHE_VERSION = 'edgemind-static-v1';
const APP_SHELL_ASSETS = ['/', '/index.html'];

const EXCLUDED_PATH_PREFIXES = [
  '/api/',
  '/health',
  '/docs',
  '/openapi.json',
  '/@vite/',
  '/@fs/',
  '/@id/',
  '/@react-refresh',
  '/node_modules/',
  '/src/',
];

function isSensitiveOrDevRequest(request, url) {
  if (!request || request.method !== 'GET') return true;
  if (url.origin !== self.location.origin) return true;
  if (request.headers && request.headers.has('authorization')) return true;

  const accept = request.headers ? (request.headers.get('accept') || '') : '';
  if (accept.includes('text/event-stream')) return true;

  const pathname = url.pathname || '';
  if (EXCLUDED_PATH_PREFIXES.some((prefix) => pathname.startsWith(prefix))) {
    return true;
  }
  return false;
}

function isStaticAssetPath(pathname) {
  return (
    pathname.startsWith('/assets/') ||
    /\.(?:js|css|woff2?|svg|png|jpg|jpeg|webp|wasm)$/i.test(pathname)
  );
}

function buildOfflineFallbackResponse() {
  const html = `<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>EdgeMind — Offline</title>
    <style>
      body { font-family: system-ui, -apple-system, sans-serif; background: #09090b; color: #f4f4f5; margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center; padding: 24px; }
      .card { max-width: 440px; border: 1px solid #27272a; background: #111114; border-radius: 10px; padding: 20px; }
      h1 { font-size: 16px; margin: 0 0 8px; }
      p { font-size: 13px; color: #a1a1aa; line-height: 1.5; margin: 0 0 14px; }
      button { background: #0284c7; color: #fff; border: 0; border-radius: 6px; padding: 8px 14px; font-size: 12px; font-weight: 600; cursor: pointer; }
    </style>
  </head>
  <body>
    <div class="card">
      <h1>EdgeMind Local Dashboard Offline</h1>
      <p>The local Vite server is unreachable and the application shell has not yet finished caching. Start EdgeMind via <code>scripts/start_edgemind_dashboard.ps1</code> or click Retry.</p>
      <button type="button" onclick="window.location.reload()">Retry Connection</button>
    </div>
  </body>
</html>`;
  return new Response(html, {
    status: 200,
    headers: { 'Content-Type': 'text/html; charset=utf-8' },
  });
}

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(SW_CACHE_VERSION).then(async (cache) => {
      await Promise.allSettled(
        APP_SHELL_ASSETS.map(async (asset) => {
          try {
            const req = new Request(asset, { cache: 'reload' });
            const res = await fetch(req);
            if (res && res.ok && res.type === 'basic') {
              await cache.put(asset, res.clone());
            }
          } catch {
            // Ignore pre-cache error if offline during initial registration
          }
        })
      );
    }).then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((cacheNames) =>
        Promise.all(
          cacheNames.map((name) => {
            if (name !== SW_CACHE_VERSION && name.startsWith('edgemind-')) {
              return caches.delete(name);
            }
            return Promise.resolve(false);
          })
        )
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener('message', (event) => {
  if (event.data && event.data.type === 'SKIP_WAITING') {
    self.skipWaiting();
  }
});

self.addEventListener('fetch', (event) => {
  const { request } = event;
  let url;
  try {
    url = new URL(request.url);
  } catch {
    return;
  }

  if (isSensitiveOrDevRequest(request, url)) {
    return;
  }

  // Navigation requests: Network-first with cached app-shell / offline fallback
  if (request.mode === 'navigate') {
    event.respondWith(
      (async () => {
        const cache = await caches.open(SW_CACHE_VERSION);
        try {
          const networkResp = await fetch(request);
          if (networkResp && networkResp.ok && networkResp.type === 'basic') {
            cache.put('/index.html', networkResp.clone()).catch(() => {});
          }
          return networkResp;
        } catch {
          const cachedIndex =
            (await cache.match('/index.html', { ignoreSearch: true })) ||
            (await cache.match('/', { ignoreSearch: true }));
          if (cachedIndex) {
            return cachedIndex;
          }
          return buildOfflineFallbackResponse();
        }
      })()
    );
    return;
  }

  // Static bundled assets: Cache-first for /assets/, Stale-While-Revalidate for public static files
  if (isStaticAssetPath(url.pathname)) {
    event.respondWith(
      (async () => {
        const cache = await caches.open(SW_CACHE_VERSION);
        const cached = await cache.match(request);
        if (cached) {
          if (!url.pathname.startsWith('/assets/')) {
            fetch(request)
              .then((fresh) => {
                if (fresh && fresh.ok && fresh.type === 'basic') {
                  cache.put(request, fresh.clone()).catch(() => {});
                }
              })
              .catch(() => {});
          }
          return cached;
        }

        const networkResp = await fetch(request);
        if (networkResp && networkResp.ok && networkResp.type === 'basic') {
          cache.put(request, networkResp.clone()).catch(() => {});
        }
        return networkResp;
      })()
    );
  }
});

export const SW_CACHE_VERSION = 'edgemind-static-v1';

const EXCLUDED_CACHE_PREFIXES = [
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

export function isServiceWorkerSupported(): boolean {
  return (
    typeof window !== 'undefined' &&
    typeof navigator !== 'undefined' &&
    'serviceWorker' in navigator &&
    typeof navigator.serviceWorker?.register === 'function'
  );
}

/**
 * Determine whether a URL path should NEVER be cached by the offline Service Worker.
 */
export function isSensitiveOrNonCacheablePath(pathname: string): boolean {
  return EXCLUDED_CACHE_PREFIXES.some((prefix) => pathname.startsWith(prefix));
}

/**
 * Determine whether a same-origin URL points to a static asset safe for offline caching.
 */
export function isCacheableStaticAssetUrl(
  rawUrl: string,
  currentOrigin: string
): boolean {
  try {
    const parsed = new URL(rawUrl, currentOrigin);
    if (parsed.origin !== currentOrigin) return false;
    if (isSensitiveOrNonCacheablePath(parsed.pathname)) return false;
    return (
      parsed.pathname === '/' ||
      parsed.pathname === '/index.html' ||
      parsed.pathname.startsWith('/assets/') ||
      /\.(?:js|css|woff2?|svg|png|jpg|jpeg|webp|wasm)$/i.test(parsed.pathname)
    );
  } catch {
    return false;
  }
}

export interface ServiceWorkerRegistrationOutcome {
  registered: boolean;
  reason?: string;
}

/**
 * Register the offline static-asset service worker in production builds, and unregister
 * stale workers during Vite dev mode so HMR source modules never serve stale caches.
 */
export async function syncServiceWorkerLifecycle(
  isProd: boolean = Boolean(import.meta.env?.PROD)
): Promise<ServiceWorkerRegistrationOutcome> {
  if (!isServiceWorkerSupported()) {
    return { registered: false, reason: 'Service Worker API unavailable' };
  }

  try {
    if (!isProd) {
      if (typeof navigator.serviceWorker.getRegistrations === 'function') {
        const regs = await navigator.serviceWorker.getRegistrations();
        await Promise.all(
          regs
            .filter((r) => r.active?.scriptURL?.endsWith('/sw.js'))
            .map((r) => r.unregister())
        );
      }
      return { registered: false, reason: 'Skipped Service Worker in development mode' };
    }

    const registration = await navigator.serviceWorker.register('/sw.js', { scope: '/' });

    registration.addEventListener?.('updatefound', () => {
      const installing = registration.installing;
      if (!installing) return;
      installing.addEventListener?.('statechange', () => {
        if (installing.state === 'installed' && navigator.serviceWorker.controller) {
          installing.postMessage?.({ type: 'SKIP_WAITING' });
        }
      });
    });

    return { registered: true };
  } catch (err: unknown) {
    console.warn('[EdgeMind] Service worker setup failed cleanly:', err);
    return {
      registered: false,
      reason: err instanceof Error ? err.message : String(err),
    };
  }
}

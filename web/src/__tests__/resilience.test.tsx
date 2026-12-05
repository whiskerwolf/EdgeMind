import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes, Link } from 'react-router-dom';
import { ApiClient, apiClient, isIdempotentHttpMethod } from '../api/client';
import { App } from '../App';
import { RouteErrorBoundary } from '../components/ui/DashboardErrorBoundary';
import { useHealth } from '../hooks/useHealth';
import {
  isCacheableStaticAssetUrl,
  isSensitiveOrNonCacheablePath,
  SW_CACHE_VERSION,
  syncServiceWorkerLifecycle,
} from '../utils/serviceWorker';

function setNavigatorOnline(value: boolean) {
  Object.defineProperty(window.navigator, 'onLine', {
    configurable: true,
    get: () => value,
  });
}

describe('Dashboard Offline & Poor-Network Resilience', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
    window.history.replaceState({}, '', '/');
    setNavigatorOnline(true);
    apiClient.setBaseUrl('http://127.0.0.1:8000');
  });

  afterEach(() => {
    setNavigatorOnline(true);
    window.localStorage.clear();
    window.history.replaceState({}, '', '/');
    vi.restoreAllMocks();
  });

  it('normalizes API timeouts to HTTP 408 TimeoutError', async () => {
    vi.useFakeTimers();
    const client = new ApiClient('http://127.0.0.1:8000', 500);

    globalThis.fetch = vi.fn().mockImplementation((_url, init?: RequestInit) => {
      return new Promise((_resolve, reject) => {
        init?.signal?.addEventListener(
          'abort',
          () => {
            const err = new Error('Aborted');
            err.name = 'AbortError';
            reject(err);
          },
          { once: true }
        );
      });
    });

    const promise = client.getHealth(undefined, 250);
    const assertion = expect(promise).rejects.toMatchObject({
      error: 'TimeoutError',
      status_code: 408,
    });
    await vi.advanceTimersByTimeAsync(300);
    await assertion;
    vi.useRealTimers();
  });

  it('retries only idempotent GET requests up to bounded limit and never retries POST/DELETE', async () => {
    const client = new ApiClient('http://127.0.0.1:8000', 3000);
    expect(isIdempotentHttpMethod('GET')).toBe(true);
    expect(isIdempotentHttpMethod('HEAD')).toBe(true);
    expect(isIdempotentHttpMethod('POST')).toBe(false);
    expect(isIdempotentHttpMethod('DELETE')).toBe(false);

    // 1. Transient failure followed by recovery on bounded GET retry
    const getFetch = vi
      .fn()
      .mockRejectedValueOnce(new Error('Temporary socket reset'))
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        headers: { get: (h: string) => (h === 'content-type' ? 'application/json' : null) },
        json: async () => ({ status: 'healthy', service: 'EdgeMind' }),
      });
    globalThis.fetch = getFetch;

    const health = await client.request<{ status: string }>('/health', {
      method: 'GET',
      retries: 2,
      retryDelayMs: 50,
    });
    expect(health.status).toBe('healthy');
    expect(getFetch).toHaveBeenCalledTimes(2);

    // 2. Hard cap enforced even if large retries count is passed, stopping on 404 non-retryable error
    const nonRetryableFetch = vi.fn().mockResolvedValue({
      ok: false,
      status: 404,
      statusText: 'Not Found',
      headers: { get: () => 'application/json' },
      json: async () => ({ detail: 'Missing resource' }),
    });
    globalThis.fetch = nonRetryableFetch;

    await expect(
      client.request('/api/v1/reports/missing', { method: 'GET', retries: 3, retryDelayMs: 50 })
    ).rejects.toMatchObject({ status_code: 404 });
    expect(nonRetryableFetch).toHaveBeenCalledTimes(1);

    // 3. Non-idempotent POST never retries even if retries > 0 is passed
    const postFetch = vi.fn().mockRejectedValue(new Error('Connection dropped'));
    globalThis.fetch = postFetch;

    await expect(
      client.request('/api/v1/analyze', {
        method: 'POST',
        body: JSON.stringify({ code: 'x = 1' }),
        retries: 3,
        retryDelayMs: 50,
      })
    ).rejects.toMatchObject({ error: 'NetworkError', status_code: 0 });
    expect(postFetch).toHaveBeenCalledTimes(1);
  });

  it('renders full shell and navigation cleanly when backend and internet are offline', async () => {
    setNavigatorOnline(false);

    vi.spyOn(apiClient, 'getHealth').mockRejectedValue({
      error: 'NetworkError',
      detail: 'Connection refused',
      status_code: 0,
      request_id: null,
    });

    render(<App />);

    expect(await screen.findByText('Backend Offline')).toBeTruthy();
    expect(screen.getByText('Backend Disconnected (Internet Offline)')).toBeTruthy();
    expect(screen.getByText('Network: Offline')).toBeTruthy();

    // Sidebar navigation works offline cleanly without backend connectivity
    fireEvent.click(screen.getByRole('link', { name: /Settings/i }));
    expect(await screen.findByRole('heading', { name: 'Settings', level: 1 })).toBeTruthy();
    fireEvent.click(screen.getByRole('link', { name: /Workspace/i }));
    expect(await screen.findByRole('heading', { name: 'Workspace', level: 1 })).toBeTruthy();
  });

  it('recovers automatically when browser connectivity is restored (online event)', async () => {
    const getHealthSpy = vi
      .spyOn(apiClient, 'getHealth')
      .mockRejectedValueOnce({
        error: 'NetworkError',
        detail: 'Offline',
        status_code: 0,
        request_id: null,
      })
      .mockResolvedValue({
        status: 'healthy',
        service: 'EdgeMind',
      });

    const { result } = renderHook(() => useHealth({ enabled: true, pollingIntervalMs: 60000 }));

    await waitFor(() => {
      expect(result.current.status).toBe('disconnected');
    });

    await act(async () => {
      setNavigatorOnline(true);
      window.dispatchEvent(new Event('online'));
    });

    await waitFor(() => {
      expect(result.current.status).toBe('connected');
    });
    expect(getHealthSpy).toHaveBeenCalledTimes(2);
  });

  it('isolates route render errors inside RouteErrorBoundary and recovers on navigation', () => {
    const consoleSpy = vi.spyOn(console, 'error').mockImplementation(() => {});

    const CrashingView = () => {
      throw new Error('Route panel failure');
    };

    const Harness = () => (
      <div>
        <nav>
          <Link to="/safe">Go Safe</Link>
        </nav>
        <Routes>
          <Route
            path="/"
            element={
              <RouteErrorBoundary resetKey="crash">
                <CrashingView />
              </RouteErrorBoundary>
            }
          />
          <Route
            path="/safe"
            element={
              <RouteErrorBoundary resetKey="safe">
                <div>Safe Destination Ready</div>
              </RouteErrorBoundary>
            }
          />
        </Routes>
      </div>
    );

    render(
      <MemoryRouter initialEntries={['/']}>
        <Harness />
      </MemoryRouter>
    );

    expect(screen.getByText('Unable to render this view')).toBeTruthy();
    expect(screen.getByText('Route panel failure')).toBeTruthy();
    fireEvent.click(screen.getByText('Go Safe'));
    expect(screen.getByText('Safe Destination Ready')).toBeTruthy();
    expect(consoleSpy).toHaveBeenCalled();
  });

  it('enforces local-first asset rules and service worker registration lifecycle safely', async () => {
    const origin = 'http://127.0.0.1:5173';
    expect(SW_CACHE_VERSION).toBe('edgemind-static-v1');
    expect(isSensitiveOrNonCacheablePath('/api/v1/analyze')).toBe(true);
    expect(isSensitiveOrNonCacheablePath('/api/v1/auth/login')).toBe(true);
    expect(isSensitiveOrNonCacheablePath('/health')).toBe(true);
    expect(isSensitiveOrNonCacheablePath('/src/main.tsx')).toBe(true);
    expect(isCacheableStaticAssetUrl('/assets/index-123.js', origin)).toBe(true);
    expect(isCacheableStaticAssetUrl('/index.html', origin)).toBe(true);
    expect(isCacheableStaticAssetUrl('/api/v1/reports', origin)).toBe(false);
    expect(isCacheableStaticAssetUrl('https://cdn.example.com/app.js', origin)).toBe(false);

    // Development mode skips service worker registration and cleans stale workers
    const devOutcome = await syncServiceWorkerLifecycle(false);
    expect(devOutcome.registered).toBe(false);

    // Production mode handles Service Worker registration cleanly and posts SKIP_WAITING on updates
    const postMessageSpy = vi.fn();
    const callbacks: { stateChange: (() => void) | null; updateFound: (() => void) | null } = {
      stateChange: null,
      updateFound: null,
    };

    const fakeInstalling = {
      state: 'installed',
      postMessage: postMessageSpy,
      addEventListener: vi.fn((evt: string, cb: () => void) => {
        if (evt === 'statechange') callbacks.stateChange = cb;
      }),
    };
    const fakeRegistration = {
      installing: fakeInstalling,
      addEventListener: vi.fn((evt: string, cb: () => void) => {
        if (evt === 'updatefound') callbacks.updateFound = cb;
      }),
    };
    const registerSpy = vi.fn().mockResolvedValue(fakeRegistration);

    Object.defineProperty(window.navigator, 'serviceWorker', {
      configurable: true,
      value: {
        register: registerSpy,
        controller: { scriptURL: `${origin}/sw.js` },
        getRegistrations: vi.fn().mockResolvedValue([]),
      },
    });

    const prodOutcome = await syncServiceWorkerLifecycle(true);
    expect(prodOutcome.registered).toBe(true);
    expect(registerSpy).toHaveBeenCalledWith('/sw.js', { scope: '/' });

    callbacks.updateFound?.();
    callbacks.stateChange?.();
    expect(postMessageSpy).toHaveBeenCalledWith({ type: 'SKIP_WAITING' });
  });
});

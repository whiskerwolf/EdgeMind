import { useEffect, useState } from 'react';

export interface NetworkStatusState {
  isBrowserOnline: boolean;
  lastChangedAt: Date | null;
}

/**
 * Safely read browser navigator.onLine without throwing in SSR or sandboxed runtimes.
 */
export function getBrowserOnlineStatus(): boolean {
  if (typeof navigator === 'undefined' || typeof navigator.onLine !== 'boolean') {
    return true;
  }
  return navigator.onLine;
}

/**
 * Subscribe to browser online/offline transitions without blocking local loopback traffic.
 */
export function useNetworkStatus(): NetworkStatusState {
  const [state, setState] = useState<NetworkStatusState>(() => ({
    isBrowserOnline: getBrowserOnlineStatus(),
    lastChangedAt: null,
  }));

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.addEventListener !== 'function') {
      return;
    }

    const handleOnline = () => {
      setState({ isBrowserOnline: true, lastChangedAt: new Date() });
    };
    const handleOffline = () => {
      setState({ isBrowserOnline: false, lastChangedAt: new Date() });
    };

    window.addEventListener('online', handleOnline);
    window.addEventListener('offline', handleOffline);

    return () => {
      window.removeEventListener('online', handleOnline);
      window.removeEventListener('offline', handleOffline);
    };
  }, []);

  return state;
}

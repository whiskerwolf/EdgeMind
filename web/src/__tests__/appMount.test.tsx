import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { App } from '../App';
import { DashboardErrorBoundary } from '../components/ui/DashboardErrorBoundary';
import { loadStoredSettings } from '../utils/settingsConfig';

describe('App root mount and error boundary resilience', () => {
  afterEach(() => {
    window.history.replaceState({}, '', '/');
    window.localStorage.clear();
    vi.restoreAllMocks();
  });

  it('mounts App directly without nested Router crashes and renders Overview route', () => {
    window.history.replaceState({}, '', '/');
    render(<App />);
    expect(screen.getByRole('heading', { name: 'Overview', level: 2 })).toBeTruthy();
  });

  it('mounts directly on /workspace and survives restricted localStorage access', () => {
    window.history.replaceState({}, '', '/workspace');
    render(<App />);
    expect(screen.getByRole('heading', { name: 'Workspace', level: 1 })).toBeTruthy();

    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new DOMException('Blocked storage', 'SecurityError');
    });
    expect(() => loadStoredSettings()).not.toThrow();
  });

  it('displays explicit diagnostic fallback in DashboardErrorBoundary on uncaught render failure', () => {
    const consoleSpy = vi.spyOn(console, 'error').mockImplementation(() => { });
    const BrokenChild = () => {
      throw new Error('Simulated crash');
    };

    render(
      <DashboardErrorBoundary>
        <BrokenChild />
      </DashboardErrorBoundary>
    );

    expect(screen.getByText('EdgeMind Dashboard failed to render')).toBeTruthy();
    expect(screen.getByText('Simulated crash')).toBeTruthy();
    expect(consoleSpy).toHaveBeenCalled();
  });
});

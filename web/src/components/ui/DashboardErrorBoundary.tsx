import React from 'react';

interface DashboardErrorBoundaryState {
  error: Error | null;
}

/**
 * Last-resort fallback UI for uncaught React render exceptions during startup or navigation.
 * Logs errors to the console so underlying faults remain visible during development.
 */
export class DashboardErrorBoundary extends React.Component<
  { children: React.ReactNode },
  DashboardErrorBoundaryState
> {
  state: DashboardErrorBoundaryState = { error: null };

  static getDerivedStateFromError(error: Error): DashboardErrorBoundaryState {
    return { error };
  }

  componentDidCatch(error: Error, errorInfo: React.ErrorInfo): void {
    console.error('[EdgeMind Dashboard] Uncaught render error:', error, errorInfo);
  }

  render(): React.ReactNode {
    if (this.state.error) {
      return (
        <div className="min-h-screen bg-em-canvas text-em-text-primary flex items-center justify-center p-6">
          <div className="max-w-md w-full rounded-lg border border-em-border-default bg-em-card p-5 space-y-3">
            <h1 className="text-base font-semibold text-em-text-primary">
              EdgeMind Dashboard failed to render
            </h1>
            <p className="text-xs text-em-text-secondary">
              An unexpected runtime error occurred while mounting the interface.
            </p>
            <pre className="text-[11px] font-mono bg-em-workspace border border-em-border-hairline rounded p-2.5 overflow-x-auto text-em-status-error whitespace-pre-wrap break-words">
              {this.state.error.message || String(this.state.error)}
            </pre>
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="px-3 py-1.5 rounded-md text-xs font-medium bg-em-accent-primary text-white hover:bg-em-accent-hover"
            >
              Reload Dashboard
            </button>
          </div>
        </div>
      );
    }

    return this.props.children;
  }
}

export interface RouteErrorBoundaryProps {
  children: React.ReactNode;
  resetKey?: string;
}

/**
 * Route-scoped Error Boundary so a view-level runtime error never blanks out the
 * persistent Sidebar, Header, or other dashboard routes.
 */
export class RouteErrorBoundary extends React.Component<
  RouteErrorBoundaryProps,
  DashboardErrorBoundaryState
> {
  state: DashboardErrorBoundaryState = { error: null };

  static getDerivedStateFromError(error: Error): DashboardErrorBoundaryState {
    return { error };
  }

  componentDidUpdate(prevProps: RouteErrorBoundaryProps): void {
    if (this.state.error && prevProps.resetKey !== this.props.resetKey) {
      this.setState({ error: null });
    }
  }

  componentDidCatch(error: Error, errorInfo: React.ErrorInfo): void {
    console.error('[EdgeMind Dashboard] Route render error:', error, errorInfo);
  }

  render(): React.ReactNode {
    if (this.state.error) {
      return (
        <div
          role="alert"
          className="rounded-lg border border-em-status-error/30 bg-em-card p-5 space-y-3"
        >
          <h2 className="text-sm font-semibold text-em-text-primary">
            Unable to render this view
          </h2>
          <p className="text-xs text-em-text-secondary">
            An unexpected UI error occurred in this panel. Navigation and local settings remain active.
          </p>
          <pre className="text-[11px] font-mono bg-em-workspace border border-em-border-hairline rounded p-2.5 overflow-x-auto text-em-status-error whitespace-pre-wrap break-words">
            {this.state.error.message || String(this.state.error)}
          </pre>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => this.setState({ error: null })}
              className="px-3 py-1.5 rounded-md text-xs font-medium bg-em-accent-primary text-white hover:bg-em-accent-hover"
            >
              Retry View
            </button>
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="px-3 py-1.5 rounded-md text-xs font-medium border border-em-border-default bg-em-card text-em-text-primary hover:bg-em-elevated"
            >
              Reload Page
            </button>
          </div>
        </div>
      );
    }

    return this.props.children;
  }
}

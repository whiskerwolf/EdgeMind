import React from 'react';
import ReactDOM from 'react-dom/client';
import { App } from './App';
import { DashboardErrorBoundary } from './components/ui/DashboardErrorBoundary';
import { syncServiceWorkerLifecycle } from './utils/serviceWorker';
import './index.css';

void syncServiceWorkerLifecycle();

const rootElement = document.getElementById('root') || (document.body.firstElementChild as HTMLElement);

ReactDOM.createRoot(rootElement).render(
  <React.StrictMode>
    <DashboardErrorBoundary>
      <App />
    </DashboardErrorBoundary>
  </React.StrictMode>
);

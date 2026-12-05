"""
Tests for EdgeMind Web Dashboard Startup Reliability, Port Conflict Safety,
Launcher Scripts, and Local-First Configuration.
"""

from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import socket
import subprocess
import threading
import urllib.request

import pytest


PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
WEB_DIR = PROJECT_ROOT / "web"


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_dashboard_startup_and_health_scripts_exist_and_parse_cleanly():
    required_scripts = [
        "start_edgemind_web.ps1",
        "stop_edgemind_web.ps1",
        "check_edgemind_web.ps1",
        "start_edgemind_dashboard.ps1",
        "start_edgemind_dashboard.vbs",
        "launch_edgemind_chrome.ps1",
        "start_edgemind_silent.vbs",
    ]
    for name in required_scripts:
        assert (SCRIPTS_DIR / name).is_file(), f"Missing launcher/health script: {name}"

    ps_files = [str(SCRIPTS_DIR / n) for n in required_scripts if n.endswith(".ps1")]
    parse_cmd = "; ".join(
        f"$errs=$null; [System.Management.Automation.Language.Parser]::ParseFile('{p}', [ref]$null, [ref]$errs) | Out-Null; if ($errs.Count -gt 0) {{ throw ('Parse error in {p}: ' + $errs[0].Message) }}"
        for p in ps_files
    )
    proc = subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command", parse_cmd],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, f"PowerShell syntax check failed:\n{proc.stderr}\n{proc.stdout}"


def test_vite_config_enforces_strict_port_5173_and_local_first_index():
    vite_ts = (WEB_DIR / "vite.config.ts").read_text(encoding="utf-8")
    assert "port: 5173" in vite_ts
    assert "strictPort: true" in vite_ts
    assert "host: '127.0.0.1'" in vite_ts
    assert "preview:" in vite_ts

    index_html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    assert "fonts.googleapis.com" not in index_html
    assert "fonts.gstatic.com" not in index_html
    assert (WEB_DIR / "public" / "sw.js").is_file()


def test_check_edgemind_web_reports_offline_on_unused_port():
    free_port = _find_free_port()
    proc = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(SCRIPTS_DIR / "check_edgemind_web.ps1"),
            "-Port",
            str(free_port),
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert proc.returncode == 2
    assert "[STATUS] Offline" in proc.stdout
    assert f"Port {free_port} is not listening" in proc.stdout


class _DummyThirdPartyHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"Other unrelated local app")

    def log_message(self, format, *args):
        pass


def test_start_edgemind_web_handles_third_party_port_conflict_without_killing_process():
    server = HTTPServer(("127.0.0.1", 0), _DummyThirdPartyHandler)
    occupied_port = int(server.server_address[1])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        proc = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(SCRIPTS_DIR / "start_edgemind_web.ps1"),
                "-Port",
                str(occupied_port),
            ],
            capture_output=True,
            text=True,
            timeout=25,
        )
        assert proc.returncode != 0
        assert "PORT CONFLICT" in proc.stdout
        assert "NOT terminate" in proc.stdout or "Refusing" in proc.stdout
        # Verify the unrelated third-party HTTP server stays intact after conflict detection
        with urllib.request.urlopen(f"http://127.0.0.1:{occupied_port}/", timeout=3) as resp:
            assert resp.status == 200
            assert b"Other unrelated local app" in resp.read()
    finally:
        server.shutdown()
        server.server_close()


def test_start_edgemind_dashboard_refuses_browser_open_when_frontend_fails(tmp_path):
    # Port conflict must abort start_edgemind_dashboard.ps1 BEFORE opening any browser
    server = HTTPServer(("127.0.0.1", 0), _DummyThirdPartyHandler)
    occupied_port = int(server.server_address[1])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        proc = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(SCRIPTS_DIR / "start_edgemind_dashboard.ps1"),
                "-FrontendPort",
                str(occupied_port),
                "-SkipBackend",
                "-NoBrowser",
            ],
            capture_output=True,
            text=True,
            timeout=25,
        )
        assert proc.returncode != 0
        assert "Browser will not be opened" in proc.stdout
    finally:
        server.shutdown()
        server.server_close()


def test_service_worker_static_cache_versioning_and_api_exclusion():
    """Execute real web/public/sw.js in Node VM to verify cache updates, offline shell, and API exclusion."""
    import json

    node_script = """
    const fs = require('fs');
    const vm = require('vm');
    const origin = 'http://127.0.0.1:5173';
    const swCode = fs.readFileSync('web/public/sw.js', 'utf-8');

    const listeners = {};
    const store = new Map();
    store.set('edgemind-static-v0-stale', new Map());
    store.set('unrelated-cache', new Map());

    const mockCaches = {
      open: async (name) => {
        if (!store.has(name)) store.set(name, new Map());
        const bucket = store.get(name);
        return {
          put: async (req, res) => bucket.set(typeof req === 'string' ? req : req.url, res),
          match: async (req, opts) => {
            const key = typeof req === 'string' ? req : req.url;
            if (bucket.has(key)) return bucket.get(key);
            if (opts && opts.ignoreSearch) {
              return bucket.get(new URL(key, origin).pathname);
            }
            return undefined;
          }
        };
      },
      keys: async () => Array.from(store.keys()),
      delete: async (name) => store.delete(name),
    };

    let failFetch = false;
    const swGlobal = {
      location: { origin },
      caches: mockCaches,
      Request: class { constructor(u) { this.url = u; } },
      Response: class { constructor(b, i) { this.body = b; this.status = i.status; this.headers = i.headers; } },
      URL,
      fetch: async (req) => {
        if (failFetch) throw new Error('ERR_CONNECTION_REFUSED');
        const target = typeof req === 'string' ? req : req.url;
        return {
          ok: true,
          status: 200,
          type: 'basic',
          body: target.includes('/assets/') ? 'asset-bundle' : '<html><title>EdgeMind</title></html>',
          clone() { return this; }
        };
      },
      skipWaiting: () => {},
      clients: { claim: () => {} },
      addEventListener: (name, fn) => { listeners[name] = fn; }
    };
    swGlobal.self = swGlobal;
    vm.runInNewContext(swCode, swGlobal);

    (async () => {
      let p1; listeners.install({ waitUntil: (p) => { p1 = p; } }); await p1;
      let p2; listeners.activate({ waitUntil: (p) => { p2 = p; } }); await p2;

      let apiIntercepted = false;
      listeners.fetch({
        request: { method: 'GET', url: origin + '/api/v1/analyze', mode: 'cors', headers: new Headers() },
        respondWith: () => { apiIntercepted = true; }
      });

      let authIntercepted = false;
      listeners.fetch({
        request: { method: 'GET', url: origin + '/assets/secret.js', mode: 'cors', headers: new Headers({ Authorization: 'Bearer tok' }) },
        respondWith: () => { authIntercepted = true; }
      });

      failFetch = true;
      let offlineNavPromise;
      listeners.fetch({
        request: { method: 'GET', url: origin + '/?theme=dark', mode: 'navigate', headers: new Headers() },
        respondWith: (p) => { offlineNavPromise = p; }
      });
      const offlineNav = await offlineNavPromise;

      console.log(JSON.stringify({
        staleRemoved: !store.has('edgemind-static-v0-stale'),
        unrelatedPreserved: store.has('unrelated-cache'),
        v1CachedIndex: Boolean(store.get('edgemind-static-v1') && store.get('edgemind-static-v1').get('/index.html')),
        apiIntercepted,
        authIntercepted,
        offlineHtmlHasEdgeMind: String(offlineNav.body || '').includes('EdgeMind')
      }));
    })();
    """
    proc = subprocess.run(["node", "-e", node_script], capture_output=True, text=True, check=False, timeout=20)
    assert proc.returncode == 0, f"SW VM check failed:\n{proc.stderr}\n{proc.stdout}"
    data = json.loads(proc.stdout.strip())
    assert data["staleRemoved"] is True
    assert data["unrelatedPreserved"] is True
    assert data["v1CachedIndex"] is True
    assert data["apiIntercepted"] is False
    assert data["authIntercepted"] is False
    assert data["offlineHtmlHasEdgeMind"] is True


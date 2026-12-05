# EdgeMind Chrome Extension

EdgeMind is an adaptive test-intelligence and static code analysis Chrome Manifest V3 extension. It maps input equivalence partitions, identifies coverage gaps, and synthesizes targeted edge-case candidates from the local EdgeMind API.

## Folder Layout

```text
extension/edgemind/
├── manifest.json
├── README.md
├── icons/
│   ├── edgemind-lockup.svg
│   ├── edgemind-logo.svg
│   ├── icon16.png
│   ├── icon24.png
│   ├── icon32.png
│   ├── icon48.png
│   └── icon128.png
├── popup/
│   ├── popup.html
│   ├── popup.css
│   └── popup.js
└── scripts/
    ├── background.js
    ├── content.js
    ├── extractor.js
    └── generate_icons.py
```

## Loading the EdgeMind Extension in Google Chrome

1. Open Google Chrome.
2. Navigate to `chrome://extensions/`.
3. Enable **Developer mode** (top-right toggle).
4. Click **Load unpacked**.
5. Select the `extension/edgemind` directory.
6. Note the assigned 32-character Extension ID shown on the card (e.g. `kmnlhmdmcpbaghohlicppkgmbehgddho`), and pin EdgeMind to the Chrome toolbar.

## Native Messaging Host Setup (Windows)

EdgeMind's background service worker (`scripts/background.js`) uses Chrome Native Messaging (`com.edgemind.native_host`) to automatically check and start the local backend when Chrome starts or when you open the popup.

### Why Extension IDs Differ Between Installations

Chrome assigns an extension ID deterministically from **how** the extension is installed:
- **Unpacked (`Load unpacked`)**: Derived from the absolute folder path on disk (so moving the repo folder or loading on another machine yields a different 32-character `[a-p]` ID).
- **Packaged (`.crx` / Chrome Web Store ZIP)**: Derived from the package's RSA public key, which differs from local unpacked IDs.

Because Chrome enforces `allowed_origins` strictly (wildcards are rejected), the Native Host manifest must include the exact installed `chrome-extension://<id>/` origin.

### Installation (Standard User — No Administrator Required)

Load the extension in Chrome first, then run from the project root in PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install_edgemind_native_messaging.ps1
```

This script:
1. Auto-detects all installed EdgeMind extension IDs (both unpacked and packaged) across all Chrome profiles under `%LOCALAPPDATA%\Google\Chrome\User Data`.
2. Writes `%LOCALAPPDATA%\EdgeMind\com.edgemind.native_host.json` pointing to `scripts\edgemind_native_host.exe` (supporting paths containing spaces).
3. Registers `HKCU:\Software\Google\Chrome\NativeMessagingHosts\com.edgemind.native_host` under the current user (**no Administrator permissions required**).
4. Verifies both the manifest JSON and the registry `(Default)` value.

To pass one or more extension IDs explicitly (for example, both an unpacked ID and a packaged store ID):

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install_edgemind_native_messaging.ps1 -ExtensionId "<id1>,<id2>"
```

*(Note: Administrator permissions are only required if you override `-RegistryKey` to write machine-wide under `HKLM:\...`.)*

### Verification & Uninstallation

Verify host binary & backend startup directly:

```powershell
.\scripts\edgemind_native_host.exe --check
Get-ItemProperty "HKCU:\Software\Google\Chrome\NativeMessagingHosts\com.edgemind.native_host"
```

Uninstall the Native Messaging registration cleanly:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\uninstall_edgemind_native_messaging.ps1
```

## Running the EdgeMind Backend Manually

From the project root:

```powershell
.venv\Scripts\python.exe -m uvicorn core.api:app --host 127.0.0.1 --port 8000
```

Verify backend health:

```powershell
curl.exe http://127.0.0.1:8000/health
```

Expected output:
```json
{"status":"healthy","service":"EdgeMind"}
```

## Using EdgeMind on LeetCode and HackerRank

1. Navigate to any supported problem page (e.g. `https://leetcode.com/problems/two-sum/`).
2. Click the **EdgeMind** extension icon.
3. Review the detected problem title, language, constraints, and baseline input samples.
4. Click **Analyze & Discover Edge Cases**.
5. EdgeMind displays:
   - **Test Intelligence**: Identified input coverage gaps (severity, risk, suggested action) and ranked synthesized edge-case candidates.
   - **Code Health**: Deterministic static analysis diagnostics and complexity feedback.

## Guarantees & Disclaimers

- Pure static analysis and constraint-aware partition analysis.
- Code execution is permanently disabled; candidate expected outputs are null and unverified.
- All synthesized candidates are labeled with source `GENERATED_TEST`.
- No source code or browsing telemetry is transmitted externally.

# SCRIPT Stage 05 — Frontend integration and owner account

Stage 05 connects the Midnight Blue V3.4 interface to the Stage 01–04 services. The release path is the production entry point in src/App.tsx. The earlier design simulation is available only in the explicit Vite development preview at ?preview=1. It is eliminated from the production build. Production routes always use the real API and show loading, unavailable, empty and error states.

## Local operation

The permanent development and preview port is **5151**, strictly bound to 127.0.0.1. Port 8765 is the internal HTTP backend port. Vite proxies /api/v1 to that backend at the same browser origin and keeps the original Host header. Development file serving explicitly denies the private data directory, vault keys, database files, environment files and subtitle files. SCRIPT_BACKEND_URL overrides the internal target for isolated testing. Stage 06 should publish web port 5151 by default, with the backend private. The prior 5174 connection timeout has no confirmed cause.

### Start the existing local installation on Windows

The owner installation prepared at Stage 05 uses the repository-local .script-data directory. Its vault key file already exists and must be kept private. Use separate PowerShell windows at the repository root.

```powershell
$env:SCRIPT_DATA_DIR = (Join-Path (Get-Location) '.script-data')
$env:SCRIPT_ENCRYPTION_KEY_FILE = Join-Path $env:SCRIPT_DATA_DIR 'vault.key'
$env:SCRIPT_ALLOW_LOCAL_SETUP = '1'
$env:SCRIPT_ALLOW_INFERENCE = '0'
.\.venv\Scripts\python.exe -m script_backend --port 8765
```

```powershell
npm.cmd run dev
```

Open http://127.0.0.1:5151/ in the local browser. Ctrl+C in each server window stops a foreground process. If ports are occupied, inspect the process and its HTTP responses first. Vite fails on collision. No execution policy changes are needed.

For a new data directory on another Windows host, create a private folder and restrict its ACL to the operator and SYSTEM before generating the vault key. Do not regenerate a key for an existing database. The following command writes a new Fernet key exactly once, with no key output, after SCRIPT_ENCRYPTION_KEY_FILE points to the desired private path.

```powershell
.\.venv\Scripts\python.exe -c "import os; from pathlib import Path; from cryptography.fernet import Fernet; p=Path(os.environ['SCRIPT_ENCRYPTION_KEY_FILE']); f=p.open('xb'); f.write(Fernet.generate_key()); f.close()"
```

Use the existing Stage 02–04 server environment variables to explicitly authorize media roots, integration endpoints and optional inference. The prepared owner installation has inference disabled and no media roots or service endpoints configured. Configure the host and trusted roots before using processing. Bazarr remains responsible for subtitle downloading.

## Authentication and security

The account gate first requests GET /auth/status and GET /auth/session. An initialized database presents username and password login. A fresh database offers a single owner creation form only when the operator enables SCRIPT_ALLOW_LOCAL_SETUP=1, the request is direct loopback with a loopback Host, there are no forwarded proxy headers, and the installation has no legacy token or migration marker. The setup POST additionally requires exact same-origin Origin and a custom request header. Disable the initialization flag when exposing any service beyond loopback. Existing Stage 04 databases are specifically marked for host-only migration.

The owner username accepts 3–64 ASCII letters, digits, dots, hyphens and underscores. Stage 05 originally accepted 12–128 characters. Stage 05.02 now accepts 1–128 characters. The singleton row has a database CHECK on id=1, and BEGIN IMMEDIATE serializes creation. Passwords are verified using the already pinned cryptography Argon2id implementation with a randomized 16-byte salt, 64 MiB memory, three iterations, two lanes and 32-byte output. The stored PHC string contains the algorithm and parameters. The encryption key used by the separate provider credential vault is independent.

POST /auth/login creates a cryptographically random 32-byte opaque identifier. SQLite stores a SHA-256 hash, kind and expiration. The raw cookie is HttpOnly, SameSite=Strict, scoped to /api/v1 and Secure under HTTPS. Remember me gives a 30-day server expiry and cookie Max-Age, otherwise a session cookie has a 12-hour bounded server expiry. A fresh identifier replaces the prior cookie session. Login and account verification share a durable five-attempt/five-minute limiter and generic credential errors; audit events contain only timestamps and stable codes. GET /auth/session checks expiration server-side. DELETE /auth/session revokes the session and removes the cookie. Cookie-authenticated mutation requests require same-origin Origin plus X-Script-Request. No permissive CORS is configured. Plain HTTP is restricted to trusted direct loopback. The frontend does not persist owner passwords, API keys or raw sessions in browser storage. The selected interface language and non-secret scope retry IDs may persist.

Account settings show current username and accept current password verification for changes. Changes revoke all sessions and require subsequent login. Account recovery is performed on the stopped local host using the existing maintenance process lock and data directory:

```powershell
.\.venv\Scripts\python.exe -m script_backend.maintenance recover-account (Join-Path (Get-Location) '.script-data') owner
```

Enter and confirm the new password interactively. This command also securely migrates an existing Stage 02–04 token-authenticated installation. Use its actual data directory and preserve the original vault key. It creates or replaces the singleton owner, revokes legacy and browser sessions and resets the attempt window. Once the owner exists, the old token session endpoint and legacy bearer verification are disabled, even if the old token environment variable remains set. Retain the independent webhook authentication configured for each media service. There is no network password-reset endpoint.

On desktop and mobile, account creation and login use existing fonts, dark tokens, input and password visibility components; language selection is in authenticated Settings only. English is the initial preference; the saved language applies before authentication on later visits.

### Remaining deployment conditions

Always use HTTPS for remote access and put both browser and API routes on the same origin. Trust forwarding headers only from an explicitly authorized reverse proxy, preserve the public Host, and prevent direct access to backend port 8765. Configure secure persistent local storage and restrict data directory access. Do not enable local initialization behind a public reverse proxy. No deployment happened in Stage 05.

## Production frontend architecture

- src/services/api.ts is the same-origin typed transport. It handles cookies, structured errors, timeouts, cancellation, expired sessions, deduplicated in-flight GETs and bounded in-memory conditional queue responses. It never switches to mock data.
- src/types/backend.ts and src/services/backend.service.ts model and call the existing server contracts. Use server IDs for all library and processing actions. The accepted Stage 04 API remains authoritative.
- src/hooks/useRemote.ts guards stale results and suspends scheduled polling while hidden. Polling is page scoped, generally 8–30 seconds. Visibility restoration requests current state.
- src/live/Session.tsx and AccountSettings.tsx implement account flows. Layout.tsx retains the sidebar, topbar and existing icon system. Library.tsx uses shared posters, cards, status and progress. Configuration.tsx binds independent providers, integration settings, mode, scheduling and engine preferences. ScopeDialog.tsx authorizes trusted scopes using an opaque idempotency key retained until a response is recorded. Activity.tsx renders real job progress, receipts, activity events, usage, limits and recovery actions.
- Backend owns scanning, queue dispatch, concurrency, retry times, pricing, accounting, source checks and publication while the browser is closed. The browser does not simulate these actions or automatically send paid requests.

## Contract supplements

The following Stage 05 changes are additive. Existing legacy bearer compatibility before owner initialization and the webhook mechanism retain their original semantics.

| Contract | Purpose |
| --- | --- |
| GET /auth/status | Initialization and local setup availability. |
| POST /auth/setup | Trusted local single-owner creation. |
| POST /auth/login | Password login and server-managed cookie. |
| GET/PUT /auth/account | Current owner and verified account change. |
| GET/DELETE /auth/session | Session validation and revocation; legacy POST remains migration-only before owner initialization. |
| GET /library/overview | Aggregate title and item counts from persisted catalog links. |
| GET /library/series, /library/movies | Bounded pagination, optional search, status and sort, with per-work summary. |
| GET /library/works/{id} | Single work title and availability metadata. |
| GET /jobs | Job media filename and catalog identifier, ETag support for conditional refresh. |
| GET /providers | Sanitized connection status and last explicit check evidence, invalidated by configuration or credential changes. |
| GET /usage | Bounded provider/model usage breakdown plus monthly budget remaining based on the same guard cost and reservations as spending protection. |

Aggregate library counters classify item states from persisted catalog associations, including shared files, rather than assuming the same status for an entire season. Item counts can be higher than unique processing pairs when episodes share a file. The backend scope preview and admission output reports both scope item counts and eligible pairs. Pricing estimates remain bounded by the backend; incomplete or unknown estimates display Unknown. Estimated, calculated, reported and verified billing are distinct and the budget guard remains transactional. The UI only displays server-supported metadata and uses an artwork placeholder when artwork is absent from the safe contract.

## Verification

Run the engine (30), backend (24), integrations (5), automation (20), frontend tests and production build using the commands in [Stage 05 report](stage05-report.md). The browser smoke test uses Playwright 1.51.0 and installed Chromium headless shell with isolated temp SQLite/media directories and mock transports for every external call. The browser accesses a real HTTP Vite proxy and Uvicorn backend. Install the test dependency separately from runtime dependencies if absent.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-frontend-test.txt
.\.venv\Scripts\python.exe -m playwright install chromium --only-shell
npm.cmd run build
.\.venv\Scripts\python.exe -m tests.frontend.smoke
```

The browser test writes bounded screenshot evidence in docs/stage05-evidence. It stores only synthetic account and fixture values, and the production database is never selected.

## Stage 05.02 update

Owner password validation now accepts 1–128 characters without composition rules; setup, changes and offline recovery share validation. Empty passwords are rejected. A non-blocking warning explains weak passwords, including the increased guessing and offline-cracking risk of exposing the service beyond a trusted local network. Existing Argon2id parameters, rate limiting, CSRF checks, remembered sessions and account preservation apply. The media cards now contain draft endpoint authorization, Test Connection followed by explicit Save, initial read-only synchronization, progress, and collapsed optional Advanced Settings path mappings. AI provider drafts use non-inference tests and saved configuration evidence, with advertised model availability distinguished from inference. The authenticated owner session was observed in Brave and preserved across restart. See [Stage 05.02 report](stage05.02-report.md).

## Stage 05.03 live UX restoration

The production route uses the retained V3.4 panels, spacing, iconography and navigation. The compact integration cards open focused configuration dialogs, hide the old authorization checkbox, show masked credential status and actual counts and timestamps. Library refresh awaits real completion and updates persisted overview. The authenticated settings page has one ordinary Save Changes action, a collapsed Account section, validated non-secret general preferences import/export, and advanced discovery fields. The engine page shows one selected provider, Manage Providers, actual usage and budget, protected translation policy and collapsed advanced settings. It uses an atomic verified save operation. The data router and before-unload guards protect unsaved drafts. Global fixed bottom-left toasts update progress into success/error and provide timed and manual dismissal. The owner session survived backend restarts and the real service catalog and cached posters were visible in Brave. See [Stage 05.03 report](stage05.03-report.md) for live and synthetic verification and remaining filesystem limitations.

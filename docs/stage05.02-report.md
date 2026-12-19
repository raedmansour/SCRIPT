# SCRIPT Stage 05.02 — Integration and usability refinements

Checkpoint baseline: `af0f5e4`. The owner installation was preserved. This stage updates the connection workflow and related usability within the existing V3.4 Midnight Blue interface.

## A — Sonarr connection rejection

Reproduced the original rejection using the exact URL `http://192.168.100.200:8989` and the previous empty server allowlist. `script_backend.media_client.endpoint` rejected the URL because it was absent from `Config.integration_endpoints` before any network request. The error was `unsafe_integration_endpoint`, corresponding to the reported Arabic text `نقطة الاتصال غير مصرح بها من الخادم.` The literal address is within RFC 1918. The rejection originated in the exact endpoint authorization gate, before DNS, transport, API authentication or filesystem path mapping.

After the change, a read-only TCP connection from this Windows host to the supplied address and port succeeded in under 1 ms. That establishes transport reachability only. The owner database contains no integration credential, so Sonarr authentication, identity and API functionality remain unverified.

## B — Owner-controlled endpoint authorization

The authenticated integration card has a checkbox authorizing the exact entered local service base. The test endpoint validates the draft and issues a short-lived HMAC proof on a successful status request. It does not persist authorization or the key until the owner explicitly saves. Saved rows scope subsequent requests to their own service and URL. The backend still validates both the URL and every resolved address for each outbound connection. Private IPv4, IPv6 ULA, loopback and local/Docker DNS names with explicit ports are supported. Public, link-local, unspecified and metadata addresses fail the local-address policy. Mixed DNS answers fail closed, sockets connect to the validated numeric address, TLS hostname verification remains enabled and redirects are never followed. The client uses fixed API paths, GET requests, bounded timeouts, response sizes and retries. Keys remain encrypted and bound to the service and exact URL. Existing saved rows continue to work. No global private-network permission was added to AI transports.

## C — Test before save

Media cards test submitted URL and credentials, or reuse an existing credential only at its saved URL. A successful test returns five-minute verification evidence scoped to service, URL, effective key and stored credential revision. The backend enforces evidence on new or changed connection settings. A failed test leaves the saved row untouched. Save is separate, and an enabled verified save starts read-only catalog synchronization. Safe disabling, removing a stored credential and changing mappings on an existing connection do not require service connectivity. Frontend revision checks discard stale responses and URL/key edits invalidate evidence. Expired evidence clears the Save eligibility in the interface and is rejected server-side.

All six AI adapters use the existing non-inference connection checks. OpenAI, DeepSeek, Gemini and OpenRouter use model discovery, and OpenRouter also checks key metadata. Ollama uses local model tags. Custom OpenAI-compatible services may lack model discovery or enforce authentication elsewhere, so a reachable endpoint can have unknown authentication/availability. The interface identifies that limitation and permits an explicit configuration save after connectivity evidence when model discovery is unsupported. If the selected model is explicitly absent from the listing, no save proof is issued. Discovered model lists are bounded for display. The provider test returns reachability, discovery, selected-model listing and authentication evidence. The signed proof binds the exact proposed provider configuration and credential to its previous persisted revision. Save commits the provider and encrypted credential in one transaction. Selecting an active model through the API must match its saved model. Direct credential replacement requires the draft test/save route, while credential deletion remains available. No automatic fallback or provider switching was introduced. Inference, model quality, actual entitlements and billing remain unverified.

## D — Path mapping and storage

Path mappings are inside collapsed Advanced Settings and are explicitly optional. If no mapping matches, a native absolute service path may be used directly when it passes the same trusted-root and file checks. A matching configured prefix still uses deterministic longest-prefix translation with Windows and POSIX path semantics. A path outside the trusted roots, unavailable storage, traversal, symlink or reparse point cannot become an eligible source. The catalog retains metadata and file associations even when local access is unavailable. Item details show the original service path and the appropriate mapping or trusted-root diagnostic. Missing subtitle counts only include actual missing subtitle states. No mapping was guessed or created automatically. Existing mappings remain in their saved rows.

For Stage 06, consistent container mounts such as `/data/media` on SCRIPT and each media service can make direct paths work without mapping. Configure trusted input roots explicitly on the SCRIPT host/container and preserve existing source immutability and output-root restrictions. The owner host currently has no trusted media roots, so real filesystem discovery is pending owner configuration.

## E — Passwords and account preservation

First-run setup, password changes and offline recovery now accept 1–128 characters, including single-character passwords, without character-class rules. Empty passwords fail, including explicit empty password changes accompanying username changes. Inputs show a non-blocking bilingual warning about weak passwords. Over-limit values are rejected instead of silently truncated. Short passwords are particularly vulnerable to guessing and offline cracking if the database is stolen, especially when SCRIPT is exposed beyond a trusted local network. The existing Argon2id PHC format, rate limiter, same-origin CSRF checks, cookie/session handling and 30-day Remember me policy remain. The existing owner's password, account and data directory were not changed. The authenticated Brave session remained valid after backend reload.

## F — Actual service verification

| Service | Actual result | Required owner input |
| --- | --- | --- |
| Sonarr | Exact previous rejection reproduced. Actual TCP to `192.168.100.200:8989` succeeded. No saved API key; authenticated service status and catalog not verified. | Enter the API key in the Sonarr card, authorize the URL, test, then save explicitly. |
| Radarr | No saved endpoint or credential. No live request made. | Server URL and API key. |
| Bazarr | No saved endpoint or credential. No live request made. | Server URL and API key. |

A read-only query verified one existing owner, zero configured media services, zero jobs and Manual mode before verification. The owner backend was launched with `SCRIPT_ALLOW_INFERENCE=0`. No live service settings, monitoring, downloads, media or subtitles were changed. No paid requests, live AI inference or cloud subtitle transmission occurred. No actual library counts or live synchronization duration/API-request counts are available until authenticated services and trusted roots are configured.

## G — Catalog synchronization and subtitle discovery

The offline integration fixture covers one series, one movie, three catalog items, two media files, shared episode/file relationships and Bazarr advisory subtitle metadata. Arabic and English synthetic SRT sidecars were discovered while original bytes remained intact. Partial metadata responses preserve the last saved catalog. The mock HTTP integration smoke performed nine read-only metadata requests including the draft test, initial sync and the existing manual sync, with zero inference requests and a 294,912-byte disposable database. The automation fixture exercised native discovery, manual eligibility and explicit automatic policy using synthetic data and in-memory mocked model responses. Integration setup itself creates no processing authorization. A shared synchronization lock serializes catalog operations; manual duplicate requests are rejected while the automation lock is held. Progress and last successful sync are available in the interface. The simulated measurements cannot establish actual service capacity or latency.

## H — Browser, localization and regression verification

| Suite | Result |
| --- | --- |
| Engine unit | 30 passed |
| Backend unit | 25 passed |
| Integration unit | 7 passed |
| Automation unit | 20 passed |
| Frontend workspace | 20 passed |
| Localization | 698 matching locale keys and placeholder parity |
| TypeScript and Vite production build | Passed |
| Backend, integration and automation HTTP runtime smokes | Passed against synthetic fixtures |
| Development browser lifecycle | Passed with zero fatal exceptions and invalid cleanup warnings |
| Production browser integration | Passed against a real local HTTP backend and disposable database with mocked external APIs |
| Owner Brave application | Authenticated Arabic dashboard, Manual state, all three unconfigured cards, disabled Save, Advanced Settings expansion/collapse and refresh verified on 5151 |

Browser coverage includes failed/valid connection checks, unverified Save rejection, URL changes invalidating Save, independent service settings, provider model discovery, cookie preservation, backend restart, navigation, English/Arabic and desktop/mobile layouts. The existing StrictMode Promise-returning scrollTo regression passed. Previous Stage 05/05.01 evidence was preserved. Stage 05.02 fixture screenshots are in [stage05.02-evidence](stage05.02-evidence/), including [integration flow](stage05.02-evidence/integration-en-desktop.png), [English mobile](stage05.02-evidence/final-en-mobile.png), [Arabic mobile](stage05.02-evidence/final-ar-mobile.png) and [development lifecycle](stage05.02-evidence/stability/). The owner browser was separately observed directly in Brave using the preserved session; no password was requested or entered. The original V3.4 styles and route structure remain in use.

## I — Resource impact and limitations

No new dependencies or AI model downloads. The frontend build is roughly 392 kB main JS (128 kB gzip) and 68 kB CSS. Idle integration polling remains 30 seconds, with 3-second progress refresh during a user-initiated operation; hidden tabs retain suspended polling. The production browser fixture observed six dashboard API calls over 16 seconds of idle and 251 API calls over the complete final fixture run. Backend smoke working set was approximately 69 MiB and the synthetic database 294,912 bytes. The process-local five-minute proofs are intentionally invalidated by backend restart. If a test expires, re-test the draft. Full-library scale, actual service-version responses, filesystem mount behavior, provider quotas and translation quality are open. The server-level custom AI endpoint allowlist remains in force; ordinary media endpoint setup uses the authenticated interface. Provider test proof verifies advertised model availability only where the API supports it. The integration status API does not prove service identity for servers that omit their application name, even when the expected version response is returned.

## J — Stage 06 readiness

The owner-facing configuration workflow and local engineering regressions are ready for acceptance. The actual Sonarr TCP endpoint is reachable, but live authenticated catalog and subtitle discovery must be qualified using the owner's inputs. Radarr and Bazarr live verification is also pending. Trusted media roots and storage permissions must be configured before real filesystem checks. Docker volume path consistency, TLS/proxy deployment and actual service/API compatibility remain deployment acceptance conditions. The owner application is left running at `http://127.0.0.1:5151/` with strict binding and separate backend port 8765, Manual mode and inference disabled. No Docker deployment, repository publication or Stage 06 work has begun.

**STOP — Await owner acceptance.**

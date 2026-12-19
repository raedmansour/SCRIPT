# SCRIPT Stage 05 — Engineering verification report

## A — Design and architecture

The accepted Stage 04 checkpoint is 3840cda. Stage 05 resumed the interrupted tree and preserved the prior engine, durable SQLite store, automation and read-only integrations. The first-run and login refinements are included.

The V3.4 Midnight Blue shell, sidebar navigation, dashboard grid, colors, fonts, icons, card/progress styles, responsive breakpoints and shared UI controls remain the foundation. The dashboard counts and rows now reflect catalog and job state, including when the real queue is empty. The library retains grid/list navigation, poster placeholders, selection, filters and paging. Functional forms and trusted confirmation dialogs have been added. The previous simulated preview is explicitly development-only, eliminated from the production bundle. Production routes have no simulation fallback.

## B — Authentication and backend integration

Implemented and verified conventional single-owner account setup with loopback-only initialization, Argon2id, serialized account creation, current-password account changes, host CLI recovery, legacy migration, hashed SQLite sessions, 30-day Remember me, 12-hour session cookie expiration, cookie revocation, same-origin CSRF checks, rate limiting and audit codes. Account creation requires an explicit local initialization flag and a direct trusted loopback request. Migrated installations use host maintenance. The normal interface removes owner token fields and auth-page language selection. The authenticated Settings interface retains the EN/Arabic control.

The API client binds authenticated real requests and distinguishes loading/empty/backend-unavailable/expired/error states. Provider keys are write-only server-vault inputs. No passwords, raw session credentials or API keys are stored in browser storage. The browser verification included bad credentials, language persistence, remembered login, backend-unavailable response and database restart with intact history and cookie. The local dev server also rejects direct vault-key requests with HTTP 403.

## C — Providers, models and integrations

Six provider kinds are displayed with independent enablement, endpoint, key, timeout, metering, explicit model and active selection. Model discovery and connection testing require owner actions. Server persisted connection evidence is invalidated by changed configuration or credentials. Pricing is configurable for the selected provider/model with currency, source, date and per-million rates. Sonarr, Radarr and Bazarr cards accept URL, key, enabled state and trusted path mappings, show server status/error and last successful synchronization, and expose explicit test and sync.

Browser tests used a synthetic OpenAI configuration and mocked service transports. Existing provider adapter tests exercise every kind offline. No live service configuration or live provider test occurred.

## D — Dashboard, library and subtitle choices

Dashboard uses aggregate catalog counts, real recent job records, actual integration/watcher state and accounting. Series and movie lists request bounded server pages with search, sorting and status filters. Detail routes use trusted work/item/file IDs and the actual per-file subtitle candidates, including digest, forced and SDH flags and selection clearing. Added server work detail and overview contracts, with regression checks for search, summary consistency, unavailable identity and pagination.

The browser opened the synthetic series, selected the actual Arabic candidate and displayed file-specific readiness. The catalog was populated through mock Sonarr, Radarr and Bazarr HTTP transports. Artwork placeholders are used because the Stage 03 safe metadata contract contains no artwork URL.

## E — Manual processing

Episode, season, series, movie and collection actions call Stage 04 scope preview/admission APIs. One scope confirmation exposes eligible pairs, state counts, active provider/model, estimate or unknown, budget information, paid permission, unmatched cue acknowledgement and priority. Opaque admission request IDs are retained across uncertain retries. Existing enhanced items are skipped by default and individual reprocessing is explicit.

The browser confirmed real episode and movie admissions and observed outputs created by the actual job manager. Season, series and collection preview controls were exercised in the browser. Stage 04 tests cover trusted scope expansion, duplicate/idempotency, shared files, and backlog protection. Separate NOIR files and byte-identical Arabic and English originals were checked. Estimated costs avoid invented prices and disclose review/retry exclusions.

## F — Automatic processing and discovery

The backend remains responsible for live discovery, stabilization, periodic/startup scans, manual scans, metadata probes, scheduling, concurrency, per-provider limits and retry timing. Manual is the default. The mode dialog records explicit paid and unlimited acknowledgement, explains backlog protection and safe manual switch behavior, and shows invalidated policy. Settings use backend units and the preserved minutes/hours/days interval input. The browser enabled automatic mode with fixture pricing and explicit acknowledgement, added a newly eligible synthetic subtitle pair, observed a separate NOIR output, then returned to manual. Stage 04 regression covers conservative restart/backlog behavior and offline scheduling.

## G — Queue, history, usage and budgets

Queue uses real job state, identity, provider/model, stage, batches, priority, retry data, errors and receipts. Job controls use the backend lifecycle contracts. Recovery prompts expose uncertain-charge acknowledgement and optional current pricing and budget refresh. Priority is limited to queued jobs. History shows completed, failed and cancelled jobs with output filename, validation status and per-job accounting. Logs show persisted discovery and admission activity. No destructive history clearing is exposed. Request, retry, token, cache, duration, estimate, calculated/reported and verified costs, reservations, remaining guard budget, provider/model breakdown and completed item averages use durable evidence. Unknown amounts remain unknown.

Browser budget verification set a real per-job limit of zero and observed blocked movie admission, then removed the optional limit and approved the movie successfully. The browser exercised pause, resume, cancel and retry on a real job using a deliberately delayed mocked provider, with explicit recovery authorization. Duplicate and uncertain-charge protections, priority, all lifecycle actions and reconciliation are covered by the backend and automation regression suites.

## H — Browser and route verification

The isolated Playwright test used real Chromium, a Vite production preview proxy, Uvicorn, temporary SQLite and synthetic SRT/media under an isolated temporary directory. External provider and media-service calls were handled entirely by test transports. Browser credentials were synthetic. The owner installation was separate and was never populated with test data.

| Production route / area | Visible controls and contract | Verification |
| --- | --- | --- |
| Account setup | Username, password, confirm, show/hide, submit | Browser desktop/mobile EN/AR evidence; API validation/concurrency/trust tests |
| Login | Username, password, visibility, remember, sign in | Browser invalid/valid, remember, refresh and restart; API expiry/logout/security tests |
| All authenticated routes | Sidebar navigation, collapse, sign out | Route navigation and EN/AR browser, session API tests; mobile collapse uses fixed compact sidebar |
| Dashboard | Stat links, refresh, queue link, usage period | Real dashboard/browser route; server summary and usage regression |
| TV Shows / Movies | Search, grid/list, size, sort, status, selected works, previous/next, refresh | Series/movie browser catalogs and movie search, collection preview; bounded search and filter contract tests |
| Series details | Back, season tabs, series/season/episode scope, refresh, candidate select/clear, explicit reprocess, pager | Candidate selection, episode admission, series/season preview in browser; backend candidate and scope lifecycle regressions |
| Movie details | Back, process/reprocess, refresh, choices and movie scope | Real movie admission and budget block in browser; candidate and output tests |
| Scope dialog | Preview, paid, unmatched, priority, authorize, cancel, results and budget | Real episode/movie authorize; season/series/collection previews; backend admission authorization and idempotency tests |
| AI Engine | Six provider cards, credentials, enabled, endpoint, model discovery/manual ID, test, active selection/clear, pricing, budget, timing/suffix/batch/context/review/concurrency | Browser synthetic configuration and test, pricing, zero budget and active selection; all six adapters and secure storage offline |
| Integrations | URL/key/enabled, mapping add/remove, save, connection test, sync, credential removal | Browser config/mapping/test/sync on all three mocked services; backend path/security and redaction tests |
| Settings | Mode dialog, budget acknowledgement, live/periodic/startup, interval units, retry/stability/fallback/probe, provider limits, manual scan, account changes, language | Browser mode and language, account and automation tests; real server settings persist |
| Queue | Refresh, page, job status/progress, pause/resume/cancel/retry, queued priority, usage, recovery acknowledgements | Actual queue, pause/resume/cancel/retry in browser; priority and other state branches in backend/automation regression |
| History | Refresh, page, output/validation, per-job usage | Browser completed output and persistence after backend restart; cancellation/failure/usage regressions |
| Logs | Page through discovery events and admission results | Browser route and real event records, backend automation/webhook tests |

Browser coverage is representative. Some configuration edits, pause/priority timing branches, pagination over large catalogs, every candidate metadata combination and every RTL page control have additional contract/unit verification or inspection rather than an individual browser assertion.

## I — Regression, visual and resource evidence

| Test suite | Result |
| --- | --- |
| Engine | 30 passed |
| Backend including owner-account regressions | 24 passed |
| Integrations | 5 passed |
| Automation | 20 passed |
| Existing frontend workspace regressions | 20 passed |
| Localization parity | 682 matching keys and placeholder parity |
| TypeScript | Pass |
| Production build | Pass |
| Backend HTTP runtime smoke | Passed; three mock requests, restart persistence |
| Automation HTTP runtime smoke | Passed; native watcher, new eligibility, restart backlog protection |
| Isolated Chromium browser | Passed; account, manual/automatic work, scopes, three integrations, budget, queue actions, restart, responsive pages and core routes |

Commands from the repository root:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests/engine -q
.\.venv\Scripts\python.exe -m unittest discover -s tests/backend -q
.\.venv\Scripts\python.exe -m unittest discover -s tests/integrations -q
.\.venv\Scripts\python.exe -m unittest discover -s tests/automation -q
.\.venv\Scripts\python.exe -X utf8 -m tests.backend.smoke_runtime
.\.venv\Scripts\python.exe -X utf8 -m tests.automation.smoke
npm.cmd test
npm.cmd run typecheck
npm.cmd run build
.\.venv\Scripts\python.exe -m tests.frontend.smoke
```

The pre-integration build's main JS was 410.82 kB (130.62 kB gzip) and its CSS was 67.03 kB. The integrated build's main JS was 384.55 kB (126.04 kB gzip) with 68.06 kB CSS. No new runtime frontend dependency or AI model was introduced. Browser tests measured the empty-account setup/login/dashboard path at roughly 1–2 seconds in the local fixture and a 16-second idle dashboard interval at six API calls, including conditional queue reads. The full browser test performs explicit fixture operations across routes and recorded 228 requests in the successful queue-action run. GET de-duplication, bounded list pages, suspended hidden-page polls and conditional job-list responses reduce unnecessary traffic. The backend HTTP smoke used 69.6 MiB working set and 16 ms CPU across a 2-second idle sample; automation smoke used 72.9 MiB and 0 ms CPU across its 2-second idle sample. The native watcher observed manual readiness in 2.17 seconds and automatic admission in 2.25 seconds under synthetic fixture load. Repository screenshots total about 786 kB; large media and browser cache are not committed.

The existing four V3.4 baselines and corresponding final dashboard views are in [stage05-evidence](stage05-evidence/). The captured desktop uses 1440×900, mobile 390×844.

| Language | Baseline | Integrated |
| --- | --- | --- |
| English desktop | [baseline](stage05-evidence/baseline-en-desktop.png) | [final](stage05-evidence/final-en-desktop.png) |
| English mobile | [baseline](stage05-evidence/baseline-en-mobile.png) | [final](stage05-evidence/final-en-mobile.png) |
| Arabic desktop | [baseline](stage05-evidence/baseline-ar-desktop.png) | [final](stage05-evidence/final-ar-desktop.png) |
| Arabic mobile | [baseline](stage05-evidence/baseline-ar-mobile.png) | [final](stage05-evidence/final-ar-mobile.png) |

The comparison retains the baseline color palette, sidebar positions, four-card grid, panel layout and mobile compact navigation in both directions. Differences are attributable to authenticated sign-out, Settings-only language switch, actual fixture catalog and job states, missing artwork placeholders and structured controls. A mobile viewport resize initially captured a transition-induced oversized sidebar. The responsive transition was corrected and viewport overflow was rechecked. First-run and login screenshots are also available in both languages and screen sizes in the same evidence directory.

## J — Remaining risks and readiness

- External integrations and providers were exercised using mocks. Live service compatibility, live pricing, billing and cinematic Arabic translation quality require later authorized qualification. Mock outputs establish structural processing and publication only.
- Deployment still requires HTTPS, a trusted reverse proxy, a private local data volume, protected vault secrets, an internal backend endpoint, explicit trusted integration endpoints/paths and production security verification. No Docker deployment began.
- The media contract does not include safe artwork retrieval. Placeholders are shown. Existing preview-only history clearing/export and simulated subtitle-arrival controls are excluded from production, and no unsafe management actions are exposed.
- Browser verification covered representative flows and screenshots; it did not independently measure large-library browser memory, every combination of every provider's settings, all large-catalog pagination cases or real-service latency. Server catalog summaries currently aggregate the persisted catalog before slicing the requested result.
- The original 5174 timeout cause remains unconfirmed. Port 5151 is established as the permanent strict loopback/published web default.

The owner application was left running on http://127.0.0.1:5151/. Backend /api/v1/ready, frontend / and proxied /api/v1/auth/status each returned HTTP 200. The actual Brave window visibly displayed the first-run account creation form. At initial launch the installation was uninitialized, used a newly generated private vault key, and had inference disabled. The first-run owner page was opened for the owner. A subsequent status check returned initialized=true and setup_available=false, so setup has since been completed outside the assistant. The assistant did not create an owner account. Unauthenticated /api/v1/settings returned 401 and dev-server vault-key access returned 403.

Stage 05 awaits owner review. Stage 06 has not begun.

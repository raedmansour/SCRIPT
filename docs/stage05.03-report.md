# SCRIPT Stage 05.03 — UX restoration and live integration verification

Baseline `d4048da` (Stage 05.02). Work resumed from the interrupted Stage 05.03 implementation, preserved the existing database and encrypted configuration, and completed the local regression and real-owner verification described below.

## A — Root causes

- The Stage 05.02 media form initialized new connections as disabled. The API persisted the supplied `enabled=false`, even after successful verification. Initial synchronization was conditional on that flag. The owner database reproduced this exact state for Sonarr: a valid encrypted credential, disabled configuration, no successful synchronization and an empty catalog. The saved credential was compared in memory with the supplied key and matched. The issue was presentation plus activation, not loss of the key.
- The previous UI displayed an extra authorization checkbox and rendered every configuration form permanently. The owner already explicitly authorizes the destination by submitting Test Connection. The old API's exact destination, credential and verification controls remain in the authenticated backend workflow.
- The previous key input intentionally used an empty value to prevent secret disclosure, but its presentation was insufficient. Saved keys now use a masked placeholder and a distinct saved-credential label. Draft replacements and explicit removal remain separate.
- Library refresh previously returned an immediate queued/coalesced scan acknowledgment and refreshed frontend data before the scheduler had finished. The new completion endpoint runs under the existing automation lock and returns the final persisted result. A failed scan reports the actual service failure and preserves previous catalog data.
- Layout-shifting action notices and the six-provider grid were verified against the retained V3.4 preview code and existing Stage 05/05.02 evidence. Shared V3.4 panels, icons, section organization and sidebar were reused.

## B — Live connectivity and service authentication

All three owner-supplied endpoints were contacted with read-only requests. The first verification also submitted a deliberately invalid synthetic key to each private service status endpoint and observed an authentication rejection. The actual service identity/version field was verified. Sonarr and Radarr require their expected `appName`. Bazarr requires its distinctive `bazarr_version` in the direct or nested status body. All keys remain in the existing encrypted vault and are omitted from responses, screenshots, report and Git.

| Service | Version | Actual result |
| --- | --- | --- |
| Sonarr | 4.0.20.3014 | HTTP API authentication and Sonarr identity succeeded. Re-enabled existing saved connection and synchronized. |
| Radarr | 7.0.3.10918 | HTTP API authentication and Radarr identity succeeded. Tested, saved and automatically enabled in the real browser. |
| Bazarr | 1.6.2 | HTTP API authentication and Bazarr-specific status succeeded. Tested, saved and automatically enabled in the real browser. |

The three supplied endpoints are on the same confirmed host and respective owner-provided ports. No other host, port or credential was guessed. No external settings were changed.

## C — Actual imported catalog and synchronization

External collection requests reported 21 Sonarr series, 905 advertised episodes and 9 Radarr movies. The owner SQLite catalog, backend overview and real Brave library pages matched those counts. Actual media-service data was used, and all 30 work entries advertise service-cached artwork. The application renders the actual cached poster images through a fixed same-origin, authenticated and destination-scoped media-cover API; it ignores remote artwork URLs. The final owner browser visibly displayed the real series and movie poster grids. The endpoint fetches the small 250px JPEG through the same guarded transport, checks format/size, refuses redirects and keeps up to 64 images in a short-lived in-memory cache. Missing artwork uses the existing placeholder.

| Persisted entity | Actual count |
| --- | ---: |
| Series | 21 |
| Series-season associations | 58 |
| Episodes | 905 |
| Movies | 9 |
| Episode files and associations | 70 |
| Movie files and associations | 5 |
| Total catalog items | 914 |
| Catalog items without a media file association | 839 |
| Files with a reported but inaccessible local path | 75 |
| Locally verified ready SRT pairs | 0 |

Representative final startup synchronization (after an owner data-preserving backend restart):

| Service | Read-only catalog requests | Duration |
| --- | ---: | ---: |
| Sonarr | 44 | 1,547 ms |
| Radarr | 7 | 407 ms |
| Bazarr | 4 | 250 ms |

The subsequent independent manual Bazarr synchronization completed in 157 ms with four requests. These durations exclude browser artwork loading and are observations of this library, not throughput guarantees. The external API status and metadata test calls are additional; no AI, download or external write request is included.

## D — Subtitle metadata and filesystem access

Bazarr returned 75 associated records: 70 episodes and 5 movies. Of these, 57 records reported Arabic tracks, 37 English tracks, and 37 both. This is service-reported availability. The Windows environment has no configured trusted media locations, and all 75 associated media files have service paths under these actual container prefixes:

- Series: `/data/media/tv`
- Movies: `/data/media/movies`

The persisted file state is `path-mapping-required` for all 75. Local SRT access, parsing, original file matching and output eligibility are **blocked by filesystem configuration**, while catalog metadata synchronization is live-verified. The dashboard separately displays 75 inaccessible media items and 839 without a media file association. Missing subtitle counts remain zero because local subtitle absence has not been established. Details display available Bazarr language metadata and a localized path-access diagnosis. No guessed mappings or automatic trust changes were made. A future matching Docker mount or owner-specified Windows library directories within explicitly authorized input/output roots can resolve this limitation. Settings lists the configured trusted locations and provides host configuration guidance. Root authority remains the host configuration boundary; arbitrary GUI root creation is not implemented.

## E — Activation, persistence and synchronization

- New verified connections are enabled automatically after explicit Save. Existing intentionally disabled configurations stay disabled when editing, while their header switch can re-enable them after checking the stored credential and synchronizing. Credential deletion remains explicit and disables the corresponding connection; disabling alone preserves ciphertext and imported catalog.
- In the real owner's Arabic Brave interface, the three compact cards showed connected state, saved-credential status, real counts and readable synchronization timestamps. Navigation and reload after backend restart retained all three configurations. A saved Bazarr credential was tested without re-entry, the service was disabled (credential and 75 records remained), then verified and re-enabled. A separate manual synchronization completed with the expected count.
- The owner database was inspected read-only after these operations: one owner, one browser session, all three encrypted integration credentials matched the supplied values in memory, all services enabled and synchronized, mode Manual, no jobs, no usage rows. The owner's existing active AI provider and other preferences were preserved. The five-minute retry value was temporarily changed to six and saved through the unified Settings page, confirmed after reload, and restored to five. The Arabic language preference was restored after the English UI check.
- Refresh Library blocks overlapping refreshes, performs enabled integration synchronization and accessible subtitle reconciliation, and updates the UI after completion. A single work detail refresh uses the targeted media-work endpoint. The owner's dashboard refresh was observed with the fixed bottom-left progress toast and unchanged card positions; persisted synchronization state and real counts were checked. No backlog admission or live inference occurred.

## F — Visual restoration

The retained V3.4 prototype (`src/pages/Settings.tsx`, `src/pages/AIEngine.tsx`, `src/pages/Integrations.tsx`, shared style/section primitives) was the design reference. The production application uses real backend data and the existing shared Midnight Blue palette, typography, geometry, service marks, icon library, responsive grids and sidebar. Integration cards are equal-width at desktop sizes and wrap on smaller viewports. Focused configuration dialogs show URL, key status, Test Connection, Save and collapsed path settings. Cards show real status, counts, independent switches, synchronization actions and timestamps. Actual catalog posters restore the original poster-card visual hierarchy using the service's cached cover endpoint. The original account authentication design and RTL/LTR navigation remain.

## G — Unified Settings and Translation Engine

Settings now opens with Appearance and its Arabic/English selector, then Library Discovery, Processing and Automation, File Management, collapsed Account, Preferences Backup and collapsed Advanced Settings. Ordinary automation, suffix and concurrency changes use one primary Save Changes action, with server-side validation and a single transaction. The existing immediate, explicitly confirmed processing-mode change remains a separate authorization operation because automatic mode can confer future processing authority. Password changes remain separately authenticated. Backup exports only ordinary general preferences, validates the uploaded schema and previews the proposed values before applying a draft. Neither credentials nor sessions nor live catalog are included. The skip-enhanced and original-file protections are shown as protected policy; explicit reprocessing is still available. Root locations are displayed with understandable host setup guidance, and no roots are automatically added.

Translation Engine displays one selected provider, a dropdown for all six existing kinds and a compact Manage Providers area. Its standard cloud endpoints and internal provider IDs are hidden. Ollama and custom configurations expose server URL; advanced fields remain collapsed. The model input supports manually entering a model or choosing from the discovered model list. Connection checks use existing non-inference endpoints and distinguish connectivity/authentication, model discovery and selected model evidence. Inference capability remains unverified. The existing owner-configured primary provider, masked credential and model were visible after restart. I selected Ollama in the actual interface to confirm its endpoint field appears, then switched back to the saved provider without saving or contacting AI services. No automatic fallback was introduced. Separate saved provider configurations remain persisted. One Save Changes commits verified provider, selected model, budget, pricing and ordinary engine settings atomically. Unchanged provider credentials are not re-tested for unrelated safe edits. Mandatory context, intensity, humor, SDH exclusion, two-line, MSA and preservation policies are displayed as protected behavior; review is an optional actual engine setting with cost/time explanation. Spending uses persisted usage and shows unknown billing/token information accurately. No live AI-provider connectivity/translation/quality or paid inference was performed by the verification.

## H — Notification behavior and layout stability

The live application now uses one global fixed bottom-left toast stack, including actions initiated in dashboard, libraries, queue, history, integration, engine, Settings and account management. Progress is replaced by its completion or failure, repeated equivalent notifications are coalesced, ordinary successes dismiss after approximately 4.2 seconds and errors remain for 14 seconds with manual dismissal. Entrance/exit transitions respect reduced-motion preferences. The browser fixture measured the main page-header position before and after synchronization and refresh; the difference was less than one CSS pixel. The owner's real refresh displayed the bottom-left progress toast without shifting the page. Persistent read/load errors and field-specific validation remain visible in their relevant areas. Unsaved Settings, engine and integration drafts use route-navigation/unload protection, and test evidence expires after five minutes with Save invalidation.

## I — Regression and security verification

| Suite | Final result |
| --- | --- |
| Engine unit tests | 30 passed |
| Backend unit tests | 26 passed |
| Integration unit tests | 8 passed |
| Automation unit tests | 21 passed |
| Frontend workspace | 20 passed |
| Localization | 772 matching keys and placeholder parity |
| TypeScript / production build | Passed |
| Integration, backend and automation HTTP smokes | Passed against disposable synthetic fixtures |
| Development StrictMode browser | Passed, including the prior Promise-returning scrollTo regression, reload/navigation, restart, Settings unified save, discard guard, provider-specific field visibility, desktop/mobile and Arabic/English |
| Production browser | Passed with real integrated HTTP backend, disposable database and mocked external API transports; 268 application API requests, no uncaught exceptions |
| Actual owner Brave | Authenticated Arabic/English UI, all three services, imported series/movies/posters, masked saved credentials after restart, refresh, service switch, manual sync, Settings save/reload/restoration and provider switching visibility verified |

The synthetic browser suite retained the existing job-admission, original source byte preservation, fixture output generation, retry, cancellation, budget and automation tests. Its in-memory AI responses are offline test doubles only. No real AI calls were made. The production mock browser test verified blocked Save before connection proof, failed metadata endpoint test and URL change invalidation, successful initial service activation, credential masking, no notification layout shift and actual completion. Unit tests additionally cover wrong service identity, DNS and redirect validation, endpoint/proof isolation, encrypted credentials, safe disable/re-enable, metadata without roots, scoped artwork retrieval and cache reuse, overlapping refresh rejection, partial failure catalog preservation and atomic engine settings rollback. The Stage 05.01 blank-screen issue and invalid cleanup warnings did not recur in the development browser suite.

Screenshots of the actual owner application were captured directly in Brave during this work, including the dashboard, media grids with real artwork, integrations, masked connection, settings, engine and progress toast. Those captures are available in the verification conversation. Because owner catalog titles and artwork are private, the repository evidence uses the disposable integrated browser fixture. See [Stage 05.03 evidence](stage05.03-evidence/) for the compact representative English/Arabic desktop/mobile views, including the configuration dialog, integration cards, engine, actual completion toast, general and advanced settings, and series/movie catalog UI. These snapshots preserve the distinction between real browser application verification and synthetic external data. A final source/evidence scan compared all changed files against the supplied API credentials, with zero matches. The existing Argon2id account, one-character minimum, rate limiter, scoped cookies and CSRF rules remain intact.

## J — Resources, remaining limitations and readiness

The final production bundle is approximately 469 kB main JS (152 kB gzip). No dependency, AI model, service, database or large project snapshot was introduced. The application retains its bounded service transport, polling and watcher behavior. The test dashboard made six idle API calls over 16 seconds. The owner database after import was approximately 877 kB. Poster cache capacity is bounded at 64 small JPEGs with a 15-minute expiration, and the browser requests only displayed artwork. The actual API/workflow compatibility for the three installed service versions is live-verified. The owner has no trusted media roots in the Windows environment, so filesystem access and actual SRT validation remain blocked. Root-setting authority remains at the host; an actual editable root authorization UI is deferred. Live paid provider behavior, quality, production TLS/mounts and Docker are unverified and outside this stage's live authorization. Visual acceptance remains the owner's decision.

The integrated application is left running at `http://127.0.0.1:5151/` on strict loopback, with backend on 8765, one preserved owner/session, saved integrations, Manual mode and inference explicitly disabled. No real media or subtitle modification, external service configuration change, account or database reset, AI-model download, paid inference, cloud subtitle transfer, Docker deployment, GitHub publication or automatic fallback occurred. Stage 06 has not begun.

**STOP — Await explicit owner acceptance.**

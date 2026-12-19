# Handoff: replace the simulation, keep the UI

## Primary constraint

Do not redesign the approved frontend. Keep the current route structure, design tokens, shared components, spacing, typography, SVG icons, interaction patterns and screenshot reference. Small changes should be isolated to the relevant page or shared component. Make real functionality pass through the service layer and typed domain models instead of inserting server logic into JSX.

## Functional product goal

Independent personal Docker-hosted tool. Sonarr/Radarr provide media identity and paths; Bazarr may help detect existing subtitles. Bazarr remains responsible for downloading. SCRIPT matches local Arabic and English SRT pairs, improves existing Arabic using the English reference and surrounding context, verifies quality/timing, and automatically writes a new separate SRT using a configurable suffix (default NOIR). Preserve originals; no automatic overwrite or manual approval gate.

## Replace these modules

- `library.service.ts`: real read-only library discovery and subtitle pair matching. Validate mapped paths against allowed media roots. Use stable media IDs, per-file availability and language metadata. Replace illustrative title-level availability with per-episode state. No manual SRT import: Bazarr is responsible for subtitle acquisition.
- `integration.service.ts`: backend connection checks, secure credentials, real reachable/error states. Never store API keys in browser localStorage or expose them to logs. Use backend secret storage.
- `subtitle.service.ts`: replace simulated advance/finish with real enqueue/status/cancel APIs and immutable output metadata. The backend owns the job lifecycle and quality gates. Validate model output and never report completion unless file write and verification succeed.
- `workspace.service.ts` + `useWorkspace.tsx`: replace local simulation reducer/persistence with real server state, typed fetches, polling or SSE, durable job IDs and server-side scheduling. Add loading, retry and actual offline/error states while keeping the existing primitives. Use persisted settings from backend; scan interval must become a real scheduler. Do not rely on browser being open.
- `mocks/`: retain only for design testing, not production. Source poster/backdrop URLs from licensed metadata providers and cache them.

## Translation policy

Use natural Modern Standard Arabic. Preserve humor, sarcasm, innuendo and original profanity intensity. Keep good Arabic rather than rewriting unnecessarily. Exclude SDH descriptions, exclude PGS, SRT UTF-8 only. Keep original Arabic cue start/end timestamps as authoritative. Align English dialogue semantically with Arabic cues; handle split/merged cue correspondence safely without adopting English timing. Max two lines per cue; handle Arabic punctuation/direction carefully. Validate that source pair corresponds to the same edit/version before matching dialogue. Fail safely on missing or incompatible reference. Retain original Arabic/English files untouched. Output e.g. `Series.S01E01.ar.NOIR.srt` with sanitized name, atomic write and idempotence. Record actual output filename, model, cost, source fingerprints, validation results and failure reason. Reprocess only explicitly or according to policy, without clobbering previous valid outputs.

## Proposed production architecture (not implemented)

React/Vite frontend served by Docker container or reverse proxy; Python/FastAPI or equivalent local API; SQLite durable settings/jobs/history; background worker; configured AI provider and optional local model. Mount media paths with least necessary access; restrict writes to allowed output paths. Keep source files immutable, verify no traversal, use atomic outputs, avoid leaking keys and personal paths. Authentication/host exposure should be reviewed before exposing beyond local network. No account or billing UI needed for personal deployment.

## QA before release

First run npm install, test, typecheck and build, then browser visual and keyboard tests. Capture approved screenshots of every page, input state and confirmation. Validate actual API contracts, Docker path mapping, two-file pairing, retries, cancellation, restart recovery, missing inputs, corrupt SRT, timing mismatch, quota/rate limits, preservation and output naming. Test on a disposable media folder before real library writes. Confirm no secrets in UI storage or logs. Compare production screenshots against this reference; resolve visual drift before owner acceptance.

## Localization handoff

Keep the language provider above the router and workspace provider. English dictionary keys map to both locale files; use `t(key, params)` for static UI and interpolation. `display()` is restricted to legacy English mock messages, not arbitrary user data. For the production API, return stable event/error codes and structured parameters instead of English messages. Keep route/filter/provider values language-independent; never localize paths, filenames, identifiers or credentials. No tooltip component is required.

## V3.3 production contracts
Refresh library imports Sonarr/Radarr metadata and then checks local SRT pairs; per-title scan never refreshes unrelated works. Neither forces downloader activity. Retain global automation and per-title monitoring. Implement durable priority ordering, configurable worker concurrency, bounded retry/backoff, checkpoint recovery and provider failover on retryable availability/quota failures (not invalid output). The preview simulates unavailable providers and costs; production must meter actual per-request tokens and versioned pricing, account for failed/retried calls, enforce shared monthly budget with atomic reservations and never spend if budget exhausted. Record provider/model and quality results per output; prevent duplicate work by source fingerprints. Store job and usage ledger independently of removable activity history. Preserve Arabic timing exactly, validate cue boundaries, text and UTF-8 before atomically writing an output. Preserve source files and do not report success for unsafe mismatches. Export/import non-secret preferences with schema validation.

## V3.4 production discovery contract
Implement three independent triggers behind the same idempotent reconciliation service: live events (Sonarr/Radarr import/update event subscription, e.g. SignalR where supported, or webhooks), local subtitle filesystem events, and a periodic backup scan. On service startup reconcile missed events; on reconnect perform scoped reconciliation or a full scan if the event gap is unknown. Event-driven scanning must not wait for the backup interval. Debounce repeated events, wait for stable completed writes, map paths across Docker mounts, ignore generated .ar.NOIR.srt outputs as sources, check both source SRTs and deduplicate using source identity/fingerprints. Do not assume filesystem notifications are reliable on Windows-host Docker mounts. Use the backup scan to recover missed events and expose real discovery health in logs. No download requests to Bazarr/Sonarr/Radarr are required.

Settings contract: scanMinutes and retryMinutes are positive integers <= 525600, with scanUnit/retryUnit (Minutes/Hours/Days) for display; concurrency is 1–4. liveDiscovery controls event processing, startupScan controls initial reconciliation, auto controls automatic queue admission. Existing monitoring and duplicate protection remain independent. Persist scheduler state and job retries server-side; use bounded retry/backoff respecting vendor Retry-After, do not blindly retry quota exhaustion; budget and failover policies from V3.3 remain mandatory. Preview-only subtitle-arrival button must be removed from production. Production filesystem/media events, API calls, startup recovery, and output validation require real integration tests.


## Stage 01 engineering handoff — current contracts

Stage 01 is the completed standalone Python subtitle intelligence engine checkpoint. See [engine architecture and frontend mapping](docs/stage01-engine.md) and [Stage 01 final report](docs/stage01-report.md). These Stage 01 decisions supersede earlier policy text in this handoff wherever timing, default processing mode or provider fallback differ.

- `script_engine.SubtitleEngine.process` is the authoritative importable engine entry point. The backend must supply trusted identity evidence, immutable SRT input paths, explicit output directory, selected provider/model and scoped job authorization. The engine returns a validated output receipt, bilingual alignment and discrepancy records, preserved/withheld cue IDs, warnings and usage summary.
- English-authoritative segmentation/timing is the default. Validated English-to-Arabic timeline conversion and conservative Arabic-authoritative processing are explicit alternatives. Pair identity, opposite-source unmatched dialogue and uncertain attribution require safe handling. Playback synchronization and semantic quality remain unverified.
- Manual processing is the default. Discovery and scans are distinct operations. Automatic processing may authorize only newly eligible pairs when explicitly enabled. Existing backlogs require explicit admission. Episode, season, series, movie and collection scopes are represented as backend-expanded authorization contracts.
- Configure provider/model explicitly. OpenAI, DeepSeek, Gemini, OpenRouter, custom OpenAI-compatible and optional local Ollama adapters exist with offline-mocked coverage. There is no automatic paid provider/model fallback or default local model. The earlier models failed the cinematic-Arabic gate. No API quality benchmark was conducted in Stage 01. Store keys server-side, with opaque credential references and sanitized status events.
- Reuse the tested contextual batches, strict response validation, cache, bounded retries, shared budget reservations, deterministic reconstruction and non-overwriting NOIR output. The engine uses in-process claims and usage records and an optional private atomic file cache. Stage 02 should add durable transactional settings, jobs, accounting, authorization/duplicate state, secure credentials, trusted path policy and safe recovery across workers/restarts. Take actual billing, provider entitlement, storage compatibility and future live quality acceptance into account.
- Preserve the approved V3.4 frontend. Stage 05 should reuse the existing provider, manual model, usage, media actions, automation, status and localization components via the service layer and reconcile the historical preview defaults with these engine contracts. The architecture document identifies missing controls and future mappings. No backend, media integration, Docker deployment or UI connection/redesign has begun in Stage 01. Bazarr remains responsible for subtitle downloading.

Stage 01 verification is engineering-only. The next stage awaits owner review.

## Stage 02 backend handoff

Stage 02 provides the independent Python FastAPI/SQLite backend. The approved V3.4 frontend and simulated service layer remain intact. See [backend architecture and versioned API contracts](docs/stage02-backend.md) and [Stage 02 engineering report](docs/stage02-report.md).

- Use the backend job admission, trusted scope registration and durable worker interfaces. Discovery, scans and scheduling must remain separate from inference authorization. Stage 03 will supply trusted media identities, scope expansion and mapped paths. No public HTTP endpoint accepts arbitrary filesystem paths or claimed eligibility.
- Persisted manual processing is the fresh-install default. An explicit owner policy enables automatic admission of newly eligible pairs only. Provider/model selection is explicit, with no fallback. Credential metadata, immutable execution snapshots, append-only authorization evidence and transactional budgets are server-owned.
- Preserve source fingerprints, validated input/output roots, established Stage 01 translation policies, encrypted batch recovery, outstanding accounting evidence, NOIR output with atomic no-overwrite publication, and restart receipts. API job completion signifies structural processing and publication only. Live AI quality remains unverified.
- The local CLI requires separate vault and owner authentication secrets, binds loopback and leaves inference capability disabled by default. Future Docker/network access requires a private local data volume, mounted secrets and authenticated TLS. See backend architecture documentation for backup, restore and SQLite journal selection.
- Stage 05 should connect the existing service layer to /api/v1 and adopt typed job progress, error codes, costs, prices and authorization records as documented. Preserve V3.4 and its Arabic/English localization patterns. The Stage 02 checkpoint awaits owner review before Stage 03.

## Stage 03 media integration handoff

Stage 03 adds authenticated read-only Sonarr, Radarr and Bazarr catalog synchronization, trusted longest-prefix path mappings, external SRT discovery and deterministic eligibility and scope previews. See [integration architecture and API](docs/stage03-integrations.md) and [Stage 03 report](docs/stage03-report.md).

- Configure integrations with explicit server-side local endpoint authorization and encrypted independent credentials. Use server-owned catalog IDs and file relationships. Bazarr remains responsible for acquiring subtitles. Filesystem inspection determines actual external SRT availability.
- Catalog previews contain candidate pairs, never processing authorization. Stage 04 should use this trusted boundary when implementing scoped event reconciliation, eligibility transitions and scheduling. Admission must remain explicit under Stage 02 policy. Existing NOIR outputs are preserved and stale/unverified outputs require owner review.
- Stage 05 should bind the existing service layer to the catalog APIs and add path mapping, candidate selection and scope preview controls using the approved V3.4 design.

## Stage 04 discovery and automation handoff

Stage 04 adds native filesystem discovery, bounded stat reconciliation, authenticated Sonarr/Radarr notification hints, periodic and manual scans, explicit candidate selection and trusted manual/automatic admission. See [automation architecture and APIs](docs/stage04-automation.md) and [Stage 04 final report](docs/stage04-report.md).

- Manual is the fresh-install processing default. Discovery is independent of admission. Automatic policy requires a baseline, explicit metered permission, configured pricing and unlimited-budget acknowledgement when applicable. Startup and old automatic work remain conservative. Mode changes hold new automatic dispatch and leave in-flight accounting intact.
- Use /automation/scope-preview and /automation/admit for catalog actions with trusted IDs, current candidate evidence and idempotency keys. Show accepted, skipped and blocked items and preserve unknown cost. Source choices are writeable by authenticated file ID and digest.
- The existing durable worker now includes per-provider concurrency, priority, bounded scheduled retries and provider cooldowns. Preserve job IDs, authorization, cached validated batches, source immutability and transactionally reserved budgets.
- Stage 05 should connect the approved V3.4 controls through the existing service layer to the documented /api/v1 settings, discovery, scope, selection, queue and status contracts. Existing UI, localization and design remain preserved. Live integration and deployment qualification are still required.

## Stage 05 frontend and account handoff

Stage 05 connects the approved V3.4 frontend to the actual /api/v1 backend, with a distinct development-only design preview. Consult [frontend and account architecture](docs/stage05-frontend.md) and [verification report](docs/stage05-report.md) for the authoritative local setup, route mapping and remaining qualification work.

- Permanent localhost frontend port 5151 is strict. Internal backend port 8765 remains separate. Use 5151 as the intended default published web port in Stage 06 and avoid exposing the backend directly.
- Normal authentication uses a singleton owner account, Argon2id password hashes, opaque HttpOnly browser cookies and durable hashed sessions. Secure local account setup and CLI recovery migrate existing token installations and revoke sessions. The old token login becomes unavailable after owner creation. Provider encryption and dedicated webhook authentication stay separate.
- Preserve exact-origin CSRF checks, loopback-only development setup and trusted proxy/TLS requirements. Do not use local initialization on a public service. Verify secure cookie behavior through the eventual HTTPS reverse proxy.
- Production settings, library, candidates, authorization preview/admission, automation, job actions, history and usage rely on persisted backend state. The backend retains responsibility for dispatch, budgets, duplicate protection, immutable source evidence and output publication. Preview-only simulation is excluded from production builds.
- Screenshots and browser evidence use isolated SQLite/media data and mocked external transports. They establish frontend/backend engineering behavior. Real media-service compatibility, live provider pricing and cinematic Arabic translation quality remain unqualified.

Stage 05 awaits owner review; do not begin deployment until explicitly authorized.

## Stage 05.01 frontend runtime stability

The owner-observed blank-screen crash was reproduced in the actual authenticated Brave development session. LiveLayout implicitly returned the Promise returned by newer browsers' scrollTo; React StrictMode interpreted it as a cleanup function. The effect now returns undefined, initialization aborts on cleanup, scope previews use the keyed remote lifecycle, and a localized runtime boundary provides reload recovery. StrictMode remains enabled. The development browser regression deliberately supplies a Promise-returning scroll API and checks console cleanup warnings and uncaught exceptions. See the [Stage 05.01 report](docs/stage05.01-report.md) and [browser regression](tests/frontend/stability.py). Preserve owner data and use this test alongside production smoke for future frontend changes.

## Stage 05.02 integration and usability handoff

See [Stage 05.02 report](docs/stage05.02-report.md). Media endpoint authorization now happens in the authenticated Sonarr, Radarr and Bazarr cards. The server tests the exact draft with existing scoped read-only local transport and issues five-minute verification evidence. Save is explicit and initial synchronization is read-only. The configured base and credential are scoped per integration. Provider drafts use model discovery/authentication metadata only and verified save commits independent settings and credentials. Continue to enforce trusted media roots even for direct service paths. Mappings are optional and use the existing longest-prefix selection when needed. For container deployment, consider matching service volume paths to SCRIPT's input roots. Passwords support 1–128 characters with a weak-password warning while maintaining Argon2id, rate limiting, CSRF and sessions. The owner installation has no configured integrations or trusted media roots, and only the supplied Sonarr TCP endpoint was live-verified. The authenticated owner UI was observed in Brave on strict port 5151 with inference disabled. Live service authentication, actual catalog and mounted library verification require owner configuration. Await acceptance before Stage 06.

## Stage 05.03 UX restoration and live integration handoff

See [Stage 05.03 report](docs/stage05.03-report.md). The owner-authorized media connection test scopes the destination without a separate checkbox. Verified first connections automatically enable and perform read-only initial sync. Editing a deliberately disabled existing service preserves its state; re-enable validates the stored credential and synchronizes. Masked keys use placeholders and never appear in API responses. Actual Sonarr, Radarr and Bazarr authentication, 21 series, 9 movies, 905 episodes, 58 season groups, 75 media file associations and Bazarr language metadata were verified. Real cached poster retrieval uses fixed ID-scoped local media-cover endpoints. The Windows installation has no authorized library roots: observed service prefixes `/data/media/tv` and `/data/media/movies` require matching mounts or explicit trusted Windows mappings before local SRT discovery. The dashboard distinguishes 75 inaccessible media items from 839 without media file associations. General settings and engine settings each have transactional Save Changes endpoints, while processing-mode authorization and account changes remain independently confirmed. The global toast system provides fixed bottom-left action feedback and the live layout preserves V3.4. Browser lifecycle, Arabic/English UI, live owner session preservation, and local regression suites passed. Port 5151 remains strict and inference remains disabled; await owner acceptance before Stage 06.

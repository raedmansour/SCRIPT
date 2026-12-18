# SCRIPT — Stage 02 | Backend & Storage

**Engineering verification — PASS on the offline suite and local HTTP smoke test. Owner acceptance pending. Live AI translation quality remains unverified.**

Accepted baseline is Git checkpoint 69aaad0. Stage 02 introduces the durable backend as authorized. See [backend architecture and API reference](stage02-backend.md) and the [shared implementation handoff](../IMPLEMENTATION_GUIDE.md).

No live cloud provider requests, paid inference, cloud subtitle transmission, model benchmarks, model downloads, live media integrations, actual library access, scheduled discovery, frontend integration, redesign, Docker deployment or GitHub publication occurred.

## A — Architecture and existing components reused

Implemented a single-process FastAPI application, SQLite storage, a bounded thread-based worker and typed /api/v1 contracts. Service, storage, security, queue, accounting and filesystem responsibilities are separated into modules under script_backend. Application startup owns migrations, storage readiness and recovery. Shutdown waits at safe worker boundaries and releases ownership.

Reused the Stage 01 SubtitleEngine, six adapters, authorization/timing contracts, strict parser/alignment, context-aware batches, structured response validation, usage and pricing models, and output protections. Small additions to the engine support expected source fingerprints, durable reservation and atomic batch settlement hooks, authenticated transport socket selection, publication intent hooks, unknown crash duration and escaped credential echo redaction. The engine remains independently usable and all existing tests pass.

Implementation status — implemented and tested offline. The existing V3.4 service simulation remains in place for Stage 05.

## B — Database, migrations, persistence, backup and recovery

Six schema migrations provide settings, independent provider configuration and selected model, encrypted credential versions, pricing, pair/scope evidence, jobs/claims, authorization and event history, encrypted completed batches, durable requests/reservations, input fingerprints and output receipts. Foreign keys, indexes, BEGIN IMMEDIATE for writes, full synchronous commits and a bounded busy timeout are enforced. Startup refuses a newer unsupported schema and does not reset records.

SQLite 3.49.1 on this Windows Python runtime is affected by the documented WAL-reset race. The backend selected rollback-journal mode for reliability. Fixed SQLite releases 3.51.3 or later and the specified 3.44.6/3.50.7 backports enable WAL. This choice and the SQLite version predicate are tested. The fixed-version WAL execution path has not been exercised in this runtime. [SQLite WAL and the WAL-reset bug](https://sqlite.org/wal.html#the_wal_reset_bug).

The OS worker lock prevents another backend process from owning the same local directory. Concurrent claims and shared budget transactions were tested. The offline maintenance CLI supplies SQLite-consistent backup and restore to a new directory, preserving the ledger. A sanitized backup removes credentials/private cache/session records. An explicit full recovery backup retains encrypted credentials and batches. The separate key is never included. Restored queued work requires new approval. Full encrypted restoration, migration from version 1, rollback, foreign key state and backup integrity were verified.

Implementation status — implemented and tested for local Windows storage and synthetic databases. Deployment storage compatibility, physical power-loss durability and restored changes made after a backup remain operational qualification concerns.

## C — Provider management, model selection and credential security

| Provider | Stage 02 integration and verification |
| --- | --- |
| OpenAI | Stage 01 adapter reused, backend mock admission/usage/credential/metadata checks passed |
| DeepSeek | Reused adapter, Stage 01 mocked generation and model-listing regression passed |
| Google Gemini | Reused adapter, mocked native request/usage/paginated discovery regression passed |
| OpenRouter | Reused adapter, mocked connection, usage and routing regression passed |
| OpenAI-compatible | Reused adapter, mocked compatibility regressions and backend endpoint policy checks passed |
| Ollama | Reused adapter, mocked native/local-model regression and endpoint validation passed |

Multiple configurations, explicit active selection, independent credentials/options, manual model IDs, explicit discovery and explicit connectivity operations are implemented. A fresh install has no provider/model selected. Previously authorized jobs retain their selected provider/model/configuration snapshot. Credential replacement preserves references needed by existing authorized work. Revocation removes all versions for that provider. There is no provider/model fallback.

The Fernet vault uses an independent environment or mounted-secret key, verifies that the correct key is supplied on startup, encrypts cache content and credential values, redacts secrets from normal responses, and keeps authentication tokens as keyed digests. Login, expiry, revocation, owner-token rotation and authenticated management were verified. The development listener is loopback-only. The outbound policy uses fixed official bases, an explicit custom/local allowlist, validated literal local addresses, DNS validation and numeric-address connection with TLS hostname verification. Unsafe address and DNS-rebinding fixtures were rejected without connecting. Stage 01 no-redirect transport is reused. HTTP request body size is bounded and errors contain stable safe codes. No stored API key is returned through the provider API.

Implementation status — implemented and offline tested. No provider accounts, real credentials, network entitlements, actual TLS service compatibility or live provider inference were verified. External phone/browser access needs the later TLS deployment and network/authentication hardening. Windows directory ACLs are an operator prerequisite. POSIX directory privacy is enforced. Credential key loss behavior and encrypted backup recovery are documented. General-purpose vault-key rotation is deferred.

## D — Persistent job lifecycle and engine integration

Implemented queued, preparing, processing, paused, interrupted, completed, failed, cancelled, awaiting-authorization, blocked-budget and blocked-prerequisites. Jobs have stable IDs, durable ownership, progress, transition and authorization history. Admission creates one job per trusted pair in a scope. The configurable pool allows one to four simultaneous jobs, with transactionally bounded claims. Explicit pause, cancellation, resume and retry actions are durable. Interrupted jobs use the original ID and snapshot, retaining valid completed batches. The owner may explicitly reauthorize pricing, budget and request caps during retry/resume. No automatic provider switch is performed.

The tests demonstrated one claim under concurrent contenders, rejection of another operating-system process, duplicate admission protection, immutable execution after provider credentials/model change, queued and in-flight pause/cancel, recovery after an injected failed second batch and restart. Completed valid batches were reused. One completed batch from a three-batch fixture was recovered with four total mock requests (three successful, one failed) across the two runs.

Graceful shutdown uses supported boundaries. A request in flight can finish, be metered and be cached. Later batches are stopped. For a slow request, shutdown can take the configured request deadline. A charge or remote request cannot be guaranteed to stop or be refunded.

Implementation status — implemented and tested with deterministic provider mocks. Restart recovery after simulated receipt/settlement interruption is covered. Physical power interruption and long-running real-provider workloads are unverified.

## E — Manual and automatic processing authorization

The installation starts in manual mode and persists the selected mode. Trusted server-side registration supplies verified media identity, eligibility time, source fingerprints, media type and expanded episode, season, series, movie or collection scopes. HTTP clients can request only existing scope IDs. The API rejects extra untrusted filesystem and eligibility fields. Registration/discovery does not create or authorize jobs.

Explicit manual authorization binds the job to the scope and selected provider/model. Metered work, reprocessing and ambiguous retry each require the relevant approval. Server inference capability also requires an explicit configuration flag, off by default. Automatic admission requires an owner-enabled policy, a newly eligible pair registered after enablement and matching provider/configuration/budget. Backlog, mode-change and automatic restart protections are verified. Authorization evidence, timestamps, scope, budget, provider/model and history are persistent.

Implementation status — policy and internal admission contracts are implemented and offline tested. Trusted real media identity, event eligibility and scope expansion are integration responsibilities for Stages 03–04. Actual discovery and scheduled automation are deferred.

## F — Cost optimization, durable accounting and budget protection

Stage 01 batching, limited context, reusable prompts, validated completed-batch cache and bounded retries are retained. Default batch size is eight with two context cues per side and review disabled. Preflight estimates translation request/token needs locally. Pricing is configurable by model, currency, source and effective date. No fixed provider prices are bundled.

Each new batch request reserves an estimated cost in a transactional ledger before dispatch. Job and shared UTC-month limits include relevant outstanding estimates and historical guarded spending. Global monthly cap changes are checked before new requests. Job snapshot limits and prices can be changed only through explicit retry/resume authorization. Request identity tracks retries across restart. Returned token fields, estimated/calculated/reported costs and owner-supplied billing reconciliation are stored separately. Unknowns remain null. Unresolved pending requests become uncertain ledger entries on recovery and retain their estimated reservation when available. Recovered duration is unknown. Validated successful batches and usage settlement share a transaction.

Concurrent reservations on one job and separate jobs were tested, including one allowed reservation under a limit that could not admit both, monthly and per-job protection after restart, unknown pricing/usage, uncertain requests, explicit ambiguous retry authorization and reconciliation. An initial zero-dispatch blocked-budget job recovered when the owner explicitly authorized refreshed pricing. Daily, monthly, per-job and total usage API summaries include unknown counts and evidence-based calculated completed-item averages. The latter include completed items with complete consistent-currency cost evidence.

Implementation status — implemented and tested offline. The preflight is a local translation-batch estimate and excludes optional review/retries/cache discounts. Accurate provider billing and token usage are unverified and no real prices were configured. Admission limits based on estimates cannot guarantee exact provider-side billing. Currency conversion and direct provider billing integrations are deferred.

## G — Subtitle preservation, output safety and crash recovery

Trusted roots are configured server-side. Path component/containment, reparse, hard-link and device-boundary checks are used, with expected source hashes verified before execution and publication. Provider work is driven through Stage 01 and original Arabic/English subtitles remain untouched. The NOIR output suffix is configurable, generated outputs are separate, reprocessing requires an explicit authorization and existing output is never silently overwritten.

The backend persists an intent before atomic publication, including the intended destination, content digest and temporary file identity. A simulated interruption after exclusive publication and before database completion recovered a single verified receipt, without a second output. A second test changed the published bytes before restart and confirmed blocked-prerequisites and refusal to retry while publication is unverified. Owned intent temporaries can be cleaned using verified file identity.

Cache data is encrypted and revalidated. The private batch store has a 256 MiB dispatch threshold and active/recoverable jobs protect its contents. Explicit cache cleanup was tested and preserved original and output files. Synthetic originals were compared byte-for-byte after processing. Stage 01's required local test of the supplied repository fixture also passed. No actual owner's media library was accessed.

Implementation status — implemented and tested on disposable Windows fixtures. Real symlink/hardlink creation was denied by the sandbox in the automated test, so it used a deterministic reparse fixture as fallback. An additional isolated check outside the sandbox successfully created and rejected an actual Windows junction. Path-based checks require trusted OS directory permissions and do not eliminate changes racing between validation and filesystem calls. Hard power-loss and diverse deployment filesystem behavior remain unverified.

## H — API contracts and local runtime verification

The generated OpenAPI schema contains 25 versioned paths and 33 operations. It covers health/readiness, session management, settings/mode, providers/credentials, explicit discovery and connection testing, active selection, pricing/budget, trusted scopes/preflight, jobs/admission/actions/details/progress/history, usage/billing and cache control. Management operations require an owner session. Pagination, bounded responses, ETag progress and structured error codes are available for future localization. See the [API endpoint table and schemas](stage02-backend.md#versioned-http-api).

A real Uvicorn server was started twice on temporary loopback ports with a temporary database, synthetic subtitles and injected mock transport. The HTTP requests and lifecycle were real local operations.

| Check | Observed outcome |
| --- | --- |
| Health and readiness | 200 and 200 |
| Unauthenticated settings | 401 |
| Authenticated settings, provider, credential, selection and admission | Passed |
| Background queue and output | Completed with three synthetic provider requests and byte-for-byte original preservation |
| Graceful shutdown and restart | Passed |
| Restart persisted settings, session, completed job, receipt and usage | Passed |
| Repeated requests after restart | Zero |
| Output count | One enhanced SRT |
| Logout and access after revocation | Passed, with subsequent HTTP 401 |

Smoke command is python -X utf8 -m tests.backend.smoke_runtime from the isolated environment. The smoke test retains no database, credentials or subtitle artifacts after exit. The server used the mock provider transport and made no outbound inference requests.

Implementation status — local runtime verified. Real provider metadata/inference, external network access and deployed TLS were outside this stage.

## I — Automated verification, frontend preservation and resource use

| Verification | Result |
| --- | --- |
| Existing Stage 01 Python engine suite | 30 passed |
| New Stage 02 backend tests | 18 passed |
| Real loopback HTTP smoke and restart | Passed |
| Existing frontend workspace tests | 20 passed |
| Localization | 374 matching Arabic/English keys, placeholder parity and interpolation checks passed |
| TypeScript | Passed |
| Vite production build | Passed, 1,714 modules transformed |
| Protected frontend content comparison against 69aaad0 | No differences in src, public, HTML, frontend configs, lockfile, design/README or frontend tests |
| Dependency consistency | pip check passed |
| Git whitespace verification | Passed |

Reproduction commands:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests/engine -v
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests/backend -v
.\.venv\Scripts\python.exe -X utf8 -m tests.backend.smoke_runtime
npm test
npm run typecheck
npm run build
```

The backend tests use isolated temporary databases/synthetic subtitles and mocked transport. The preserved engine suite includes its prior local repository fixture. The tests did not run model benchmarks. The installed HTTPX test client emitted a Starlette deprecation warning regarding a future test client dependency. The tested client worked and the suite passed.

Measured Windows local smoke run:

| Measurement | Result |
| --- | ---: |
| Python process working set including test harness | 66.0 MiB |
| Idle process CPU time over two seconds (rounded) | 0 ms |
| SQLite file after synthetic completed job and restart | 135,168 bytes (132 KiB) |
| First startup / graceful shutdown | 282 ms / 110 ms |
| Second startup / graceful shutdown | 31 ms / 140 ms |
| Isolated Python site-packages including test dependencies | 42,793,592 bytes (~40.8 MiB) |

The measurements are a single small synthetic workload and do not predict real inference cost or media processing throughput. No Redis, external database, external worker infrastructure, extra model weights or background service was added. Uvicorn access logs are disabled and the idle worker checks at a one-second interval. SQLite job/usage history is intentionally durable and list responses are bounded. Aggregating very large histories has not been benchmarked. Dependencies are reproducibly pinned in requirements-backend.txt. The Python virtual environment, databases, private subtitles, caches and build artifacts are excluded from Git.

Implementation status — verified under the stated local environment.

## J — Remaining risks and Stage 03 readiness

The backend is ready for owner review as the Stage 03 engineering foundation. Stage 03 must supply trusted catalog identity and mapped-root configuration. Stage 04 will add real discovery and scheduling. Stage 05 will connect the existing V3.4 services and localization. Deployment and live quality acceptance remain subsequent work.

| Remaining issue | Status |
| --- | --- |
| Live cinematic Arabic quality and provider model compatibility | Unverified. No real inference authorized. |
| TLS, external access, Windows ACL and deployment filesystem validation | Partial foundation. Loopback development verified. Deployment hardening and actual mounted roots remain later. |
| Concurrent malicious filesystem changes between path validation and OS calls | Residual platform risk. Trusted directory permissions required. |
| Actual power-loss and diverse filesystem durability | Unverified. Deterministic interruption/restart paths passed, including uncertain publication blocking. |
| Provider-side invoices and unknown charges | Local estimates and explicit owner-supplied reconciliation implemented. Independent live billing ingestion and exact provider limits unverified. |
| Restoring a stale backup | Requires owner reconciliation of external charges/outputs created after its snapshot before authorizing more work. |
| Key loss/rotation | Wrong key blocks startup and sanitized restore is supported. Old ciphertext cannot be recovered without the key. Vault-key rotation requires future maintenance tooling. |
| Larger workloads and newer SQLite WAL runtime | Version guard implemented. Long-duration/scale testing and actual fixed-version WAL runtime remain unverified. |

The implementation guide and backend reference record the exact interface and scope boundary for the next stage. This report accompanies the local Stage 02 Git checkpoint. No remote publication was requested or performed.

**STOP — Await owner acceptance.**

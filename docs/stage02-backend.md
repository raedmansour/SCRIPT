# SCRIPT Stage 02 — Backend architecture and API contracts

Stage 02 adds a standalone Python backend to the approved V3.4 workspace. The existing Stage 01 engine remains the processing authority. Media acquisition, catalog discovery, scheduled automation, deployed networking and UI integration are later stages.

## Architecture

| Module | Responsibility |
| --- | --- |
| script_backend.api, contracts | FastAPI lifecycle, versioned routes, typed bodies and job/usage responses, error envelopes, authentication and body limits |
| script_backend.db | Local SQLite connections, atomic migrations, foreign keys, bounded busy timeout, transactions and consistent backups |
| script_backend.security | Server configuration, Fernet credential vault, owner sessions, endpoint allowlist and validated socket connections |
| script_backend.service | Settings, independent providers and selection, pricing, trusted pair/scope registration, explicit admission and preflight |
| script_backend.jobs | Queue, state transitions, OS-exclusive worker ownership, concurrent claims, pause/cancel/retry, progress and startup reconciliation |
| script_backend.ledger | Transactional Stage 01 accounting adapter, encrypted batch cache, request/billing reconciliation and cost summaries |
| script_backend.files | Trusted input/output roots, source fingerprints, publication intent and receipt reconciliation |
| script_backend.maintenance | Offline backup and restore to a new directory |
| script_engine | Existing six provider adapters, subtitle validation, alignment, context, batching, response validation and output generation |

The HTTP layer invokes services and returns safe metadata. Job admission snapshots the provider configuration, opaque credential reference, expanded scope, fingerprints, engine options, current budget and available pricing. Authorization evidence is appended at admission and explicit retry/resume. Workers consume the stored snapshot and never look up an alternative provider or model. They use the existing engine and the durable ledger/cache interfaces.

## Run locally

Python 3.12 was used for verification. The dependency lock is [requirements-backend.txt](../requirements-backend.txt). FastAPI and Pydantic supply the HTTP contracts, Uvicorn supplies the ASGI server, cryptography supplies authenticated encryption, and HTTPX supports the offline test client. SQLite, threading, filesystem operations and outbound HTTP use the standard library. The local CLI binds 127.0.0.1 only, with access logging disabled.

From the repository in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-backend.txt
$env:SCRIPT_DATA_DIR = "$env:USERPROFILE\.script-data"
$env:SCRIPT_ENCRYPTION_KEY = .\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
$env:SCRIPT_OWNER_TOKEN = .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
.\.venv\Scripts\python.exe -m script_backend
```

Generate the key and owner token once per new installation and retain them securely, separately from the database. The commands above demonstrate first-install generation. Reuse the saved key on every restart. The server has no initial provider/model, no input/output roots and inference disabled. Health and readiness are available on 127.0.0.1:8765/api/v1/health and /api/v1/ready. The API schema is available from /openapi.json and interactive documentation from /docs. The schema JSON works offline. Swagger's optional browser assets may require internet access.

| Environment setting | Behavior |
| --- | --- |
| SCRIPT_DATA_DIR | Private local directory, default user home .script-data |
| SCRIPT_ENCRYPTION_KEY or SCRIPT_ENCRYPTION_KEY_FILE | Fernet key, file alternative for a mounted secret |
| SCRIPT_OWNER_TOKEN or SCRIPT_OWNER_TOKEN_FILE | Independent random owner token (32–256 ASCII characters) |
| SCRIPT_INPUT_ROOTS / SCRIPT_OUTPUT_ROOTS | OS path-separator-delimited absolute trusted directories, default empty |
| SCRIPT_ALLOWED_ENDPOINTS | Comma-separated exact custom/Ollama base URLs authorized by the operator |
| SCRIPT_ALLOW_INFERENCE | Explicit server-side inference capability, defaults off. Set to 1 only when the owner authorizes live processing. |

For Stage 02 tests, inference capability is enabled in an isolated fixture with a mock transport. The production CLI requires separate provider, model, trusted scope and owner processing authorization before a request can generate subtitles. Do not configure live media or enable actual inference during Stage 02 acceptance.

## Storage and worker consistency

Schema versions 1–6 are transactional and recorded with SQLite user_version. Version 1 creates settings, providers, encrypted credentials, prices, pairs/scopes, jobs, ledger reservations, cache and sessions. Version 2 adds transition history. Version 3 adds batch request identity. Version 4 adds contextual batching options. Version 5 adds the vault key verifier. Version 6 adds append-only authorization evidence and output-name identity. Existing values and records are carried forward.

The service opens short-lived SQLite connections with foreign keys, full synchronous commits, a five-second busy timeout and BEGIN IMMEDIATE for writes. Indexed queue and ledger queries support atomic claims and reservations. The CLI process holds an OS file lock for the entire backend lifespan. A second backend using the same local data directory fails startup, including a separate process. One bounded thread pool executes up to four jobs, with the configured worker limit applied before each claim. The idle queue wakes on admissions/actions and checks once per second.

SQLite WAL is enabled only on fixed SQLite builds (3.51.3 or later, or the 3.44.6 and 3.50.7 backport lines). Older affected versions use the rollback journal because concurrent write/checkpoint races can corrupt a WAL database. The verified Windows Python runtime contains SQLite 3.49.1. See [SQLite WAL and reset bug](https://sqlite.org/wal.html#the_wal_reset_bug). Affected or unknown storage configurations are not a reason to use a network database. Windows UNC and remote drive types, common Linux network mount types, symlink/reparse data-directory paths and non-private POSIX data directories are rejected. Use a local filesystem with reliable locking. Platform-specific network filesystem detection is limited and the operator must select suitable storage.

Job states and progress survive process restart. An active job with a verified intent and matching published output becomes completed. An interrupted manual job becomes interrupted, and an interrupted/queued automatic job awaits fresh owner authorization. Previously queued manual work retains its explicit authorization and can run after startup when inference capability is enabled. Pending request reservations become uncertain ledger entries and keep their estimate, when known. Failed or interrupted jobs can resume/retry with the original job ID and completed-batch cache.

Pause/cancel requests are cooperative at a safe boundary. A provider request already in flight may finish. Its usage and a valid batch are retained before another batch can start. Graceful shutdown waits for workers at their boundaries and can take up to the configured provider request deadline while a call completes. Cancellation cannot guarantee a refund or remote cancellation.

## Authentication and credential handling

Only health, readiness and session login are public API operations. Authenticate with POST /auth/session using the owner token, then send Authorization: Bearer <session token> for management endpoints. Sessions expire after 12 hours, persist as keyed digests and are revoked on logout or owner-token change. API responses use no-store. Validation errors and exceptions emitted through the API contain stable codes and empty parameter objects, with no raw request, credential or provider body. The dedicated key verifier prevents a wrong vault key from silently reopening a data directory.

Fernet from cryptography encrypts provider keys and completed-batch responses, with key and provider reference bound to encrypted credential contents. Credentials are independently configured, write-only through management APIs, and represented by presence metadata. Replacement creates a new opaque reference while previously authorized jobs can use their original reference. Removal revokes all stored versions for that provider, including references used by pending jobs. Old encrypted references are retained until removal to preserve authorized job recovery. Key rotation requires an explicit offline maintenance plan. The current implementation detects a lost or wrong key and refuses to open the vault. Fernet evidence and key handling are documented by [cryptography](https://cryptography.io/en/latest/fernet/).

Official provider base URLs are fixed. Custom URLs must match an operator-authorized exact base, have no userinfo, query, fragment, traversal or encoded components. The transport validates every resolved IP against its network policy, connects to the validated numeric socket address and retains original-host TLS verification. Public DNS names may resolve only to globally routable allowed addresses. Explicit local endpoints use literal loopback/RFC1918/ULA addresses. The Ollama default 127.0.0.1:11434/api is permitted without sending any request until a user explicitly tests/discovers or authorizes inference. Link-local, multicast, reserved or unauthorized private destinations are rejected. Plain HTTP is restricted to explicit local destinations, and credentials may only traverse HTTP over loopback. The existing transport does not follow redirects or route through proxies.

This is a single-owner API foundation. External access requires a later authenticated TLS deployment, host/origin policy, deployment secret protection and network hardening. The loopback listener and high-entropy owner token are the development boundary. Windows directory ACLs must be supplied by the operator or inherited from a private user directory. POSIX data-directory permissions are checked. The database contains sensitive metadata such as source paths and fingerprints, and needs private filesystem access even with encrypted credentials and cache.

## Trusted scopes and file safety

Stage 03 will implement the trusted catalog integration that calls Service.register_pair and Service.register_scope. The trusted caller must establish stable media identity independently. Registration records input fingerprints, media kind, output root, eligibility time and newly-eligible evidence. No public API accepts paths or eligibility claims. The HTTP client can list and request existing server-expanded scope IDs only.

Episode and movie scopes contain one matching pair. Season and series scopes contain trusted episodes. A collection can contain multiple trusted items. Registration and discovery evidence cannot authorize processing. Manual admission explicitly requires approval, paid authorization when metered, and separate reprocessing/unmatched acknowledgement when appropriate. Automatic mode must be explicitly enabled by the owner for the selected provider/model and budget configuration. Internal automatic admission requires new eligibility evidence recorded after enablement and rejects backlogs, provider/config/budget changes and automatic reprocessing. Changing to manual suspends queued automatic jobs. A restart holds previously automatic work for owner review. The policy persists through restart. Actual discovery and scheduling are deferred.

Every source path is checked against trusted roots before admission, during execution and just before publication. Components are checked for symlinks/reparse points, input hard links and filesystem boundary violations. Expected hashes are also checked by the engine on read and before publication. Original subtitle files are opened read-only. The result is separately named using NOIR by default, with a bounded validated suffix and separately versioned reprocessing. Work identity and candidate output identity are tracked so active duplicates cannot dispatch through normal admission. The engine validates and flushes a temporary output before publishing with an exclusive rename/link operation.

The journaled output intent is persisted before publication with the intended path, digest, cue count and filesystem identity of the temporary. Restart verifies the destination identity and bytes before completing the job, and can remove an owned temporary using those same identity checks. A destination which exists but cannot be proven to match its journal blocks further retry/reprocessing until an operator resolves it. Output receipt API exposes the basename and digest, never the trusted path. Recovered receipts may omit final warning/cache counts if the process died before storing those fields.

These checks assume roots and their parent directories are writable only by trusted local processes. Filesystem changes racing between checks and path-based operating-system calls cannot be entirely eliminated by this portable implementation. A deployment should isolate writable mounts and treat disk-level damage, stale backups and out-of-band output mutations as operator recovery events.

## Cost and cache contracts

The original Stage 01 prompt/batch/reconstruction and provider-specific usage mechanisms are reused. Optional review is off by default. Preflight reconstructs batch plans locally and estimates translation requests and input/output tokens using the selected configured pricing. Estimates exclude retry costs, additional review costs and cache discounts. There are no hardcoded prices. Configurable prices use exact decimal strings, currency, source and an effective date.

Before dispatch, a single transaction checks the job snapshot cap and the current global monthly cap, and inserts a durable reservation. The UTC dispatch date determines the monthly accounting period. Historical or reserved unknown costs block a relevant configured limit. The reservation remains outstanding across crashes and becomes an uncertain settlement for interrupted work. Failed requests, retries, provider-reported tokens (including cached/reasoning), estimated, calculated and reported money, and separately supplied independently reconciled billing evidence are recorded. Unknown amounts, counts and crash duration are null. Request counts include recovered reservations. A validated successful batch and settlement are committed in the same transaction, keeping recovery idempotent. Explicit retry authorization is required for ambiguous metered attempts. A retry may explicitly refresh the budget, pricing or request allowance while preserving the original model/provider and prior authorization evidence.

Provider charges can exceed estimates. Budgets govern local reservations and admission based on available evidence. Currency conversion and direct provider-billing account reconciliation are deferred. The owner can record externally reconciled billing evidence with source and amount to resolve uncertainty. Daily/monthly totals use UTC. A completed-item average is reported only when all calculated costs for that completed item and the selected completion period are available in a consistent currency. The average excludes incomplete items and lists unknown counts.

Batch data is authenticated-encrypted in SQLite. Stage 01 keys incorporate input hashes, provider/model/configuration, prompt/timing/context and full request identity, plus the recovery job ID for explicit reprocessing. Cache inspection exposes counts and encrypted byte size only. New dispatch stops at a 256 MiB cache threshold, with a bounded in-flight overshoot. Cleanup is an explicit operation and refused while recoverable or active jobs need batches. It deletes only SQLite cache entries. SQLite may retain free pages for reuse. A fully cancelled job explicitly retried after cache cleanup can require regeneration. No cleanup endpoint deletes any media or subtitle file.

## Backup and restore

Stop the backend before running the maintenance CLI. Use a private destination outside Git, with an independently backed up vault key. The default sanitized backup excludes session digests, credentials, key verifier and private batch content. Full recovery backups opt in to encrypted credentials/cache, which remain ciphertext. Neither backup contains the vault key or plaintext secrets, but other metadata is private.

```powershell
.\.venv\Scripts\python.exe -m script_backend.maintenance backup C:\Private\ScriptData C:\Private\script-backup.sqlite3
.\.venv\Scripts\python.exe -m script_backend.maintenance backup C:\Private\ScriptData C:\Private\script-full.sqlite3 --include-encrypted
.\.venv\Scripts\python.exe -m script_backend.maintenance restore C:\Private\script-full.sqlite3 C:\Private\ScriptRestore
```

The maintenance utility acquires the worker lock, uses SQLite's backup interface, validates integrity on restore and refuses to overwrite an existing database. The backed-up database is a consistent SQLite snapshot, independent of the subtitle filesystem. Keep enhanced outputs independently if desired. Set SCRIPT_DATA_DIR to the new directory and use the matching original encryption key for a full backup. Restored queued work awaits fresh approval. Startup reconciles unfinished work and recorded intents. Sessions are invalidated in backups. If the key is irrecoverable, restore a sanitized copy with a new key and re-enter provider credentials. Previously encrypted cache and credentials are irrecoverable, and old job snapshots may require a newly authorized job. Keep an offline copy of the original database and reconcile provider charges and outputs made after the backup before authorizing further work. See [Python SQLite backup API](https://docs.python.org/3/library/sqlite3.html#sqlite3.Connection.backup).

## Versioned HTTP API

All paths below are prefixed with /api/v1. Operations use JSON. Default list page size is 50, maximum 100, with offset. Scope preflight returns at most 20 pairs per request. Mutation request bodies allow only documented fields. Body size is capped at 64 KiB. Money amounts serialize as decimal strings. The OpenAPI document is generated from the application's actual routes and typed contracts.

| Method and path | Contract |
| --- | --- |
| GET /health, /ready | Liveness, API version and storage/lifespan readiness, public |
| POST /auth/session | owner_token and returns token and expires_at |
| GET, DELETE /auth/session | Session role/status and revocation |
| GET, PUT /settings | Read all settings or update suffix, concurrency (1–4), review, timing, max_requests, batch_size and context_cues |
| PUT /processing-mode | mode (manual/automatic), allow_paid for automatic metered policy |
| GET, PUT /budget | Currency, optional per-job and monthly decimal limits. null means no limit, zero means zero budget |
| GET /providers | Independent provider configuration and credential_present |
| PUT /providers/{id} | Configure/update/disable by enabled field with kind, optional manual model, endpoint, timeout and adapter options |
| PUT, DELETE /providers/{id}/credential | Write secret or revoke all stored versions |
| POST /providers/{id}/models | Explicit, paginated metadata discovery without generation |
| POST /providers/{id}/connection-test | Explicit non-generation metadata check |
| PUT, DELETE /selection | Set provider_id/model explicitly or clear active selection |
| GET /pricing, PUT /pricing/{id}?model=... | List or configure versioned price evidence |
| GET /scopes | Trusted registered scopes and pair IDs |
| GET /scopes/{id}/preflight | Local estimates with optional acknowledge_unmatched, offset and limit |
| POST /jobs | scope_id, approved, optional allow_paid, reprocess and acknowledge_unmatched. Returns accepted job IDs with HTTP 202 |
| GET /jobs | Page of job summaries |
| GET /jobs/{id} | Job state, provider/model, scope, authorization, budget, options, receipt and bounded transition/authorization history |
| GET /jobs/{id}/progress | Compact progress/state and updated timestamp. Supports If-None-Match with ETag and HTTP 304 |
| POST /jobs/{id}/{action} | cancel or pause with {}, resume or retry with approved=true, with optional allow_uncertain, refresh_budget, refresh_pricing, max_requests |
| GET /history | Page of completed, cancelled and failed jobs |
| GET /usage | period=all/day/month, optionally job_id. Returns unknown-aware usage, spending reservations, uncertainty and evidence-based averages |
| GET /usage/records | Bounded per-request reservation, usage record and uncertain status |
| PUT /usage/records/{id}/billing | currency, amount, source of independently reconciled owner-supplied evidence |
| GET, DELETE /cache | Inspect counts/bytes or remove cache entries when safe |

The existing engine codes include configuration, unauthorized, cancelled, timeout, connection, authentication, rate_limit, quota, unavailable, unsupported, invalid_response, invalid_subtitle, incompatible_subtitles, source_discrepancy, budget, request_limit, duplicate and output. Backend-specific codes include authentication_required, invalid_request, not_found, http_error, request_too_large, not_ready, storage_unavailable, conflict, internal_error, provider_unavailable, missing_prerequisites, source_changed, generated_subtitle_source, invalid_transition, uncertain_charge_authorization, cache_in_use and publication_unverified. Transition events also use mode_changed, restart_authorization, restored_backup and interrupted. Error payload has the shape {"error":{"code":"duplicate","parameters":{}}}. Missing/invalid sessions return 401. Valid owners without the necessary processing approval receive 403. Invalid input returns 422, state/resource conflicts use 409, and temporary storage unavailability returns 503. API error and progress codes are intended for translation in both existing frontend dictionaries.

The provider kinds are openai, deepseek, gemini, openrouter, openai-compatible and ollama. No model identifier is bundled. Provider discovery and connection tests require explicit POST and do not imply inference entitlement or model quality.

## Stage 05 frontend mapping

| V3.4 surface | Backend destination |
| --- | --- |
| AI Engine page and provider cards | /providers, /providers/{id}/credential, /models, /connection-test and /selection. Retain manual identifier entry and display credential presence only. |
| Settings automation and file/translation preferences | /settings, /processing-mode, /budget. Roots are server-controlled. Discovery switches will connect to Stage 03/04 services. |
| Episode/season/series/movie actions | /scopes, /scopes/{id}/preflight and POST /jobs using trusted IDs. Scope population belongs to the catalog integration. |
| Queue and useQueue/useWorkspace | /jobs and action endpoints. Use compact progress with ETag, and stop polling terminal jobs. |
| History, UsagePanel and usage.service | /history, /usage, /usage/records, /pricing and /budget. Monetary values retain unknown and evidence distinctions. |
| Notifications, Logs and localization | Job event/state/error codes, safe progress updates and session/error status. |
| subtitle.service and workspace.service | Retain existing service boundaries and replace simulated operations in Stage 05. |

The approved V3.4 frontend, localization files and simulation are unchanged. The earlier preview uses fallback and automatic defaults and approximate costs. Integration must use the Stage 01/02 authorization, timing and accounting policies.

## Stage 05.02 provider configuration update

Provider `connection-test` accepts a proposed Provider body plus optional write-only secret. It resolves any saved credential only at its original kind/base and calls existing non-inference discovery/authentication endpoints. Successful evidence is signed and valid for five minutes. PUT `/providers/{id}` accepts verification and optional secret in one transaction, binding the test to the exact settings and prior credential reference. The legacy credential replacement PUT is superseded by this draft flow. DELETE credential and safe disable remain available offline. Selection uses the saved model. The backend retains the provider network policy, isolated vault and persistent checks; inference is explicitly unverified by these tests.

## Stage 05.03 atomic engine settings

PUT `/settings/engine` accepts the validated budget, review/timing/batch/context/request-limit preferences, optional selected provider draft and verification proof, optional provider pricing, and explicit selection changes. The service reuses the same provider configuration validation, encrypted credential writing, budget and selection logic inside one SQLite transaction. A missing or stale provider proof or invalid model/pricing rolls back the entire submitted update. Unchanged provider settings can be omitted for unrelated preferences. Separate existing provider credentials and model configurations persist independently. Test/discovery still uses non-inference provider endpoints and never establishes translation capability.

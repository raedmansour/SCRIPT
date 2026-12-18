# SCRIPT — Stage 04 | Live Discovery & Automation

**Offline engineering verification passed. Owner acceptance is pending. Live service/provider compatibility and cinematic translation quality remain unverified.**

Accepted baseline dbb1f95. [Automation architecture and API reference](stage04-automation.md) and [shared implementation guide](../IMPLEMENTATION_GUIDE.md) document the handoff. Stage 04 is limited to discovery, scheduling, authorization and the durable job lifecycle. The approved V3.4 frontend remains byte-for-byte unchanged.

## A — Architecture and existing components reused

Added a native watcher, bounded hint queue, incremental evidence reconciler, one durable scheduler, trusted scope admission service and authenticated typed automation APIs. Reused the Stage 03 catalog and safe integration client, Stage 02 SQLite/vault/owner authentication/worker/ledger, and Stage 01 engine, adapters, validation, cache and no-overwrite publication.

Schema migration 8 adds automation settings, scheduler state, metadata work summaries, persistent notification queue, discovery observations and first-ready history, explicit subtitle choices, admission history, known output suffixes, job priority/retry state, automatic mode request revision and provider cooldowns. One OS worker ownership lock covers both processing and scheduler lifespan. No external queue, database service or additional AI model is required.

**Status** — implemented and tested in the isolated local environment.

## B — Live discovery and event reconciliation

Watchdog 6.0.0 supplies native filesystem notifications over authorized input roots. Create, change, rename and removal hints for sidecars are coalesced per directory. The dispatcher and directory queue have capacity limits, event overflow causes catch-up reconciliation, and reads do not trigger discovery loops. A changed candidate is checked using repeated stat observations and post-read validation. Generated outputs and known suffix revisions are excluded as original sources.

Known media changes refresh affected catalog files. Local stat fallback avoids rehashing unchanged signatures. Media file association uses stable catalog identifiers, verified mapped paths and media stat fingerprints. Longest matching media stem and same-stem version ambiguity prevent silent cross-title selection. New-media notifications trigger work-specific authoritative GETs. Read-only 404 handling can mark a work unavailable. Live fallback collection probes retrieve only Sonarr/Radarr work summaries first and refresh changed IDs. Temporary integration errors retain the prior catalog.

Sonarr/Radarr authenticated notification contracts were checked against the official Connect documentation and webhook source. Dedicated header or Basic credentials are separate from owner authentication. An event never provides trusted subtitle paths. Bazarr's local downloaded sidecars drive discovery, and the existing read-only metadata integration remains available. No Bazarr acquisition webhook is invoked. See [Sonarr Connect](https://wiki.servarr.com/sonarr/settings#connect), [Radarr Connect](https://wiki.servarr.com/radarr/settings#connect), [Sonarr webhook configuration source](https://raw.githubusercontent.com/Sonarr/Sonarr/develop/src/NzbDrone.Core/Notifications/Webhook/WebhookSettings.cs) and [Bazarr webhooks](https://wiki.bazarr.media/Additional-Configuration/Webhooks/).

Deterministic tests covered separate subtitle arrivals, incomplete writes, rename/removal, overlapping filename stems, duplicate hints/notification replays, unknown-media notifications, a collection probe, and generated-output exclusion. The real Windows watcher detected sidecars published by rename and stopped cleanly twice. One targeted mock new-media event detected subtitles already present when the new media first entered the catalog.

**Status** — native Windows file discovery verified locally. Integration requests and webhook payloads were tested with mocks. Live Sonarr/Radarr/Bazarr delivery, Linux/inotify, Docker mounts and network filesystem event reliability are unverified. Stability evidence reduces incomplete-file risk but cannot establish that a writer which pauses for a long interval is finished.

## C — Periodic scanning and scheduler behavior

Implemented live discovery, periodic full reconciliation and startup scan switches independently. The default backup scan is six hours in minutes. The live stat fallback defaults to 60 seconds, with a separate lightweight metadata probe defaulting to 15 minutes. All intervals are configurable and persisted. Explicit scan requests queue/coalesce and do not authorize inference. Last attempt, last success, next due time, progress, errors and interrupted scan recovery are durable.

An operation lock serializes full scans, targeted synchronization and trusted admission operations. Native event collection continues while scanning, and the processing worker uses its separate bounded pool. Failed service syncs preserve valid catalog records, expose errors and recover on later successful reconciliation. The mock outage and restart tests passed. Unchanged state checks skip repeated subtitle reads.

The real smoke kept a five-hour periodic interval and a one-hour local stat fallback. Native events found new Arabic and English sidecars in about two seconds and admitted a newly eligible automatic job without waiting for those intervals.

**Status** — implemented and tested with fake scheduler clock and real local service lifecycle. Full-size library throughput and mount-specific fallback behavior remain unverified.

## D — Manual processing and trusted scope admission

Fresh installations are manual. Discovery and explicit scans update eligibility without inference. The new scope preview and admission APIs resolve existing server-owned library IDs, with explicit support for episode, season, series, movie and collection scopes. The scope result includes eligible and status counts, optional preflight estimate evidence, accepted job IDs and skipped/blocked item groups. Source pair confirmation, selected provider/model, current file association, current stat identity, source digest, trusted roots, reprocessing permission and applicable budget are checked.

The same approved payload and request ID returns the existing durable result. Changing the payload under one idempotency key returns a conflict. Shared episode files deduplicate within a scope. Simultaneous manual and automatic attempts were tested and produced exactly one job. Existing enhanced inputs skip by default, and stale/unverified outputs require explicit reprocess authorization. The catalog-owned scopes require the new trusted admission API.

The tests covered all five scope types, shared file relationships, idempotency replay/conflict, manual approval of backlog, and changing source bytes before execution. The latter blocked the affected job without a provider request. The real smoke kept a discovered manual pair ready with no mock AI requests until the owner explicitly submitted the scope action.

**Status** — implemented and exercised through the mock catalog and actual local HTTP API. Scope mapping in the live library and frontend controls remain Stage 05 integration/qualification work.

## E — Automatic processing and backlog protection

Automatic mode requires explicit approval, an active provider/model, server inference capability, and valid configured pricing for metered work. If neither a job nor a monthly cap is configured, the owner must explicitly acknowledge unlimited spending. A read-only catalog and filesystem baseline precedes enabling the policy. The policy epoch, provider fingerprint, pricing, budget and relevant engine configuration are persisted.

Automatic admission requires genuine post-baseline missing-to-complete evidence in the same catalog/media context, or a first observed new import with corroborated post-policy event and media/source timestamp evidence. Backlog, unchanged scans, startup observations, reconnection, ambiguous tracks and stale/enhanced outputs do not grant authorization. First ready history persists per media identity. Manual discoveries remain backlog after returning to automatic mode. Current configuration and policy epoch are verified on admission and before new dispatch. The mode request revision prevents a slow earlier enable request from overriding a newer manual-mode instruction.

Switching to manual stops further automatic dispatch commitments. Undispatched queued automatic jobs become awaiting-authorization; active jobs receive a hold command. Already committed requests may finish and their usage/cache are preserved. An in-flight mock switch test confirmed exactly one completed batch before holding the job. Explicit owner resume finished two additional batches with the earlier cached batch reused. Provider/budget/price changes invalidate the automatic policy for later requests until explicit re-enable. Stage 02 recovery holds interrupted/queued automatic work after restart. Restarted discovery establishes a conservative baseline rather than granting new authorization.

The two earlier Stage 02 automatic policy test fixtures were updated to supply synthetic pricing and explicit unlimited-budget acknowledgement. This reflects the authorized Stage 04 policy tightening. Their original manual/backlog/restart assertions still pass.

**Status** — implemented and tested offline, including a real local filesystem arrival in automatic mode with a mock provider. Live provider pricing, availability and entitlement are unverified.

## F — Subtitle selection, concurrency and retry

Explicit Arabic/English selection persists the candidate filename and SHA-256 digest by trusted catalog file ID. Forced, invalid and generated outputs are rejected. A valid explicit SDH choice is permitted while deterministic default ranking still prefers complete non-SDH candidates. Modified/removed choices invalidate instead of silently switching. Clearing a choice restores deterministic ranking. Tests covered multiple candidates, forced rejection, persistent selections, replacement and clearing.

The existing global worker limit is configurable 1–4, default one. Additional per-provider caps control new claims. Queue priority is explicit and stable ordering uses priority, creation time and job ID. A test executed two distinct mock jobs concurrently and measured peak concurrent requests of two, with a further claim blocked. No unbounded worker creation was introduced.

Existing bounded Stage 01 targeted retries remain. New durable transient job retry scheduling uses configurable base interval, bounded count, backoff and Retry-After where supplied. Per-provider cooldowns prevent new claims/reservations during a cooldown. Authentication/quota/configuration/missing prerequisites and budget failures remain held or failed. Malformed replies still follow Stage 01 validation and bounded batch attempts. A retryable rate limit deferred a job and preserved retry/cooldown state across restart. An uncertain paid timeout stayed failed and explicit retry without charge acknowledgement was rejected. Unsupported or speculative retries do not occur. Existing pause/resume/cancel and validated cache reuse regressions passed.

**Status** — implemented and offline verified. Real provider-specific quota, latency and shared-account rate limits are not measured. Limits/cooldowns operate on configured provider identifiers.

## G — Spending and duplicates

Scanning, discovery and preflight never invoke inference. Preflight is local, includes translation-batch estimates, and does not include optional review cost or retries. Capped metered catalog admission checks the first-batch estimate against job/monthly budget evidence without committing spending. Unavailable pricing and zero-budget fixtures blocked admission with no mock provider call. The actual worker still makes atomic durable reservations before every dispatch, using Stage 02 accounting, and verifies dispatch authorization a second time before calling the adapter.

Persistent request IDs, per-pair duplicate checks, output identity, source hashes, first-ready evidence, and a single automation operation lock prevent repeated event admissions. Completed/stale enhanced outputs never auto-reprocess, and explicit catalog requests cannot use raw client paths. Existing engine validation, shared ledger, compact batches, review-off defaults and atomic cache settlement remain. Unresolved paid reservations and unknown costs remain durable/unknown. Spending controls are local estimates and cannot ensure exact provider billing. An acknowledged, already committed provider call may be charged even when a later owner action holds or cancels the job.

**Status** — implemented and tested offline, including concurrent reservations in the Stage 02 regression, concurrent catalog requests, unknown pricing, exhaustion, uncertain charges and cached progress recovery. No real provider charges or billing evidence were generated.

## H — Persistence, restart and APIs

The scheduler, mode, policy, discovery evidence and choices, durable media notifications, admission histories, retry/cooldown state, jobs and usage share versioned SQLite storage. Startup revalidates stored catalog/file evidence, resumes read-only reconciliation and keeps old automatic jobs on hold. Shutdown cancels the metadata scheduler and native watcher and then closes the existing job manager at safe boundaries. The prior storage lock also prevents duplicate background schedulers for a single data directory.

The generated API has 45 paths and 54 operations. New routes support automation settings/status/history, explicit scans, scope previews/admissions/history, subtitle selection, separately authenticated media webhooks, job priority, and retry/status details through existing progress responses. Existing job and usage APIs are preserved. Management uses the owner's bearer session, with dedicated service tokens limited to notification intake. The authenticated webhook HTTP test accepted supported header/Basic credentials and rejected their use as owner management credentials. See [the API table](stage04-automation.md#versioned-http-api).

**Status** — implemented and tested through real local server startup, authenticated HTTP, native discovery and restart; external TLS and actual mounted-volume behavior remain deployment qualification.

## I — Verification, performance and frontend protection

| Verification | Result |
| --- | --- |
| New Stage 04 automation suite | 20 passed |
| Existing Stage 03 integration suite | 5 passed |
| Existing Stage 02 backend suite | 18 passed |
| Existing Stage 01 engine suite | 30 passed |
| Frontend workspace suite | 20 passed |
| English/Arabic localization parity | 374 matching keys |
| TypeScript | Passed |
| Vite production build | Passed (1,714 modules) |
| Protected frontend comparison against dbb1f95 | No differences |
| pip dependency consistency | Passed |
| Real local HTTP and native filesystem discovery smoke | Passed |
| Temporary original subtitle bytes before/after | Identical |

The automated tests used temporary files/databases, deterministic clock fixtures, synthetic subtitles, mock media responses and mock provider responses. The Stage 01 regression retains its previous local supplied fixture check. The HTTPX TestClient emitted the existing non-fatal Starlette dependency deprecation warning. No new benchmark or external inference was performed.

Real Windows native smoke, latest completed run:

| Observation | Measurement |
| --- | ---: |
| First backend startup | 391 ms |
| Periodic interval | 300 minutes |
| Local stat fallback interval | 3,600 seconds |
| Arabic arrival to missing-English state | 2,172 ms |
| English arrival to manual ready state | 2,141 ms |
| Both new automatic sidecars to automatic queue admission | 2,360 ms |
| Manual discovery requests before approval | 0 |
| Successful mocked processing requests | 2 |
| Mock media metadata requests | 7 |
| Native events / coalesced / dropped | 6 / 2 / 0 |
| Evidence checks / unchanged checks / parse operations | 24 / 8 / 11 |
| Automatic admissions | 1 |
| Peak concurrent mock requests in separate parallel test | 2 |
| Idle CPU time over two seconds, rounded | 0 ms |
| Process working set, including smoke harness | 74.7 MiB |
| SQLite file after fixture processing | 286,720 bytes (280 KiB) |
| First graceful shutdown | 218 ms |
| Restart startup | 93 ms |
| Restart shutdown | 172 ms |
| Restart-created backlog pair | Ready, no additional mock inference |
| Native watcher after both shutdowns | Disabled |

There were two separate completed NOIR outputs, each on an explicitly authorized synthetic manual/automatic job. The originals were byte-for-byte unchanged. No extra output or request was created on restart. The idle figures are a small workload snapshot and do not predict sustained resource use.

Watchdog 6.0.0 is the only added dependency and is pinned in requirements-backend.txt. Its installed package directory measured roughly 471 KB including compiled Python files in the isolated environment. The existing local SQLite journal guard remains in place. There is no Redis, external database, secondary queue service or model download.

Reproduce locally using the isolated Python interpreter:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests/engine -v
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests/backend -v
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests/integrations -v
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests/automation -v
.\.venv\Scripts\python.exe -X utf8 -m tests.automation.smoke
npm test
npm run typecheck
npm run build
```

**Status** — all stated local verification passed. Real providers, real media services, actual library roots and deployment storage were excluded from the run.

## J — Remaining risks and Stage 05 readiness

| Area | Status |
| --- | --- |
| Native watcher in actual deployment | Windows disposable-directory verification complete. Linux/Docker/network-mount event reliability remains unverified. |
| Real media integrations and webhook payload variants | Read-only contract implementation and mock tests complete. Installed service/version/network qualification remains open. |
| File stability and trusted roots | Quiet stat evidence, validation and expected inputs are enforced. A paused writer and check/use races under untrusted directory modification remain residual risks. |
| Discovery of unusual naming/versions | Ambiguous, forced-only and changed selections fail safely. Alternate source conventions still require real-library qualification. |
| Stale outputs and automatic policy | Prior complete media is conservatively excluded from auto-admission. Explicit owner reprocessing applies. |
| Capacity and consumption | Bounded queues, request counts, concurrency and cache reuse implemented. Long-running large-library capacity and real provider billing/limits are unmeasured. |
| Deployment authentication/storage | Existing loopback owner/session policy and independent webhook tokens are implemented. TLS deployment, Windows ACLs, mount qualification, key rotation and external access remain subsequent work. |
| Frontend integration | Contracts and V3.4 control mapping are documented. Stage 05 owns actual wiring and missing controls. |
| Live AI translation quality | Unverified. No new paid provider trial was authorized. |

No paid API call, cloud subtitle transmission, live media service configuration change, actual media library modification, new AI model download, frontend integration or redesign, Docker deployment or GitHub publication occurred.

The report accompanies the requested local Stage 04 Git checkpoint.

**STOP — Await owner review.**

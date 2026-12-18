# SCRIPT — Stage 03 | Media Integrations

**Offline engineering verification passed. Owner acceptance pending. Live integrations remain unverified.**

Baseline 5ad8483. The read-only media catalog and authenticated API foundation are implemented. See [integration architecture and API contract](stage03-integrations.md) and [shared handoff](../IMPLEMENTATION_GUIDE.md).

## A — Architecture and reuse

Reused Stage 02 FastAPI lifecycle, authenticated routes, SQLite migrations and transaction infrastructure, Fernet key, Stage 01 HTTP transport, SRT parser, alignment, input hashes and filesystem controls. Added media_client, catalog, media_subtitles and catalog_api modules. No new dependency was required. Synchronization is explicit and one service at a time. No jobs or processing authorizations are created by catalog operations.

## B — Sonarr

Implemented read-only system status, series, per-series episodes and episode files through API v3. Series, season, episode and file identifiers are retained, including absolute episode number and monitored metadata. Episode file association supports multiple episodes sharing one file, season zero specials and anime numbering. Changed or removed files are reconciled on successful sync. Missing files do not qualify. Mocked test covers multiple seasons, shared file and removal. The actual Sonarr installation and API version matrix were not contacted.

## C — Radarr

Implemented read-only system status, movies and associated movie files through API v3. Movie IDs and external metadata distinguish duplicate titles. Multiple returned versions remain candidates and prevent automatic selection. Movie upgrades, removals and replacements use the service association and refreshed filesystem evidence. Mocked movie listing and synchronization passed. Live version behavior, alternate-edition integration and real upgrades remain unverified.

## D — Bazarr

Implemented read-only metadata for known Sonarr series in ID batches and paginated movie results. Language, missing subtitle and forced/HI fields are retained when reported. There is a separate configured Bazarr path mapping diagnostic. Actual file presence and readability are determined by local discovery. Bazarr metadata is advisory and version-specific. No subtitle search, download, extraction or settings change is invoked. Mocked metadata and pagination passed. No live Bazarr instance or complete version compatibility was verified.

## E — Catalog, identity and path mapping

Migration 7 provides integration configuration, media works/items/files, episode/file links and Bazarr metadata. Season grouping is derived from catalog relationships. Candidate subtitles and pair evidence are retained in the associated file row. Successful service snapshots update changed records and associations, and removed records become unavailable. A partial service error preserves prior catalog data. Media identity uses service-qualified IDs and trusted file associations. Candidate IDs incorporate source fingerprints, file ID and filesystem stat evidence.

Windows and POSIX/Docker path sources map to trusted SCRIPT roots by longest component prefix. Traversal, symlink/reparse components and device-boundary violations fail. Missing or inaccessible files receive diagnostic states. The tests covered longest prefix, Windows mapping, missing files, traversal, synthetic reparse-component rejection and catalog persistence/restart. An actual Windows junction was not recreated in Stage 03. The Stage 02 security assumption about trusted directory writers remains relevant.

Configuration currently supports one instance per service kind. Reused external IDs on a different server require identity reconciliation. Catalog rows retain remote paths privately in SQLite. Runtime secrets and catalogs remain outside Git.

## F — Subtitle discovery and enhanced outputs

Discovery checks only sidecars associated with the trusted media stem in the media directory. Recognizes Arabic and English aliases, forced and SDH/HI indicators, external UTF-8 SRT and common unsupported formats. Prefers the unique complete non-SDH candidate. Equally ranked candidates are ambiguous and forced-only tracks remain ineligible. Stage 01 language/timing validation runs without inference.

Recognizes configured suffix/NOIR revisions and reconciles receipt content digests and input fingerprints. Mock fixtures covered unique selection, ambiguity, forced/SDH preference, external unverified output, verified output and stale output after source mutation. Original subtitle bytes were compared before/after synchronization. Video contents were never opened. Unrelated stems, unusual naming and explicit candidate choice require future work.

## G — Eligibility and scope preparation

Implemented explicit status fields and previews for individual episode/movie items, season, entire work and selected collections of work/item IDs. Shared files deduplicate eligible pair identities. Previews retain total item and state counts, skip enhanced items by default and allow an explicit reprocessing preview. Preview response authorization is always false. No scope preview is implicitly registered for Stage 02 job admission. Discovery and synchronization never authorized or enqueued work. A later trusted admission adapter must resolve current catalog evidence into Stage 02 scopes and revalidate paths/fingerprints before processing.

## H — API, synchronization and efficiency

Authenticated versioned routes cover independent integrations, connection testing, mappings, explicit sync, catalog list/detail, seasons/items, subtitles, enhanced status and scope previews. The status response includes persisted success/error/version and progress. API bodies are typed and list responses are paginated. The documented current official API contracts were reviewed before implementation. See [Sonarr](https://sonarr.tv/docs/api/), [Radarr](https://radarr.video/docs/api/), [Bazarr episodes](https://github.com/morpheus65535/bazarr/blob/master/bazarr/api/episodes/episodes.py) and [Bazarr movies](https://github.com/morpheus65535/bazarr/blob/master/bazarr/api/movies/movies.py).

Outbound metadata requests are GET-only with bounded timeout, response length, request count and one transient retry. Configuration endpoints are explicitly allowed at the server, with local address enforcement for DNS results. Key ciphertext is bound to service and URL. The same vault key and isolated credentials are reused. Partial failures retain cached metadata and report an error. Initial complete catalog retrieval still performs sequential per-work requests. No automatic scanning, polling or discovery scheduler exists.

Real local Uvicorn HTTP smoke test with a temporary database and mocked Sonarr returned authenticated catalog responses, rejected unauthenticated management, synchronized one series and produced an empty processing queue. It made four mock GET metadata requests and zero AI requests.

## I — Regression verification and resources

| Verification | Result |
| --- | --- |
| New integration tests | 5 passed |
| Stage 02 backend tests | 18 passed |
| Stage 01 engine tests | 30 passed |
| Existing frontend tests | 20 passed |
| Localization parity | 374 matching Arabic/English keys |
| TypeScript and production build | Passed |
| Protected frontend comparison | Byte-for-byte unchanged |
| Actual loopback backend smoke with mocked catalog | Passed |
| Original synthetic sidecars | Byte-for-byte preserved |

The Stage 02 regression initially detected a local-date versus UTC-date pricing mismatch around midnight. The price effective-date validation and test fixtures now consistently use UTC, matching the engine. The rerun passed all 18 backend tests.

Smoke run measured approximately 297 ms startup, 172 ms graceful shutdown and a 196,608-byte SQLite database for the small synthetic catalog. The existing backend smoke with the expanded schema measured about 66.6 MiB working set. These small mock workloads do not represent full-library scale. No extra dependency, model, media content or production service was introduced. TestClient emitted the existing dependency deprecation warning.

## J — Remaining risks and Stage 04 readiness

| Area | Status |
| --- | --- |
| Sonarr/Radarr/Bazarr live compatibility and version-specific fields | Unverified. Official API source review and mocks only. |
| Catalog and scope foundation | Implemented and tested offline. No authorization or automatic scheduling. |
| Filesystem mappings and candidate recognition | Implemented with trusted-root and reparse checks. Real library layouts, uncommon sidecars, out-of-band races and alternate editions require deployment qualification. |
| Explicit subtitle track selection | Candidate ranking and ambiguity are implemented. Selection persistence and UI controls are deferred. |
| Large libraries | Bounded requests, incremental storage and pagination implemented. Large-library performance and broader version contract coverage remain unverified. |
| Stage 02 deployment security | Prior TLS, filesystem ACL, key rotation and network risks remain. |
| Stage 04 | Event reconciliation, periodic scanning, automatic eligibility admission and trusted scope registration still need implementation. |
| Stage 05 | Existing frontend remains unchanged. Mapping, candidate and preview controls are documented for later integration. |

No live service contacts, paid calls, cloud subtitle transmission, translation, subtitle acquisition, actual media library access, automatic processing, frontend integration/redesign, Docker deployment or GitHub publication occurred. The Stage 01 live translation-quality gate remains unverified.

**STOP — Await owner review.**

# Stage 03 — Media integration architecture

Stage 03 extends the existing authenticated FastAPI backend with explicit, read-only catalog synchronization. It reuses the database, encrypted vault, HTTP transport, filesystem validation and subtitle parser/alignment. A catalog preview never registers Stage 02 jobs or grants authorization. Stage 04/05 can consume the server-owned results after implementing admission workflows.

## Configuration and network boundary

Set SCRIPT_INTEGRATION_ENDPOINTS to comma-delimited exact local service bases, including an optional reverse-proxy base path. Configure each of sonarr, radarr and bazarr independently via the authenticated integration API. Credentials are write-only, encrypted with the Stage 02 Fernet key and bound to service/base URL. Removing a credential or changing the URL invalidates its reference. The sanitized backup removes integration ciphertext. Full backup retains encrypted credentials.

Only explicitly allowed HTTP(S) bases are accepted. Every DNS answer must resolve to loopback, RFC1918 or IPv6 ULA, and connections use the validated numeric address with TLS verification for HTTPS. This supports configured Docker service names. HTTP over an authorized local network carries the integration key in a request header and depends on the trusted network boundary. HTTPS is preferred. Redirects, proxies, arbitrary outbound routes, cloud inference and service mutation are excluded. The transport uses GET exclusively, a 15-second per-request deadline, a 16 MB response cap, at most one transient retry and a 10,000-request synchronization ceiling. A single integration sync can run at once. The automation layer schedules discovery and refreshes.

Sonarr v3 API (including current Sonarr v4 deployments) supplies system/status, series, episode by seriesId, and episodefile by seriesId. Radarr v3 API supplies system/status, movie and moviefile by movieId. Bazarr supplies system/status, episodes by batches of known seriesid[] and paginated movies. The selected official references are [Sonarr API](https://sonarr.tv/docs/api/), [Sonarr OpenAPI](https://github.com/Sonarr/Sonarr/blob/develop/src/Sonarr.Api.V3/openapi.json), [Radarr API](https://radarr.video/docs/api/), [Bazarr episodes implementation](https://github.com/morpheus65535/bazarr/blob/master/bazarr/api/episodes/episodes.py) and [Bazarr movies implementation](https://github.com/morpheus65535/bazarr/blob/master/bazarr/api/movies/movies.py). Bazarr requires series/episode IDs for episode metadata. There is no assumption that all versions expose identical subtitle fields.

## Catalog and filesystem

Migration 7 adds independent integrations, media works, media items, media files, item/file associations and Bazarr availability metadata. Season groups derive from persistent episode relationships. Service-qualified external IDs distinguish titles and associate multi-episode files without filename-based media identity. The catalog uses a single configured instance per service type. A server replacement with reused external IDs requires owner reconciliation before relying on older catalog associations. Per-service synchronization stages a complete snapshot and commits only successful updates. Unchanged rows and relationships are retained, missing items become unavailable, partial failures preserve the last catalog with error status. Explicit synchronization reports current work count and total.

Mapping accepts Windows or POSIX source prefixes, including Docker-style paths, and absolute SCRIPT destinations within server-controlled roots. The longest matching prefix wins, with Windows case-insensitive path semantics. Prefixes operate on path components. Traversal, link/reparse paths and cross-device boundaries fail. Video/audio are inspected with filesystem metadata only. External subtitle discovery is limited to the media file's parent directory and matching filename stem. SRT is parsed using Stage 01. Recognized additional formats are reported but ineligible. Arabic/English aliases, forced flags and SDH/HI indicators affect ranking. Multiple equally suitable tracks remain ambiguous. Complete non-SDH tracks rank first and forced-only tracks do not qualify. Pair evidence consists of real SRT fingerprints, media identity and timing/language validation. Media stat identity is included in candidate IDs. Multiple Radarr file versions remain ambiguous until selection.

NOIR and the configured suffix, including revisions, are recognized. Existing receipt path and content hashes distinguish verified, stale and unverified output. Original files are opened read-only and never replaced. Candidate records and output metadata live with the associated media-file record as bounded-by-directory JSON. Bazarr language, path and missing-track metadata is advisory. It never makes a nonexistent SRT eligible, and Bazarr mappings are checked for diagnostics.

Scope previews accept catalog work IDs, item IDs, an optional season and explicit reprocess preference. The preview includes item status counts, eligible unique file pair IDs and an authorization flag always false. Shared multi-episode files are deduplicated. The pair list is capped at 100 with total count, and a scope is capped at 5,000 items. Each mapped directory is listed once per sync, with a 10,000-entry limit and at most 100 candidate records per file. Exceeding a limit blocks selection. Scope previews are distinct from Stage 02 job scopes and reflect the last successful sync. Future admission must verify current file associations and fingerprints.

## API contracts

All operations below use authenticated /api/v1 routes. Catalog list endpoints support offset and limit up to 100. JSON input schemas forbid extra fields.

| Method/path | Purpose |
| --- | --- |
| GET /integrations | Independent configuration, credential presence, connection status, last sync, error and progress |
| PUT /integrations/{kind} | URL, enabled, mappings array of source/destination, optional secret and remove_credential |
| POST /integrations/{kind}/connection-test | Explicit GET system status |
| POST /integrations/{kind}/sync | Explicit read-only synchronization |
| GET /library/series | Series metadata |
| GET /library/movies | Movie metadata |
| GET /library/works/{id}/seasons | Derived season counts |
| GET /library/works/{id}/items | Episodes or movie items, optional season filter |
| GET /library/items/{id} | Item, associated files, candidates, eligibility and Bazarr hints |
| POST /library/scope-preview | work_ids, item_ids, season and reprocess |

Status codes include media-unavailable, arabic-missing, english-missing, both-missing, unsupported-format, ambiguous, incompatible, path-mapping-required, unsafe-media-path, ready, already-enhanced, enhanced-stale, output-unverified and catalog-stale. Integration errors use stable codes including integration_missing_prerequisites, integration_authentication, integration_http_error, integration_invalid_response, integration_partial_response, unsafe_integration_endpoint, integration_identity_mismatch, integration_duplicate_identity, duplicate_mapping, integration_request_limit, synchronization_busy and synchronization_interrupted. Existing Stage 02 error handling applies.

## Frontend handoff

Connect the existing integration.service and Integrations page to configuration, explicit test and sync status. Path mapping controls and normalized error display are needed. library.service, useLibrary, TVShows, Movies, SeriesDetails and MovieDetails can consume server-owned library IDs, seasons, items, subtitle state and file candidates. The existing media actions need scope preview and season-level control, ambiguous candidates need explicit selection controls and enhanced-state indicators should show verified/stale/unverified evidence. Keep V3.4 Midnight Blue styling, existing bilingual dictionaries and service-layer boundaries. Stage 05 owns frontend integration.

## Limitations and next stage

The integration currently supports one instance of each service. Service IDs from unrelated replacement instances need reconciliation. Catalog media file associations rely on the service's own identifiers and trusted local paths. The portable filesystem validation retains Stage 02's check/use race limitation under untrusted directory writers. Subtitle sidecars with unrelated stems, alternate naming/plugin conventions and metadata without a reliable local association remain unavailable or ambiguous. Supported embedded text tracks can be extracted through Subtitle Details. Bazarr metadata version-specific fields and large-library behavior need live qualification. Snapshot retrieval is explicit; per-work requests are sequential and updates are incremental in SQLite, but network retrieval still walks the configured library.

## Stage 05.02 update

The owner-authorized media draft workflow supersedes the earlier mandatory environment allowlist for ordinary integration setup. POST `/integrations/{kind}/connection-test` accepts `url`, optional write-only `secret`, and explicit `authorized: true`; a GET-only service status check returns version and a five-minute signed `verification`. PUT `/integrations/{kind}` accepts the same URL/key with verification, enabled state and optional mappings. Only a verified save commits new connection settings. Existing credentials are reused only for the same service/base. Safe disabling, credential deletion and mapping-only changes remain available offline. New enabled saves synchronize read-only and preserve prior catalog data on failed retrieval. DNS/socket validation, local network allowlist by address class, TLS, fixed request paths, redirect refusal and credential isolation apply at every request. Existing trusted internal bootstrap allowlists are retained for lower-level callers.

Without a matching mapping, a native absolute path is accepted only if it passes the existing trusted root, traversal, device and symlink/reparse checks. Metadata and path access remain distinct. Catalog item file views include the service-reported path for authenticated diagnostics. A trusted root is still a host/container operator setting. Matching Docker paths can remove the mapping requirement.

## Stage 05.03 local connection and artwork update

An authenticated POST `/integrations/{kind}/connection-test` explicitly authorizes the exact draft and no checkbox is required. Identity and non-inference connectivity are validated before minting the existing short-lived proof; new saves enable automatically. Saved credentials are masked in the client, reused only for the matching destination, and remain encrypted when a service is disabled. Existing disabled services can be re-enabled after validation and read-only synchronization. Each configuration response includes a real catalog count, status, last successful time and bounded synchronization metrics. `/automation/refresh` returns actual completion/failure and catalog totals; per-work refresh targets the existing catalog ID. Unavailable paths and unassociated media items are separately counted without falsely classifying subtitles missing.

Catalog works now record whether the source service advertises poster artwork. GET `/library/works/{id}/poster` is authenticated, validates the existing available catalog ID, and fetches only the fixed `/api/v3/mediacover/{id}/poster-250.jpg` from the configured Sonarr or Radarr endpoint with its scoped key. It accepts a bounded JPEG, rejects redirects and uses a 64-entry 15-minute cache. No remote artwork URL is followed. Trusted roots remain host-controlled; `/settings/roots` displays them without changing the security boundary.

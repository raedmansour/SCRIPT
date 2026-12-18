# SCRIPT — Stage 01 | Subtitle Intelligence Engine

**Engineering status — PASS on offline verification. Live AI translation quality — unverified.**

Stage 01 implements the independent subtitle intelligence engine and its contracts. The owner approved progressing after Stage 00 and 00.01 failed the cinematic-Arabic quality gate. Their evidence and acceptance thresholds remain intact. No new model benchmark, paid inference, cloud subtitle transmission, full-episode generation, media integration, deployment or frontend redesign was performed.

Baseline Git checkpoint `bbedaf1`. See [engine architecture and integration contracts](stage01-engine.md) and [updated shared handoff](../IMPLEMENTATION_GUIDE.md).

## A — Existing components reused

Reviewed the existing README, design and implementation handoff, V3.4 frontend routes/services/hooks, Stage 00/00.01 harnesses, findings, preserved evidence and Git state before implementation. The earlier benchmark's verified UTF-8 SRT handling, timeline formulas, overlap group model, conservative attribution rules, two-line 48-character formatting, 20-character/second review threshold, contextual separation, and deterministic reconstruction principles inform the new reusable package. The supplied source pair and established 12 dialogue anchors are reused solely in deterministic local tests. Benchmark scripts, artifacts, sample judgments and reports remain intact. The reusable implementation has no dependence on benchmark-specific inference, private fixed episode paths, or any model name.

## B — Engine architecture and implementation

The working `script_engine` package uses Python standard library interfaces and can be embedded by the future backend. The `SubtitleEngine.process` entry point performs authorization, input hashing and SRT validation, alignment, target planning and context, bounded batch generation, structured validation, usage accounting and deterministic reconstruction. Adapters and transport are injectable. The result returns an output receipt with SHA-256/cue count/input fingerprint, timeline and discrepancies, preserved/unattributed/withheld cue IDs, reading-speed and overlap warnings, usage, and cache reuse. The engine explicitly marks quality as unverified. Stable normalized errors are available for future UI localization.

Files are organized by contracts, providers, HTTP transport, error handling, parsing, alignment, context and reconstruction, usage, storage, and orchestration. See the [module responsibilities and flow](stage01-engine.md#entry-points-and-boundaries).

## C — Provider and model-selection support

| Provider | Generation adapter | Discovery/connection | Verification |
| --- | --- | --- | --- |
| OpenAI | Chat Completions | Model list | Mocked contract passed |
| DeepSeek | Chat Completions | Model list | Mocked contract passed |
| Google Gemini | Native GenerateContent | Paginated compatible models | Mocked contract passed |
| OpenRouter | Chat Completions | Key check and model list | Mocked contract passed |
| Custom OpenAI-compatible endpoint | Configurable Chat Completions | Model list if supported; manual identifier allowed | Mocked contract passed |
| Ollama (optional) | Native local chat | Local tags | Mocked contract passed |

Official provider API documentation was checked before implementation and is linked in [provider contracts](stage01-engine.md#provider-contracts). Independent configurations allow simultaneous providers, explicit active selection, manual identifiers and independently resolved opaque credential references. No provider or model is selected by default. Authentication failures, unsupported endpoints, quota, rate limits, unavailable service, malformed responses, timeouts and cancellation are normalized. Secrets and remote bodies are excluded from engine errors and transport representations. No automatic provider/model change is performed. OpenRouter fallback is disabled, explicit upstream pinning is available and auto-model selectors are rejected. All network tests use mocks, including the explicit connection operations. Inference entitlement, real credentials, models' supported parameters, actual usage and provider availability are unverified against live services.

## D — Translation and context preparation

English is the primary semantic reference. Existing Arabic is supplementary context and an explicit retain candidate when conservatively attributable. Prompts specify natural Modern Standard Arabic, faithful meaning, register, profanity, humor, sarcasm, idioms, cultural references and sexual innuendo, correct speakers and names, no censorship or amplification, no unsupported speech and no SDH. The target and nearby context are separated in JSON, with independent system instructions and fixed provider configuration. Existing Arabic that cannot safely be attributed is preserved and identified under Arabic authority. Candidate dialogue uses stable IDs and explicit translate/keep/uncertain decisions. Optional review is off by default. Output validation rejects unsafe structural changes, missing/duplicate/reordered IDs, extra fields, speaker-turn loss and unacceptable line breaks/length. Long suspect duplicate dialogue is rejected, and reading-speed excesses are flagged.

These controls are based on the earlier failure modes, including semantic errors, misaligned dialogue, and over-preservation of inaccurate Arabic. No mock-generated text can establish actual translation fidelity, MSA, tone, name/speaker correctness or professional cinematic quality. A later quality trial must still pass the owner's linguistic and structural requirements.

## E — Timing and alignment

All three explicit strategies were exercised on synthetic fixtures. English authority is the default, with English cue IDs/timestamps. The converted strategy preserves English segmentation and applies the inverse validated transform with deterministic nearest-millisecond rounding. Arabic authority preserves the original Arabic structure/timestamps, making corrections only to conservatively attributable cues. Recognizable pure non-dialogue cues are intentionally excluded and recorded. Every engine decision uses source-owned structure. The overlap graph exposes 1:1, split, merged, many-to-many and unmatched groups, with explicit discrepancy records. Opposite-source unmatched dialogue blocks processing unless acknowledged by the trusted caller. Unsafe pair identity, low agreement or unsupported conversion fails before generation.

Local verification of the actual supplied Sopranos source pair, using the benchmark's verified anchors:

| Measurement | Result |
| --- | ---: |
| Arabic cues | 775 |
| English cues | 786 |
| Arabic to English timeline scale | 1.0427083333333333 |
| Offset | −69.736458 ms |
| Maximum anchor residual | 2,036.159 ms |
| Arabic cue match ratio | 96.00% |
| English cue match ratio | 99.87% |
| Unmatched source cue records | 32 (31 Arabic, 1 English) |
| Conservative eligible Arabic attributions | 452 |
| Valid converted English cues | 786, zero new overlaps |
| First converted interval | `00:01:54,267 --> 00:01:55,346` |

The deterministic start-event correlation also recovered the expected frame-rate scale given trusted pair identity (independent of the anchors), with estimated offset −81.999 ms. Attribution eligibility reflects the new engine's temporal/speaker rules, and is not a count of semantically verified corrections. The matched groups can contain further semantic discrepancies; unmatched records do not exhaust translation differences. No real dialogue left the workspace and no video synchronization or playback was tested.

## F — Cost optimization and usage accounting

Contiguous target batches, bounded adjacent context, glossary data and stable system prefix reduce repeated prompt content. Default batch size is eight, context two on each side, review disabled. Configurable input/output/request limits and bounded retries restrict dispatch. Prompt caching is compatible with supported implicit provider caching. Local completed-batch cache provides deterministic reuse, invalidation on changes or explicit reprocessing, and recovery without successful batch repetition. Private file cache entries are checksummed and revalidated. Failed requests and retries are metered when usage exists. The provider-neutral ledger tracks selected/resolved model and provider, tokens, cached input, reasoning, retry and request counts, duration, estimated and calculated costs, reported monetary cost, and independent billing evidence. Prices are configurable by currency, source and effective date. Unknown usage, cache breakdowns and prices remain explicit. Job/month admission atomically includes outstanding estimates. Unknown relevant historical cost blocks limited paid dispatch, and uncertain failure estimates remain reserved in accounting until reconciled. Local estimates cannot guarantee exact billing. No production billing data was generated or queried.

## G — Processing authorization and output safety

Manual is the engine's default, with no processing authorization unless explicitly issued. Automatic mode requires enablement and a specific newly eligible pair. Discovery, scan and backlog triggers cannot independently authorize inference. Episode, season, series, movie and collection scopes are provided as trusted, caller-expanded contracts. Every job carries its own ID, pair, scope, provider/model authorization, cancellation and progress. Metered calls and reprocessing require distinct authorization. Duplicate job claims prevent concurrent duplicate processing within a shared engine registry. The source/configuration fingerprint supports cache and duplicate detection. Original subtitles are only read and are hash-checked again before output publication. A separate `.ar.NOIR.srt` file is published atomically and an authorized reprocess uses a numbered revision. Unsafe names, path components, existing output and partial or failed validation cannot authorize replacement. Synthetic outputs were created only in test temporary directories and cleaned up.

## H — Automated verification and regression results

| Command | Result |
| --- | --- |
| `python -X utf8 -m unittest discover -s tests/engine -v` | PASS — 30 tests |
| `npm.cmd run test` | PASS — 20 domain checks, localization parity across 374 keys |
| `npm.cmd run typecheck` | PASS |
| `npm.cmd run build` | PASS — Vite production build |

The engine tests cover each adapter, configuration/model isolation, discovery and credential redaction; timeout/cancellation without network, quota/rate limit and retry bounds, malformed responses and ID/shape restrictions; SRT round trips, actual local source alignment, all three synthetic timing strategies, split/merge/ambiguity, reading constraints, unmatched speech acknowledgement, instruction-like dialogue isolation; authorization, output preservation, safe naming, no-overwrite, reprocessing, atomic-write failure and source mutation; batch recovery and config invalidation; unknown usage/pricing, calculation and outstanding budget reservations. An initial Windows hardlink publication failure exposed a filesystem compatibility issue during testing. The Windows path now uses atomic no-replace rename and the POSIX path uses exclusive hardlink creation. The regression suite passed after that correction. No live API calls were made. The sole real-subtitle fixture runs only local parsing, alignment, timing conversion and byte preservation, never provider calls or enhanced file generation.

## I — Frontend preservation and resource usage

The existing V3.4 Midnight Blue UI, bilingual implementation, routes, interactions and assets remain unchanged. All 95 protected baseline files matched their stored SHA-256 hashes before the authorized append-only handoff document update. The remaining 94 protected files and the original handoff document prefix match exactly. Existing frontend regression commands passed. The [Stage 05 mapping](stage01-engine.md#stage-05-frontend-integration-mapping) identifies reuse of AI Engine settings, current provider/model text input, budget and usage surfaces, manual/automation controls, media actions and service layer, as well as gaps in discovery, OpenRouter and custom endpoints, timing choice, scope admission and real usage. The preview's old fallback/automatic defaults and timing text must be reconciled when wiring it to the actual engine, and are untouched in this stage.

Original source evidence (SHA-256):

| Source | Bytes | SHA-256 |
| --- | ---: | --- |
| Arabic | 83,385 | `9220d97ad71a28824a23af222f5e1576af91731c8e8ec7f5b631694f008d31d4` |
| English | 56,645 | `6aff00255c28609dca3fbe102b8ec3d7c5642eb4c9e98c723ce84af38926320b` |

No Ollama installation, model downloads, model deletions, duplicated project snapshot, package installation or third-party engine dependency. The external Ollama store still totals 26,868,714,115 logical bytes, identical to the previous stage's recorded size. At the final verification snapshot C: had approximately 287.57 GB free and E: 761.27 GB free (prior stage end C: 288.36 GB, E: 761.27 GB). No isolated Stage 01 starting disk measurement was taken, and disk changes between snapshots cannot be attributed exclusively to SCRIPT. Engine and test source files totaled approximately 128 KB, excluding documentation and generated Python bytecode. Private source subtitles, benchmarking outputs, model weights, cache files, dependency and build directories are excluded from Git. The existing frontend build was executed for regression verification only.

## J — Remaining risks and Stage 02 readiness

**Stage 01 engineering implementation is complete and ready for owner review. Actual translation quality remains pending owner-authorized live-provider evaluation.** Neither the prior failed local models nor synthetic fixture results qualify as accepted cinematic translation. Structural constraints cannot establish fidelity or reliably classify slang, dialect, tone, sarcasm, embedded source disagreements or all SDH. Short mismatched versions and nonlinear drift require stronger identity/evidence or manual intervention. The converted timeline requires independent confirmation against the intended video. Reading-speed warnings need owner quality review. Custom and official endpoints may differ in model features and aliases. Provider capabilities are documentation-verified and mock-tested, with no live contract proof. Budget controls use estimates, potential unreported charges and incomplete billing; enforce durable reservations and reconcile actual usage later. POSIX publication support must be tested on actual deployment storage.

Stage 02 can integrate the engine with durable settings, secure credential references, trusted scoped paths, persistent job/usage/authorization and duplicate state, API and progress contracts. Shared in-process state is currently sufficient to test the engine; it is not a production scheduler, secret store or cross-process persistence mechanism. The owner must later authorize any real paid provider-quality test or cloud transmission. Full playback verification, backend deployment, Docker, media discovery/integrations, frontend connection, production authentication and scheduler behavior are outside Stage 01.

The local Git checkpoint contains the new engine, mock tests and Stage 01 documentation. Existing private benchmark evidence and source files remain local. No GitHub publication was performed. Stage 02 has not begun. Stop here for owner review.

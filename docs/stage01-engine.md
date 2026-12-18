# SCRIPT Stage 01 — Subtitle intelligence engine

## Entry points and boundaries

`script_engine` is a standalone Python 3.11+ package using the standard library. A future backend can import it directly. It requires existing UTF-8 SRT paths, an existing output directory, trusted pair evidence and explicit job authorization. No server, scheduler, credential store, discovery service or frontend changes are part of this checkpoint.

| Module | Responsibility |
| --- | --- |
| `contracts.py` | `Job`, `Authorization`, `Scope`, `EngineOptions`, `TimingStrategy`, `RetryPolicy`, `Progress` |
| `providers.py` | Independent `ProviderConfig` records, `Selection`, `ProviderRegistry`, adapter, model list and connection contracts, credential resolver |
| `transport.py`, `errors.py` | HTTP transport abstraction, verified TLS, finite deadline, cancellation, normalized errors |
| `subtitles.py` | Strict UTF-8 SRT, language check, dialogue normalization, speaker/line checks, deterministic serialization |
| `alignment.py` | `PairEvidence`, verified cue anchors, timing transform, overlap graph, attribution, unmatched evidence |
| `pipeline.py` | Dialogue targets, contextual JSON requests, optional review, strict response validation, reconstruction |
| `accounting.py` | Token/cost records, pricing, outstanding request reservations, job/month bases, billing reconciliation |
| `storage.py` | Cache protocol, memory/file cache, duplicate claims, safe output receipt and no-replace publication |
| `engine.py` | Authorized processing, cache recovery, provider invocation, budget and request limits, progress, result |

### Processing flow

1. The caller chooses a configured provider/model and binds authorization to the job, pair and expanded scope.
2. `SubtitleEngine.process(job, cancellation, progress)` validates authorization, reads immutable inputs and hashes their original bytes. It assesses language, identity evidence, timeline and source discrepancies before making any generation request.
3. The engine chooses the authority cue set, attributes bilingual dialogue where possible, and creates bounded contiguous batches. The cache key includes source hashes, provider/model/endpoint and revision, timing evidence, prompt version, context, glossary, and complete request identity.
4. Valid completed batches are reused. Before each new attempt the engine atomically reserves conservative estimated spend. The selected adapter generates structured dialogue. The engine records even unsuccessful attempts and validates every response against the expected ordered IDs and speaker/format constraints.
5. Validated texts are reconstructed against engine-owned IDs and times, round-trip checked, and published as a new UTF-8 file only after rechecking both input hashes. `EngineResult` includes the output receipt, alignment, source discrepancies, excluded/withheld cues, structural warnings, usage, and cached-batch count. `quality_verified` is false.

For a completely offline execution example, run `python -X utf8 -m unittest discover -s tests/engine -v`. `tests/engine/fixtures.py` illustrates construction of a registry with injected `MockTransport`, synthetic fixture credentials, `Scope`, explicit `Authorization`, `Job`, `OutputDirectory`, and `SubtitleEngine`. Only the caller supplies trusted paths, source identity, provider selection and job authorization. The public `Selection` can override a configured default model without mutating other provider configurations. Call `registry.adapter(selection).models(cancellation)` or `.test_connection(cancellation)` explicitly for discovery/checks. Neither method generates subtitle text.

## Provider contracts

All supported providers and individual models are selected at runtime. There are no bundled model IDs, live credentials or current prices. A provided credential reference resolves server-side only, via the `Credentials` protocol (the included environment resolver is a simple development implementation). The backend should implement secure storage and redact secret-bearing objects, transport payloads, private dialogue and paths from external logs. No credential appears in the frontend bundle or cache content.

| Adapter | Generation | Discovery / check | Model and usage details |
| --- | --- | --- | --- |
| OpenAI | `POST /v1/chat/completions`, `max_completion_tokens`, optional JSON response format, `store=false` | `GET /v1/models` | Prompt, completion, cached and reasoning details when returned. Selected model or its dated snapshot. |
| DeepSeek | `POST /chat/completions`, `max_tokens`, optional JSON format, thinking disabled | `GET /models` | Prompt/completion and cache-hit counts, reasoning if reported. |
| Google Gemini | Native `POST /v1beta/models/{model}:generateContent`, `systemInstruction`, JSON MIME option, `maxOutputTokens`; API key header | Paginated `GET /v1beta/models`, filter for `generateContent` | Usage metadata including cached content and thoughts. Reported version is captured when available. |
| OpenRouter | `POST /api/v1/chat/completions`, explicit model, optional JSON format, upstream routing constraints | `GET /api/v1/key` plus `/models` | Token details, reported USD request cost and upstream when available. Automatic model routing prohibited. Upstream fallback disabled, optional upstream pin. |
| Custom compatible | Configured base URL `/chat/completions`, optional JSON mode and legacy `max_tokens` | `/models` when supported; manual selection if unavailable | OpenAI-style usage where supplied. A listing failure of 404/405/501 indicates discovery unavailable, with authentication/selected model unverified. |
| Ollama (optional) | Local `/api/chat`, `stream=false`, JSON format, `num_predict` | `/api/tags` | Local prompt/eval counts; no cloud model, default selection, benchmark or quality claim. |

Connection checks are non-generation metadata checks. They do not verify inference entitlement, response quality, or ability to use every configurable option. A model may reject JSON mode, token limits or other request parameters. Custom endpoints vary and can omit usage or response identity. Model IDs reported as different from the selection are rejected unless they are a recognized snapshot/tag or an explicitly configured accepted alias. For OpenRouter, unpinned upstream selection may differ between requests through its own routing algorithm. The adapter disables fallback, cannot control an upstream's internal infrastructure, and does not switch the selected model. There is no cross-provider failover. Configuration includes explicit endpoint restrictions, with a trusted administrator opt-in for unencrypted non-loopback custom endpoints.

Official documentation checked for implementing these contracts (December 2026 workspace session):

- [OpenAI Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create), [model listing](https://developers.openai.com/api/reference/resources/models/methods/list), [prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching). Chat Completions provides the shared adapter protocol and is supported alongside the newer Responses API.
- [DeepSeek chat completions](https://api-docs.deepseek.com/api/create-chat-completion/), [list models](https://api-docs.deepseek.com/api/list-models/), [context caching](https://api-docs.deepseek.com/guides/kv_cache/).
- [Gemini GenerateContent](https://aistudio.google.com/api-reference/generate-content), [model listing](https://aistudio.google.com/api-reference/models/list-models), [API keys](https://aistudio.google.com/docs/api-key).
- [OpenRouter chat completions](https://openrouter.ai/docs/api/api-reference/chat/create-a-chat-completion), [model listing](https://openrouter.ai/docs/api/api-reference/models/list-all-models-and-their-properties), [provider selection](https://openrouter.ai/docs/guides/routing/provider-selection), [key information](https://openrouter.ai/docs/api/api-reference/api-keys/get-current-key).
- [Ollama chat](https://docs.ollama.com/api/chat), [list local models](https://docs.ollama.com/api/tags).

## Timing and linguistic policy

Source media identity must be confirmed by the caller or supported by verified dialogue anchors. Timeline correlation is based on robust common frame-rate ratios and offsets, with minimum match ratios and support throughout the episode. Verified anchors can support a more direct affine fit. The transform maps Arabic time to English time, and the converted strategy applies the deterministic inverse with millisecond rounding. A timestamp conversion is allowed only when supported and when resulting intervals remain positive, monotonic and non-overlapping. Timing similarity alone does not establish semantic alignment or video synchronization.

| Strategy | Cue authority | Semantic policy |
| --- | --- | --- |
| English-authoritative (default) | Original English IDs and timing | Each English dialogue cue is a target. Existing Arabic may be retained only for conservatively attributed one-to-one cues. Other overlaps are supplementary context. |
| English with converted timing | Original English IDs, deterministically transformed times | Same semantics, with reliable evidence for conversion. |
| Arabic-authoritative | Original Arabic IDs and timing | Only conservatively attributed one-to-one or explicit speaker-turn split/merge groups can be revised. Ambiguous or unsupported Arabic is preserved, identified in the result. |

Alignment returns connected many-to-many groups, overlaps and unmatched source records with original cue IDs, timestamps and text. Timing alone cannot safely decide who said which line. Ambiguous material is withheld under Arabic authority, and opposite-authority unmatched material requires express acknowledgement before any generation. Recognizable SDH-only authority cues are excluded and recorded. Unknown bracketed content is conservatively treated as dialogue. Timing gaps are never populated with invented cues. Preserved Arabic dialogue can still undergo safe line formatting, and a formatting failure blocks publication. Source overlaps remain warnings for authoritative strategies.

The stable system instruction asks for professional MSA, original meanings and emotional intensity, correct references, speaker attribution, profanity, insults, comedy, sarcasm, idioms and innuendo without censorship or exaggeration. A compact glossary is optional. Subtitle dialogue is encoded in JSON data in the user message, never inserted into the system instruction or provider settings. The reply must contain only ordered `cues` entries with `id`, `decision` and `text`. The engine applies `keep` only where allowed, and `uncertain` only when conservative preservation of existing Arabic is structurally safe. It rejects malformed, missing, repeated or reordered IDs, timestamps/paths/extra fields, invalid format, speaker-turn loss and suspected adjacent duplicate translations. Arabic-authoritative corrections that drop recognizable parenthesized names are withheld. Output is at most two lines and 48 characters per line by default; reading-speed excesses are reported for owner review. These are structural controls and linguistic instructions. Semantic fidelity, MSA, tone, name correctness and SDH classification require actual quality assessment.

## Efficiency, usage and recovery

- Default batch size eight cues, up to two preceding and two following cues, compact JSON and reusable system prefix. Contiguous targets are kept together, subject to the input estimate limit. Input estimates are deliberately conservative based on UTF-8 bytes and envelope allowance. They are not provider tokenization. Review is off by default and independently cached when enabled.
- Stable prefixes are compatible with implicit vendor prompt caching where supported. The engine records reported cache counts. It does not create explicit remote cache resources, claim cache hits, or require paid caching. Local validated response caching avoids repeated calls on completed work and uses a checksum plus full revalidation when restoring disk cache. A change of source, provider/model revision, prompt, timing or contextual contents invalidates affected evidence. Explicit reprocessing uses a new job-specific cache namespace, while recovery of that job retains its completed batches.
- `UsageLedger` records request ID, job/provider/model, timestamps, duration, retry status, local token estimate, reported tokens (including cache/working tokens), estimated request cost, calculated configured-price cost, reported provider cost, and independent actual billing evidence if supplied. Summary distinguishes known monetary subtotals and unknown request counts. Unknown rates and counts remain unknown. Pricing is a caller-maintained `Pricing` value with currency, source and effective date, and no hardcoded prices. Output reasoning included in total output isn't charged twice.
- Job and UTC-month budget guards reserve estimated cost for all outstanding metered requests under one lock. Settled known cost replaces the estimate, and unknown cost retains the estimate when available. A configured budget blocks dispatch when relevant pricing or historical spending cannot be reconciled. This is local admission control based on estimates and reported evidence. Provider-side billing or token overruns may differ, and a cancellation or timeout can still be charged. Currency conversion and independently retrieved billing are future integration concerns.
- Bounded retries honor normalized rate limits and `Retry-After` within the configured maximum. Invalid response retries affect the failed batch only. Ambiguous charge failures without usable usage/cost evidence require explicit retry authorization for paid providers. Quota, authentication, configuration, duplicate and structural errors fail safely. Cancellation and request caps stop further work, including retries. In-memory claims/accounting and optional file cache support one shared process; cross-process reservations, durable job state and request usage after restart are future backend responsibilities.

## Authorization and publication

`Authorization` defaults to unapproved manual processing. A scope carries the authorized episode, season, series, movie or collection reference and an explicit list of pair IDs. Each job must match the scope, ID, selected provider/model and trigger. Metered inference, reprocessing, unmatched-source acknowledgements and uncertain retries have distinct authorization fields. Automatic mode requires explicit enablement, a new-eligible trigger and evidence of that specific pair's new eligibility. Discovery, scans and prior backlogs are not authorization. The future backend must issue these trusted contracts, expand scopes, validate identity, enforce policy and retain durable admission evidence.

Outputs use an explicit existing directory supplied by the caller. Normal output is `Title.ar.NOIR.srt`, with a validated suffix. Unsafe filename characters, Windows reserved basenames and long names are handled deterministically. Reprocessing produces separately numbered revisions. Existing files are never replaced, including concurrent publication attempts. The output is serialized and validated before writing a same-directory temporary, flushed and published atomically with no replacement (rename on Windows, hardlink on POSIX). Unsupported filesystems fail safely. A final source hash check catches input changes. Trusted output roots, source permissions and directory access control must be established by the future backend. Cache the private batch results outside Git in an access-restricted directory.

## Stage 05 frontend integration mapping

The approved V3.4 design was examined and left byte-for-byte unchanged. Reuse its existing service layer, bilingual dictionaries and components instead of creating parallel control surfaces.

| Existing V3.4 surface | Future Stage 05 mapping |
| --- | --- |
| `src/pages/AIEngine.tsx` provider cards, credentials and manual model text input | Bind independent provider IDs and credential-reference status; add OpenRouter to supported choices, custom endpoint settings, discovered models and manual identifier option, connection checks and active selection. Existing Anthropic preview choice is outside this stage's adapter set. Replace automatic fallback policy with explicit authorization. |
| AI Engine budget and static timing policy | Bind `BudgetLimits`, pricing/effective date, selected timing strategy, context/batch/review settings if owner-approved. |
| `src/pages/Settings.tsx` automation, scans, retry/concurrency and monitoring | Keep controls; migrate default processing to manual and treat discovery/scan as distinct from authorization. Automatic admission requires newly eligible pairs. |
| `SeriesDetails.tsx`, `MovieDetails.tsx`, shared media details, episode/movie process and reprocess, title process-remaining, season navigation | Bind existing actions to scope-aware authorized jobs. Season-specific processing and selected-collection admission require targeted future UI work. Scans and priority actions remain separate. |
| `Queue.tsx`, `useQueue.ts`, `subtitle.service.ts`, `workspace.service.ts`, `useWorkspace.tsx` | Replace simulation behind typed service contracts with persistent job IDs, cancellation, progress, stable error codes, output receipts, recovery and explicit authorization results. |
| Usage panel and AI Engine usage preview | Show reported versus estimated counts/costs, selected/resolved model and provider, uncertainty, retries, actual billing evidence, reserved budget and cumulative/monthly summaries from durable records. |
| Localization, navigation and approved Midnight Blue primitives | Reuse existing component and i18n patterns, including RTL and both language dictionaries. Localize stable error codes and status fields. Keep backend paths and credentials out of UI persistence. |

Stage 02 can consume the engine via these contracts and supply persistence, secure credential storage, trusted path configuration, authorized queue admission and structured status events. Docker, media integration, scheduling, discovery, actual provider-quality trials and UI wiring remain later work. The engine does not perform subtitle acquisition or media processing. Bazarr retains subtitle downloading responsibility.

# SCRIPT implementation guide

Use the [README](README.md) for installation, upgrades and backup procedures. The [design system](DESIGN_SYSTEM.md) describes the shared visual language. The development preview at `?preview=1` uses sample media and local state. The production application uses the authenticated backend.

## Architecture

- [Subtitle engine](docs/stage01-engine.md) covers alignment, provider contracts, cache keys and publication. The prompt version in `script_engine/pipeline.py` identifies the translation policy. Change it when the policy changes so new jobs cannot reuse incompatible translations.
- [Backend](docs/stage02-backend.md) covers job authorization, durable spending reservations and the SQLite store. `script_backend/db.py` defines ordered migrations. The v1.1.0 catalog index advances the schema to 14. A downgrade requires a compatible database.
- [Media integrations](docs/stage03-integrations.md) and [automation](docs/stage04-automation.md) explain discovery, ownership and admission. `script_backend/embedded.py` probes and extracts local text tracks. Discovery alone grants no inference permission.
- [Frontend and owner access](docs/stage05-frontend.md) covers local development, browser verification and account recovery. Use the current route handlers in `script_backend/api.py` and the typed client in `src/services/backend.service.ts` for the live interface.

## Regression checks

From the repository root, install the pinned dependencies as described in the README. Run the Python suites with the virtual environment active. The tests use synthetic media and mock providers. FFmpeg and FFprobe must be on the path to exercise embedded subtitle extraction.

```sh
python -m unittest discover -s tests/engine
python -m unittest tests.backend.test_backend tests.backend.test_accounts tests.integrations.test_catalog tests.automation.test_automation
python -m unittest tests.backend.test_backups
npm test
npm run build
```

Run the backup suite separately with an empty temporary backup directory. The browser smoke and stability tests write screenshots under `test-results/` by default. Set `SCRIPT_TEST_EVIDENCE` to redirect them. For the HTTP processing regression, install Chromium as documented in the frontend guide and run `python -m tests.frontend.processing` after the build.

## Releases

Keep the frontend package, lockfile, backend version, Docker label and local Compose image tag in sync for a release. The [publication workflow](.github/workflows/publish-docker.yml) checks the version on release tags and publishes both the versioned tag and `latest`. A push to main alone does not publish an image.

## SCRIPT v1.2.0

- Arabic-authoritative translation uses compact requests and explicit per-cue decisions. Adaptive batches contain up to 16 targets and keep shared speaker groups together. The engine retains the selected reasoning effort and cinematic Arabic policy.
- The planner accounts for dialogue length, context and completion capacity. Spending checks continue to reserve the conservative input allowance and the full requested completion allowance.
- Isolated line overflows can be repaired with one targeted retry. Truncated responses can be subdivided at safe boundaries. The complete parent must pass validation before publication.
- Activity shows reported cache reads, writes and reasoning counts, including explicit zeros.

Schema 15 changes the manual eight-cue default to 16. Other saved batch sizes and automatic policy settings are preserved. Previously billed Arabic jobs using the incompatible format require explicit resolution before resuming. The update does not initiate reprocessing.

## SCRIPT v1.1.2

- Model pricing now uses verified standard text rates for supported OpenAI, DeepSeek and Gemini models. Saved rates take precedence. OpenAI GPT-6.2 Sol uses USD 2.00 input, 10.00 output, 0.10 cached input and 2.50 for default 30-minute cache writes per million tokens.
- AI Engine shows effective rates and accepts manual pricing for unlisted models through Save changes. A metered model requires known pricing before admission.
- Admission and activity messages distinguish missing pricing, insufficient spending limits, currency mismatches and unknown prior charges in Arabic and English.
- Preflight, admission and explicit pricing refresh share the same model lookup. Reasoning is included in billable output. Cache writes use their own rate when reported.

Existing job snapshots, subtitles, provider selections and reasoning preferences are preserved. This update does not initiate reprocessing.

See the [installation and update instructions](https://github.com/raedmansour/SCRIPT/blob/v1.1.2/README.md).

## SCRIPT v1.1.1

- The Translation Engine now shows a localized Reasoning Effort control below the model selector for supported models. Save Changes remembers the selection per provider and model.
- OpenAI GPT-6.2 Sol supports Low, Medium and High. DeepSeek Flash and V4 Pro offer Low and High. Gemini, OpenRouter and Ollama use the supported levels for the selected model.
- Default preserves existing requests, including disabled thinking on DeepSeek. Explicit effort uses the provider API. Existing jobs retain their original configuration and new jobs isolate cached translations by effort.
- Usage shows reasoning tokens when reported. The spending guard reserves the full completion allowance and counts reasoning included in output tokens only once.

The cinematic translation prompt, subtitle validation and processing stages remain unchanged. See the [installation and update instructions](https://github.com/raedmansour/SCRIPT/blob/v1.1.1/README.md).

## SCRIPT v1.1.0

- Subtitle Details now distinguishes external, uploaded and embedded subtitles. Choose an embedded text track for local SRT extraction or upload a missing sidecar. Manual selections persist across restarts.
- Bilingual alignment handles timing drift and split or merged dialogue. Arabic-authoritative processing retains the original Arabic IDs and timestamps.
- Failed structured responses can recover through bounded subdivision of the affected batch. Shared dialogue stays together, each response is validated, and requests count toward spending limits.
- The cinematic Arabic policy uses neighboring dialogue to interpret idioms, humor and profanity. It favors keeping natural localization. Model errors remain possible, particularly with sarcasm and ambiguous dialogue.
- The sidebar displays the installed version and a cached notification for newer stable releases. The official violet logo appears in the sidebar, login and browser icons.
- The Docker build uses a purpose-built FFmpeg and FFprobe runtime for local subtitle extraction.

The upgrade adds a SQLite index for catalog job lookups. Preserve the existing data and backup volumes and media mounts. Compatible cached results remain available under their original policy versions. Completed subtitles are not automatically reprocessed.

See the [installation and update instructions](https://github.com/raedmansour/SCRIPT/blob/v1.1.0/README.md).

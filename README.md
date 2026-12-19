# SCRIPT — Subtitle Manager V3.4

SCRIPT is a local-first subtitle manager with an authenticated React/TypeScript frontend, a FastAPI and SQLite backend, a durable job and discovery engine, and read-only Sonarr, Radarr and Bazarr integration.

## Local Windows startup

From C:\Projects\SCRIPT, start the backend using the secure existing configuration documented in [Stage 05 architecture](docs/stage05-frontend.md#local-operation). Then open a second PowerShell and run:

```powershell
npm.cmd run dev
```

Open http://127.0.0.1:5151/. The frontend binds strictly to loopback port 5151 and proxies the internal backend on 8765. The first run creates the single owner account when local initialization has been explicitly enabled. Subsequent visits use the username/password login and optionally remember the authenticated session. Language selection is in Settings.

Existing token-authenticated installations use the local migration and password recovery command documented in the architecture. The vault encryption key is separate from the account password and must be preserved.

The initial processing mode is Manual Processing. Media roots, service endpoints and inference capability are explicitly authorized on the backend. The frontend can then configure providers/models, media integrations, path mappings, discovery, processing, and budgets. Bazarr downloads subtitles. Original files remain protected.

## Verification

```powershell
npm.cmd test
npm.cmd run typecheck
npm.cmd run build
```

Python regression and isolated browser commands are in the [Stage 05 report](docs/stage05-report.md). The production build is written to dist/. Preview uses the same strict port and real API proxy.

The previous simulated design is accessible only in Vite development mode with ?preview=1 for visual reference. Production uses backend state and respects backend spending, source and authentication checks.

## Architecture and stage history

- [Stage 01 engine](docs/stage01-engine.md)
- [Stage 02 backend](docs/stage02-backend.md)
- [Stage 03 media integrations](docs/stage03-integrations.md)
- [Stage 04 discovery and automation](docs/stage04-automation.md)
- [Stage 05 frontend and account architecture](docs/stage05-frontend.md)
- [Stage 05 report](docs/stage05-report.md)
- [Implementation handoff](IMPLEMENTATION_GUIDE.md)

# SCRIPT — Design Reference v0.3.4

A dark-only, responsive subtitle manager front end, built with React 18, TypeScript, Vite, Lucide React, Inter Variable and IBM Plex Sans Arabic (Fontsource), Radix UI and Tailwind CSS. It is a design-reference prototype, not a working AI subtitle server.

## Windows quick start

1. Extract the ZIP to a new folder (do not overwrite the older prototype).
2. Node.js 22 LTS or a compatible modern Node release must be installed.
3. Double-click `start.cmd`. The first launch installs dependencies from npm; this requires internet access. Vite opens the default browser automatically at http://127.0.0.1:5173 (or the next available port).
4. Leave the command window open. Press Ctrl+C to stop.

If using PowerShell, use the Windows command shim (no execution policy change):

```powershell
npm.cmd install
npm.cmd run dev
```

If you want to verify the source after installation:

```powershell
npm.cmd run test
npm.cmd run build
npm.cmd run preview
```

A successful build creates `dist/`. The included lockfile is the original V3.1 dependency baseline. The first `npm install` updates it for the Arabic font and removes the unused tooltip dependency. Retain the updated lockfile for reproducibility. Do not run `npm ci` until the first install has updated it.

## What to try

- Dashboard: responsive four-card overview, queue, coverage, recent activity, integrations and AI usage.
- TV Shows / Movies: grid/list, poster sizes, search, sorting, status filters; no manual subtitle import.
- Title details: seasons, Arabic/English availability, monitoring, processing and reprocessing, output detail.
- Queue: progress simulation, pause/resume, cancel, priority, retry and configurable concurrency.
- History: search, status tabs, expand a row to inspect its immutable output filename, confirm clear.
- Integrations: service URL validation, show/hide key, enable/disable and save locally. No network request is made.
- AI Engine: primary/fallback provider, model, budget and translation preferences; keys discarded, never stored.
- Settings: automation, filename suffix validation, path settings, preview reset. Scan uses mocked library and queues eligible monitored titles when automatic processing is enabled.
- Logs: level filter, search, export plain text, clear confirmation.

## Boundaries

Everything involving media discovery, API services, scheduling and processing is simulated. Manual subtitle import is intentionally absent. Bazarr supplies subtitles in production. No real subtitle output, AI call, Docker service connection, or filesystem change is performed. Sample library data is illustrative, not factual media availability. Local browser storage retains settings, jobs, history and library changes. Reset preview in Settings restores the initial state.

The backup scan timer and job progression run only while this preview tab is open. Startup scanning occurs once at preview mount; live discovery uses an explicit simulated subtitle-arrival event. Local state persists; a real server-side scheduler is not implemented. Original subtitle preservation is mandatory. No manual translation approval screen exists.

## Structure

```
src/
  pages/           11 route-level pages
  components/
    layout/        sidebar, layout, page header
    ui/            shared primitives (button, input, select, switch, dialog, etc.)
    media/         cards, library, title details
    subtitles/     history, queue rows, usage panel
  styles/          tokens, typography, globals, components, pages
  hooks/           workspace state and library/queue/settings interfaces
  services/        simulation adapters and workspace reducer
  mocks/           sample data only
  types/           domain contracts
  lib/             formatting and asset helpers
  router.tsx       hash-based navigation
  App.tsx          providers
  main.tsx         application entry
public/
  posters/         local reference artwork
  backdrops/       local reference artwork
 tests/            domain behavior checks
```

Read `DESIGN_SYSTEM.md`, `IMPLEMENTATION_GUIDE.md` and `QA_REPORT.md` before handing off to implementation. Poster artwork is cropped from the supplied visual references for private design evaluation only. Replace it with authorized media artwork before distribution. Inter, IBM Plex Sans Arabic and Lucide are installed by npm and bundled locally by Vite, not requested from a CDN at runtime.

## V3.2: English / العربية

Choose EN or عربي at the bottom of the sidebar or in Settings → Appearance. Language changes instantly without reloading the route or resetting the workspace. The default is English; the choice is persisted separately in localStorage under `script-interface-language`. Arabic uses right-to-left layouts, mirrored navigation and control directions, and localized status labels and timestamps. The English source values for filters, settings, paths and mock data remain stable. `src/locales/ar.json`, `src/locales/en.json`, `src/i18n/index.tsx`, `src/styles/sidebar.css` and `src/styles/localization.css` are the main localization/appearance files. Tooltips have been removed.

## V3.3: workflow and policy
Arabic SRT is the timing source; English SRT is a semantic/context reference only. The workflow diagram is removed from Dashboard, not the automatic-processing switch. Refresh library simulates whole-library discovery; Scan subtitles simulates a single title. AI usage is illustrative ($0.08, 12,000 input and 4,000 output tokens per completed simulated job); not model pricing. Both providers share a monthly spending limit (0 = unlimited); use the simulation switches to test outages and fallback. The ledger is independent of history. Settings export/import is preferences only, excluding credentials, integration settings and library data. Existing local state is migrated with defaults for new fields.

## V3.4: discovery and timing controls
Fresh defaults: live discovery on, backup scan every 6 hours, startup scan on, automatic processing on, 1 concurrent job, retry after 5 minutes. Existing V3.3 intervals are preserved; the obsolete Manual only value migrates to 6 hours. Preferences v1 and v2 are accepted; new exports use v2. Duration fields accept whole positive values in minutes, hours or days (maximum 365 days); concurrency accepts 1–4. Duration settings are stored in canonical minutes plus the chosen display unit.

To test live discovery: open Settings → Preview data → Simulate arrival. This makes the sample movie's missing Arabic subtitle available. With live discovery and automatic processing enabled and the movie monitored, the affected movie is queued without waiting for the periodic scan. With live discovery off, the sample becomes eligible at the next backup/manual scan. With automation off or monitoring disabled, no job is automatically queued. Reset preview restores the missing sample. Logs differentiate startup, backup, live, and manual scans. No real media server or filesystem is accessed.

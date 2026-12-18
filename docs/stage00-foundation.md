# Stage 00 foundation audit

## Frontend baseline

The actual package and reference version is **0.3.4**, with owner-facing V3.4 Live Discovery terminology. The app is a private React 18.3.1 and TypeScript 5.7.2 design prototype. Vite 6.0.5 bundles local Inter Variable and IBM Plex Sans Arabic fonts, Radix Select/Switch/Dialog, Lucide icons, CSS tokens and Tailwind 3.4.17. `src/main.tsx`, `App.tsx` and `router.tsx` establish the provider and hash router. The 11 routes comprise dashboard, TV and movie libraries and details, queue, history, settings, integrations, engine and logs. The design uses the Midnight Blue tokens, bilingual LTR/RTL, and no tooltip workflow.

Read README, implementation guide, design system, QA report, package manifest and lock, TS/Vite/PostCSS/Tailwind configs, launch script, routes, services, hooks, tests and source/asset inventory. The mock library, queue, history and settings feed the reducer. `useWorkspace` persists state in localStorage, ticks queue progress every 1.6 s and runs startup/backup scan logic while the tab is open. `library.service` and `integration.service` simulate discovery and URL validity. `subtitle.service` increments progress and generates simulated history/output metadata. `usage.service` uses fixed sample token counts and cost. `preferences.service` validates and migrates preferences. There is no demonstrated real AI inference, filesystem/media scan, API integration, scheduler, or subtitle writing in the UI. The benchmark is independent.

## Dependency and verification results

The supplied lockfile reported 0.3.4 but still referenced V3.1 dependencies, including the obsolete tooltip package, while omitting the Arabic font. Following the README, `npm.cmd install --no-audit --no-fund` reconciled that existing lock and installed 181 packages. Node v26.15.0, npm 11.21.3, Python 3.12.10, Git 2.56.0.windows.3. npm issued a script-policy warning for esbuild; the existing build works. No frontend code correction was required.

| Command | Actual result |
|---|---|
| `npm.cmd run test` | Exit 0, 20 domain tests and localization checks (374 matching keys, placeholders/interpolation/filename preservation) |
| `npm.cmd run typecheck` | Exit 0 |
| `npm.cmd run build` | Exit 0, Vite transformed 1,714 modules, produced `dist/` with CSS, JS, and both fonts in ~3.50 seconds of Vite build time |
| `python -X utf8 benchmark/verify.py` | Exit 0, alignment and strict structural rejection checks |

No inherited executable test/type/build failure observed. Historical QA's pending Windows/Vite build was resolved. Actual browser visual/keyboard behavior was not re-audited in Stage 00, so historical visual limitations remain. The documentation's original artwork permission condition remains relevant to future distribution.

## Git and preservation

The directory initially had no Git repository. Initialized `main`, excluded SRT inputs, generated dependency/build outputs, model/cache files, logs and conventional credential files. Local baseline root commit `20e3525` contains 95 project files, including updated dependency lock and exclusions. No remote was configured. No subtitle paths are tracked; all real dialogue evidence stays under ignored `benchmark/output/`. The original source, tests, reference artwork, configuration (except `.gitignore` and the stale lock) and both subtitles were fingerprinted. The initial verification found 95/95 unchanged. Final preservation verification is recorded in the final stage report.

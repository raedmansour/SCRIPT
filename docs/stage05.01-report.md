# SCRIPT Stage 05.01 — Frontend runtime stability

## Reproduction and root cause

Starting checkpoint: 068fe39. In the running owner Brave window on http://127.0.0.1:5151/, the authenticated page rendered an empty root after a hard reload. DevTools reproduced both the reported effect cleanup warning and multiple uncaught TypeError: destroy is not a function exceptions. The stack named LiveLayout and SessionGate. The owner account was already initialized.

LiveLayout at src/live/Layout.tsx originally contained:

```tsx
useEffect(()=>window.scrollTo(0,0),[location.pathname]);
```

The expression-bodied arrow returns the browser's scrollTo result. The newer Brave implementation returns a Promise. React interprets that return value as the effect's cleanup function. StrictMode runs the setup/cleanup/setup cycle, attempts to invoke the Promise, and removes the failed component subtree. The earlier production preview browser smoke used an older Chromium with a void scrollTo and did not exercise development StrictMode cleanup, so it missed this defect. SessionGate appeared in the component stack as the parent authentication gate. The two React Router future-flag messages are nonfatal upcoming API migration notices unrelated to the crash.

## Correction and lifecycle audit

- LiveLayout now uses a block-bodied effect and explicitly discards the scrollTo result. React receives undefined. StrictMode in src/main.tsx remains enabled.
- SessionGate's subscription cleanup explicitly returns void, and its initialization uses AbortController plus the existing liveness guard to cancel stale status/session fetches on unmount and StrictMode replay. The API authentication and cookie contracts are unchanged.
- ScopeDialog uses the existing keyed useRemote lifecycle for its read-only preflight. Previous preview requests cannot publish stale results after cleanup; loading and error state are displayed. Admission still uses the explicit owner confirmation and existing idempotency key.
- Reviewed each useEffect/useLayoutEffect in the integrated frontend, including useRemote's liveness guard, timer cleanup and visibility listener removal, LanguageProvider's block-bodied effects, and the legacy preview Layout and workspace timers. No other invalid cleanup return was found.
- Added a localized RuntimeBoundary using the existing Midnight Blue panel and button. Render/lifecycle failures show a recovery message and reload action instead of an empty root. Ordinary API errors retain their existing localized handling. No simulated data fallback is used.

## Verification

### Owner installation

Observed the crash and its console diagnostics in the actual initialized Brave session. Following the fix, hard-reloaded the owner app repeatedly, confirmed the session restored to the populated Dashboard, navigated to Queue and back to Dashboard, and inspected DevTools. The invalid effect-return warning and uncaught destroy exception were absent after reload and navigation. The two React Router migration warnings and a pre-existing missing favicon HTTP 404 were visible and are unrelated to runtime stability. No owner settings, account, credential, database or session reset was performed. No processing control was invoked. The owner app was left open at its Dashboard with both original servers running. The isolated restart test below avoids interrupting the owner's database process.

### Development-mode browser regression

Run `.venv/Scripts/python.exe -m tests.frontend.stability`. This runs actual Vite development mode (including React StrictMode) and an isolated local Uvicorn backend/database. The browser fixture deliberately implements a Promise-returning scrollTo, reproducing the original effect's problematic return contract on older Chromium. The test captures uncaught page exceptions and cleanup warnings, and fails on either.

The test verified fresh setup, sign-in and remembered session restoration, three consecutive reloads, two rounds of navigation through all nine top-level production routes, component mount/unmount cycles, tab closure/reopening in the same browser session, backend shutdown/restart and authenticated recovery, English and Arabic, and desktop and mobile. Observed zero uncaught exceptions and zero invalid cleanup warnings. The fixture's planned backend shutdown generates expected connection-refused proxy messages during recovery. Evidence: [English desktop](stage05.01-evidence/en-desktop.png), [English mobile](stage05.01-evidence/en-mobile.png), [Arabic desktop](stage05.01-evidence/ar-desktop.png), [Arabic mobile](stage05.01-evidence/ar-mobile.png). The real Brave console observations complement these synthetic screenshots.

The original production browser smoke remains independent. Its screenshots can be directed to a temporary folder using SCRIPT_TEST_EVIDENCE, preserving the Stage 05 baseline. A smoke fixture pause/cancel timing race was corrected by waiting for the server action response before releasing the deliberately delayed mock transport.

### Regression results

| Suite | Result |
| --- | --- |
| Engine | 30 passed |
| Backend | 24 passed |
| Integrations | 5 passed |
| Automation | 20 passed |
| Frontend workspace | 20 passed |
| Localization | 685 matching keys and placeholder parity |
| TypeScript / production build | Passed |
| Backend and automation HTTP runtime smokes | Passed |
| Stage 05.01 development lifecycle browser | Passed; zero runtime exceptions and invalid effect warnings |

The final production integration smoke passed with 228 API requests, including real fixture processing, output preservation, provider configuration, budgets and queue pause/resume/cancel/retry. An earlier attempt timed out in the mock transport synchronization after resume; the harness now waits for pause/cancel HTTP acknowledgements before releasing the mock request, and the rerun passed. No live inference, subtitle transmission, deployment or publication was performed.

Stage 06 has not begun. Stage 05.01 awaits owner acceptance.

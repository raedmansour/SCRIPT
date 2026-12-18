# QA — SCRIPT v0.3.4
Base: exact user-uploaded SCRIPT-v3.3-Workflow-Refinement(1).zip. No new dependencies.

## Passed
- TypeScript `tsc --noEmit` with existing React/TypeScript dependencies.
- 20 domain tests (14 inherited, 6 new): duration validation, v1 preference migration, v2 round trip, safe timer delay, targeted live discovery, disabled live discovery and backup scan, automation/monitoring gates, startup scan and five-day retry.
- 374 matching locale keys, placeholder parity, localization/interpolation and filename checks.
- Actual React settings rendered in isolated Chromium harness with in-memory router and storage stub: startup scan once, editable numbers, Radix unit selection, invalid concurrency rejected, valid settings persisted to storage stub, sample arrival queues the expected movie, navigation retains values, RTL/LTR switching. No page errors. Both languages at 390, 768, 1000, 1440 and 1920 px: no horizontal document overflow or duration-control overflow.

## Limitations
- Chromium navigation restricted by environment; used injected CommonJS bundle and localStorage stub rather than Vite runtime. Fonts and media assets not verified. Actual browser persistence/reload, Windows launch and full Vite build remain unverified. Dependencies from earlier upload contain Windows-native binaries and missing Arabic font; first Windows npm install requires internet.
- Live discovery is a simulated sample subtitle-arrival action; not SignalR, filesystem watchers, or actual Bazarr connection. Backup timer runs only while the preview is mounted, startup means preview mount, not Docker startup. Retry and usage are simulations; no real SRT output or AI/network calls. Production requirements are documented in IMPLEMENTATION_GUIDE.md.

# SCRIPT design system — Midnight Blue

Treat this document and the implemented frontend as the visual reference. Do not replace the approved layout with a generic admin template.

## Color tokens

| Token | Value | Usage |
|---|---|---|
| canvas | #0C111C | full viewport background |
| sidebar | #111827 | navigation |
| panel | #151E2E | cards, tables, settings |
| panel-hover | #1A2639 | hover state |
| input | #101724 | text fields |
| border | #253247 | separators, subtle outlines |
| border-strong | #34445E | interactive outlines |
| text | #F1F5F9 | primary text |
| text-secondary | #B0BDCF | secondary text |
| muted | #8493A9 | helper text |
| accent | #7C9DF2 | primary actions, selection |
| accent-hover | #9BB6FF | active hover |
| green | #77D8AA | completed |
| amber | #E8BD78 | missing/paused |
| red | #F18D9A | errors/destructive |

No gradients for standard surfaces. Only the title backdrop receives a readability overlay. Use semantic colors for status, not decoration. Keep one accent family.

## Typography

Inter Variable is imported via `@fontsource-variable/inter` and built as local WOFF2 assets. Fallbacks: Inter, Segoe UI, Arial. Main title 32px / 600; detail title 36px / 600; section headings 17–19px / 600; navigation and content 15px; buttons 14px / 500; helper text 12–13px. Statistics 38px with tabular numerals. Use monospace only for filenames and logs. No all-caps body text.

## Iconography

Use `lucide-react` official components, 1.8px stroke, 20–21px navigation, 27px page heading, 16–18px controls. No emoji or custom text glyph icons. Service letter marks are intentionally generic placeholders, not official service logos. Icon-only controls need accessible names and tooltips.

## Layout

- Full-width shell, no `max-width` on app root or page content.
- Desktop sidebar: 248px; collapse: 76px. Sticky independently scrollable navigation.
- Main top bar: 60px. Page padding: 32px desktop, reduced at smaller breakpoints.
- Dashboard: 4 equal stat cards on wide screens, 2 on smaller screens; paired panels reflow to one column.
- Library: CSS grid uses available width, with 155/205/265px minimum poster sizes. Native 2:3 artwork aspect ratio; metadata below poster. List view uses same cards and data.
- Title page: backdrop when available, 180px poster, summary, season tabs and table. No mandatory review queue.
- Table: scroll horizontally only if needed, not entire viewport.
- Panel corner 10px, control corner 7px, consistent 8/12/16/20/24/32px spacing.

## Component interactions

Button: primary, secondary, ghost and danger; hover, pressed, focus-visible, disabled and busy. Input: label, helper, error, icon, password visibility, focus ring. Select: Radix portal with keyboard support, checked indicator, overflow scrolling. Switch: Radix checked state and focus. Dialog: Radix focus trapping, Escape, title and description; destructive operations require confirmation. Tooltip: accessible icon-only actions. Progress: role and value semantics. Empty states: concise description and relevant action. Toast: dismissible status notification. Respect reduced-motion preference.

## Acceptance screens

Review at 1920×1080, 1440×900, 1280×720, 1024×768 and 390×844. Check no right-side dead space, no root width constraint, no body horizontal overflow, readable text, local artwork, accessible focus, valid input states, responsive cards and all route navigation. The visual build has not been executed in the authoring environment; complete this browser review before declaring the design approved.

## V3.2 bilingual refinements

English: Inter Variable; Arabic: IBM Plex Sans Arabic 400/500/600/700, with local fallbacks. Sidebar 242px (224px at <=1100px), logical border and active indicator, 42px rows, 20px Lucide icons, three groups, integrated language switch. RTL uses CSS logical properties, mirrored directional icons and switch motion, isolated filenames, native language names. No hover tooltips. Retain accessible aria-labels and visible focus states.

## V3.3 library and usage
Borderless poster grid, 2:3 artwork, 150/200/260px minimum target columns on desktop, aligned title/year/status/count/progress rows. Compact labels and bidi isolation; RTL uses logical start. AI usage replaces the workflow diagram; no additional route. Primary/fallback cards stack on narrow screens.

## V3.4 discovery settings
Use separate Library discovery and Automation panels. Keep the two switches for live discovery and startup scan and the existing automatic processing switch. Duration fields pair an editable whole-number input with a localized unit select (minutes, hours, days). Keep both fields aligned within 240px where space allows, stack labels above controls on narrow screens, and keep numeral direction LTR. Concurrency is a numeric input (1–4), not a duration. Inline validation must prevent invalid values from saving. Keep Midnight Blue, typography, RTL/LTR and no-tooltip design unchanged. The subtitle-arrival simulation is explicitly labeled preview-only and belongs under Preview data, not the production UI.

# SCRIPT — Stage 00 | Foundation & Local AI Benchmark

## A — Foundation and existing frontend status

The actual application source is SCRIPT **v0.3.4**, branded V3.4 Live Discovery. The owner-approved React/TypeScript/Vite design prototype remains intact. Foundation initialization and verification succeeded on Windows. The stale dependency lock was reconciled in accordance with the README. No frontend source or artwork edits were needed. The original test suite passed 20 domain tests and localization checks for 374 keys. TypeScript and the Vite production build also passed. There were no observed inherited build/test failures. See [foundation audit](stage00-foundation.md) for architecture, simulations, commands and Git baseline.

## B — Hardware and local AI runtime

| Item | Verified result |
|---|---|
| Processor | AMD Ryzen 7 7800X3D, 8 cores (16 logical threads) |
| System RAM | 33,443,168,256 bytes (31.15 GiB visible), 11,659,395,072 bytes (10.86 GiB) free at initial Node OS snapshot |
| Operating system | Windows, kernel 10.0.26300, owner-specified Windows 11 |
| GPU | NVIDIA GeForce RTX 4070 SUPER, driver 621.01 |
| GPU memory | 12,282 MiB total, 2,426 MiB used and 9,572 MiB free at the initial detailed snapshot |
| CUDA | NVIDIA-SMI driver supports CUDA 13.5, Ollama detected CUDA device compute capability 8.9. Actual first model load offloaded all 33 layers. |
| Local runtime | Ollama 0.40.23 installed using Windows Package Manager, native user-scoped installation |
| Model path | Default external Ollama model store in the user's home directory (`.ollama/models`) |

The initial CIM query for Windows metadata was denied by the execution sandbox. CPU, physical RAM and kernel version were independently obtained through Node OS APIs. NVIDIA-SMI and Ollama verified the GPU/driver and actual CUDA execution. A separate CUDA development toolkit was unnecessary. RAM type and clock were supplied by the owner and were not independently verified. The standalone benchmark calls only the loopback Ollama API and does not use cloud or paid inference.

## C — Tested models and exact configurations

See [model selection and evaluation](stage00-model-method.md). The first two candidates selected are `qwen3.5:9b-q4_K_M` (Apache 2.0, 6.6 GB registry size) and `gemma4:12b-it-qat` (Apache 2.0, 7.2 GB registry size). The benchmark uses a 4,096-token context with thinking disabled, 1,400-token generation limit, temperature 0.1, seed 42, JSON output schema and one retry. Other sampling parameters are native model defaults. Model downloads are sequential and kept outside the project.

The verified downloaded manifests match their registry identifiers:

| Model | Installed weight/manifest size | Quantization | Full manifest digest |
|---|---:|---|---|
| Qwen3.5 9B | 6,550,825,550 bytes | Q4_K_M | `56671c2ab9385f9cfcb404638e32cd62d88e3501d44822208363c010179a3c90` |
| Gemma 4 12B | 7,151,003,754 bytes | Q4_0 QAT | `38044be4f923e5a55264ed7df4eaac2676651a905f735197c504045140c02bd3` |

## D — Subtitle alignment and input validation

| Input property | Arabic | English |
|---|---:|---:|
| Format | SRT | SRT |
| Encoding | UTF-8, no BOM, LF | UTF-8, no BOM, LF |
| Bytes | 83,385 | 56,645 |
| Cues | 775 | 786 |
| First start | 00:00:08,733 | 00:01:59,077 |
| Final end | 00:57:29,684 | 00:58:53,280 |
| Arabic-script cues | 775 | 0 |
| Invalid timestamps / duplicate IDs | 0 | 0 |
| Adjacent timed overlaps | 0 | 0 |
| Maximum input lines per cue | 2 | 2 |

The Arabic filename includes `.hi`; all Arabic cues contain bidirectional controls or SRT typesetting. The SDH pattern scan found no matching explicit SDH descriptions in either file. The Arabic file contains translated opening and closing lyrics (23 total cues) and translator credits (1 cue), which are absent in the English reference. No media/video processing was used.

SHA-256 for the Arabic source is `9220d97ad71a28824a23af222f5e1576af91731c8e8ec7f5b631694f008d31d4`, and English is `6aff00255c28609dca3fbe102b8ec3d7c5642eb4c9e98c723ce84af38926320b`.

12 manually inspected matching dialogue anchors demonstrate that both subtitle files correspond to the same pilot episode, with a systematic speed difference consistent with the Arabic file's 25 fps versus English 23.976 fps timeline. The transform maps Arabic seconds into English seconds as `1.0427083333 × Arabic - 0.0697364583`. Eleven of the twelve start residuals are within 0.35 seconds and the maximum is 2.036 seconds due to different cue segmentation. This is evidence for timing compatibility after normalization, not a video edition or audio verification. The original Arabic cue timestamps remain authoritative and are never transformed for output.

Timestamp overlap yields 434 single, non-shared higher-confidence cases, 310 ambiguous cases (weak overlap, split/merged or shared English cues), and 31 unmatched Arabic cues. These include 24 Arabic-only lyric/credit cues and 7 short dialogue cues missing in English. The reverse alignment finds one English-only interjection (English cue 572) in a timing gap with no matching Arabic slot. It cannot be inserted without altering original segmentation. This inherited source gap is a full-episode quality risk. All alignment details and source hashes are in `benchmark/output/input-audit.json`, excluded from Git.

## E — Translation quality comparison with real examples

The initial comparison evaluated seven contiguous windows with 57 target Arabic cues per variant. Windows covered ordinary conversation and existing good Arabic (18–27), profanity and insults (120–127), sarcasm and metaphor (409–416), idioms and a crude joke (502–509), sexual dream imagery (667–674), emotionally complex dialogue (684–691), and film-industry cultural references (723–729). Four calls per window were made for each model: A, A-review, B-translate and B-reconcile. An additional direct cue-pairing prompt tested all seven windows. After the interruption, the 70 previously completed calls were verified against the saved raw responses and comparison records. No successful benchmark calls were repeated.

### Weighted rubric — provisional assistant assessment

Each criterion uses the documented 0–5 scale. Weighted points = rating × weight / 5. Ratings are based on inspection of the actual 57-cue results, including improvements and regressions. They are qualitative judgments, with no owner acceptance implied. The separate structural gate passed for every variant.

| Model and strategy | Semantic 25% | Natural Arabic 20% | Context 15% | Humor/idiom/culture 15% | Profanity/innuendo 10% | Preservation 10% | Readability 5% | Weighted /100 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Qwen A | 2 | 3 | 2 | 2 | 2 | 3 | 4 | 48 |
| Qwen A-review | 2 | 3 | 2 | 2 | 2 | 3 | 4 | 48 |
| Qwen B-reconciled | 1 | 2 | 1 | 1 | 1 | 1 | 3 | 26 |
| Qwen direct cue pairing | 3 | 3 | 3 | 2 | 2 | 5 | 4 | 60 |
| Gemma A | 2 | 3 | 2 | 3 | 3 | 2 | 4 | 51 |
| Gemma A-review | 2 | 3 | 2 | 3 | 3 | 2 | 4 | 51 |
| Gemma B-reconciled | 2 | 3 | 2 | 2 | 2 | 2 | 3 | 45 |
| Gemma direct cue pairing | 3 | 3 | 3 | 3 | 3 | 3 | 4 | 61 |

The direct-pairing Qwen score reflects high preservation of the supplied Arabic, including errors the benchmark was intended to correct. It is insufficient evidence for enhancement. Gemma showed more substantive improvements in the metaphor, profanity, explicit language and cultural reference windows, but retained severe cue allocation and language defects. No strategy met the original semantic quality requirements.

### Findings from actual dialogue

- **Cue 18** is an already-good greeting. Both focused attempts retained it, demonstrating that unnecessary rewriting can be avoided.
- **Cues 19–21** show split English/Arabic dialogue. Qwen introduced an incorrect verb conjugation in 19. Gemma A moved part of the question and the patient's reply into subsequent cues, despite valid IDs.
- **Cues 123 and 125** expose profanity fidelity. Gemma restored some profanity omitted in the original. Qwen's focused insult used a female-gender form for a male character and changed the source insult; Gemma softened another insult and had awkward literal phrasing.
- **Cues 126–127** share English cue 110. Gemma duplicated its two English turns across both Arabic cues even when prompted one cue at a time. The original includes a promise to pay in 126, which the overlapping English does not explicitly contain. Treating English as a replacement transcript erases that Arabic-only turn.
- **Cue 413** contains a small-rodent simile. Gemma recovered the figurative image and Qwen recovered it in the focused diagnostic. Both used imprecise animal terminology, while Qwen A distorted the death's causal meaning.
- **Cues 505–507** include crude humor and an idiom. Gemma restored the anatomical imagery but shifted and duplicated the reply and omitted the vacation qualifier. Qwen retained the sanitized original in its preservation-focused runs.
- **Cues 667–674** contain a dream with explicit anatomy. Gemma A moved the entire sequence across multiple cue IDs. Qwen A preserved the anatomical term, but B shifted the dream narrative into unrelated time slots.
- **Cues 688–689** show emotional and profanity challenges. Qwen's focused verb implied feigned crying rather than crying. Gemma restored some expletives but used awkward self-directed profanity.
- **Cues 726–729** include a named cultural reference, a threat, and dialogue about selling a screenplay. Gemma restored the reference to Henry Hill, but produced unnatural profanity and duplicated the preceding statement at 729. Qwen A also introduced unsupported dialogue at 729.

The private evidence includes [all model comparisons](../benchmark/output/all-model-comparison.csv), [selected side-by-side examples and observations](../benchmark/output/owner-review-examples.md), [Qwen detailed review](../benchmark/output/qwen-provisional-review.md), and [Gemma detailed review](../benchmark/output/gemma-provisional-review.md). It contains genuine supplied dialogue and actual generated Arabic. Individual call logs retain raw model outputs and exact timing metadata, while the tracked project documentation keeps private subtitle dialogue in the ignored evidence directory.

### Qwen error investigation and focused diagnostic

The verified global timing transform is accurate enough to identify candidate English cues, but temporal overlap alone cannot attribute words and speaker turns within a shared cue or reconcile transcript omissions. For example, English cue 110 spans normalized Arabic 126–127 (overlap coverage 88.4% and 97.8%). The Arabic and English wording differ. The initial prompts permit the model to see a chronological transcript and a list of target IDs, but Qwen and Gemma sometimes regenerate the dialogue sequence with an offset. Their valid IDs do not prove the text belongs to those IDs.

Presenting the specific overlapping English text alongside each Arabic cue and emphasizing retention reduced Qwen's dialogue displacement. However, Qwen copied 55 of 57 original cues verbatim and omitted a qualifier in one of its two changes. Gemma changed 45 of 57 cues and still duplicated dialogue. This demonstrates a preservation-versus-correction failure, with ambiguous source segmentation as an additional contributing factor.

To isolate the problem further, both existing models processed 18 selected target cues, one ID per request with three neighboring Arabic cues on either side and surrounding English. The prompt explicitly required correction of substantive errors and preservation of the assigned speaker turns. Both completed all 18 calls. Qwen changed 10 of 18 cues and avoided several earlier cross-cue displacements. It still introduced a wrong-gender insult, a verb conjugation error and a misleading crying verb, while leaving several substantive inaccuracies intact. Gemma changed 17 of 18 cues but repeated shared English speech in consecutive Arabic cues (126/127 and 506/507) and replaced cue 729 with the preceding statement. The focused diagnostic is deliberately problem-enriched, and its results cannot be extrapolated to the episode as a quality score. It confirms that smaller target sets alone do not solve semantic attribution or editing reliability.

### Review pass and readability

The A-review pass made zero text changes across Qwen's 57 output cues. Gemma changed a single ellipsis in cue 669. Both retained the substantive errors identified above. The extra review costs 31.33 seconds for Qwen and 34.25 seconds for Gemma on the sample. Strategy B cost two calls and generally worsened segmentation under the tested implementation. The original 57-cue sample had one cue exceeding the heuristic 20 visible characters/second. Qwen A/review had two, B-reconciled seven, and direct pairing one. Gemma A/review and B-reconciled had two each, while direct pairing had four. All generated cues had a maximum of two lines and passed the 48-character hard limit. These readability and structure results are automated; the Arabic quality assessments are provisional and the owner has not verified any judgments.

## F — Performance, VRAM, RAM and disk usage

All measurements are actual local calls, using Ollama response and placement statistics plus sampled system-wide VRAM, GPU utilization and physical RAM. The 70 comparison and follow-up calls were preserved across interruption. The 36 focused calls were completed on resumption. The logs therefore record **106/106 valid structured responses**, zero retries, zero invalid responses and zero missing IDs. Every recorded running model placement was 100% GPU, with 33/33 Qwen layers and 49/49 Gemma layers offloaded on the RTX 4070 SUPER. System-wide memory samples include background processes and sampling may miss instantaneous peaks.

| Measured item | Qwen3.5 9B | Gemma 4 12B QAT |
|---|---:|---:|
| Calls (all strategies and focused diagnostic) | 53 | 53 |
| A wall seconds (7 calls, cold first call included) | 107.29 | 89.41 |
| A-review seconds | 31.33 | 34.25 |
| B-translate + reconcile seconds | 64.12 | 67.41 |
| Direct cue pairing seconds | 38.23 | 40.13 |
| Focused diagnostic seconds (18 calls) | 25.74 | 29.88 |
| All call wall time (seconds) | 266.71 | 261.08 |
| Median A generated tokens/s | 73.36 | 52.74 |
| Median direct-pairing generated tokens/s | 75.28 | 56.17 |
| Peak sampled GPU VRAM (MiB) | 9,481 | 10,844 |
| Peak sampled GPU utilization | 95% | 100% |
| Peak sampled system RAM (MiB) | 24,379 | 27,057 |
| Minimum recorded model GPU placement | 100% | 100% |
| Model disk footprint (bytes) | 6,550,825,550 | 7,151,003,754 |

Estimated processing time for 744 Arabic cues with English matches (31 unmatched cues would be preserved) uses warm per-cue time and adds cold overhead once. A: Qwen ~8.2 minutes, Gemma ~8.5 minutes. A plus review: Qwen ~15.0 minutes, Gemma ~16.0 minutes. B's two warm phases: Qwen ~14.0 minutes, Gemma ~14.7 minutes, plus a cold load when needed. Direct cue pairing: Qwen ~7.2 minutes, Gemma ~7.8 minutes. The single-cue diagnostic projected approximately 11.7 minutes for Qwen and 15.7 minutes for Gemma, but that estimate is based on 18 selected targets. These are extrapolations from measured durations, with no full-episode execution or guarantee of throughput at scale.

| Storage snapshot | Before Stage 00 | After benchmark at resumption |
|---|---:|---:|
| C: free bytes | 321,371,762,688 | 298,417,446,912 |
| E: free bytes | 776,542,195,712 | 761,265,152,000 |
| Project logical file bytes | 929,512 | 115,346,149 (before final documentation) |
| Ollama runtime logical bytes | Absent | 3,832,806,852 |
| Ollama model store logical bytes | Absent | 13,701,868,425 |
| node_modules logical bytes | Absent | 111,483,124 |
| dist logical bytes | Absent | 1,691,025 |
| Benchmark evidence logical bytes | Absent | 551,129 (before final review artifacts) |

The C: free-space change is 22,954,315,776 bytes. Since the session was interrupted for roughly eight hours, neither the entire C: change nor E: change can be attributed to Stage 00. The measured runtime, model store and project directories provide direct attributable logical sizes. No model was downloaded twice, no third model was installed, and no model weights are inside the project. The final `ollama ps` inventory was empty, with NVIDIA-SMI reporting 1,831 MiB GPU usage, consistent with the model resources having been released.

## G — Full-episode trial and structural validation

**Full-episode trial withheld (quality gate failed).** A successful trial requires both structurally valid output and promising quality with preserved dialogue, faithful meaning, natural Arabic and no unsupported dialogue. All 106 saved responses independently passed the mechanical validation and the input-validation checks. Multiple confirmed dialogue shifts, omissions and duplicates remained in every tested strategy. Qwen's direct pairing also failed to improve inaccurate translations, while Gemma's focused run continued to duplicate and misassign dialogue. Performing a full-episode run with these known defects would violate the original quality constraints.

The input pair also contains one English-only interjection with no original Arabic time slot. This cannot be assigned a new cue while preserving the mandatory segmentation. The harness has a conditional full mode that retains unmatched Arabic cue text, builds an SRT from the authoritative Arabic timestamps and validates the reconstructed file before writing a final output. The full mode was not run with these failed candidates, so there is no enhanced SRT and no claimed episode-wide structural pass.

## H — Original file and frontend preservation

Final SHA-256 verification against the initial preservation manifest found **95 of 95 protected files unchanged**, including both original subtitles, all frontend source files, tests, artwork and existing configuration. Both subtitle SHA-256 values match Section D byte-for-byte. The Git baseline is local, with no remote. The supplied dependency lock was reconciled as documented and `.gitignore` was extended for inputs, generated evidence, dependency/build outputs, runtime caches, models and likely credentials. The frontend retains the original design and technology. No production backend, Docker deployment, media integration, subtitle acquisition, PGS/OCR, audio or video processing was implemented.

## I — Recommended local model, processing strategy, limitations and remaining risks

**No local model is qualified for productive enhancement under the tested configurations.** Gemma 4 12B QAT is the strongest provisional research candidate for substantive Arabic editing, although its extra memory usage and repeated dialogue errors preclude acceptance. Qwen3.5 9B is faster and can serve as a preservation control. The empirical results favor context-aware enhancement with explicit per-cue attribution over English-first rewriting. The tested same-model review pass offered no meaningful benefit.

The next research decision, if the owner elects to continue after Stage 00, is to evaluate more reliable bilingual alignment and speaker-turn attribution for shared/mismatched cues, with a separately verifiable change decision for existing Arabic. The model should only change a cue when its evidence supports a correction, and the quality gate must identify losses or duplication of dialogue. A weighted professional assessment with an Arabic-speaking owner remains outstanding. The two tested quantizations and prompts are insufficient, but these results do not establish that every local model or future pipeline will fail. The reserve model was not downloaded because the two-model trial plus focused diagnostic established a concrete pipeline problem without further storage use.

## J — Stage 00 outcome and remaining roadmap

**FAIL — Local AI quality or reliability is insufficient.**

Stage 00 foundation, runtime installation, model comparison, dialogue alignment, diagnostic investigation, structural validation, performance measurements and documentation are complete. The failure outcome applies to local enhancement quality with the tested models and strategies. The conditional episode trial was correctly withheld. The owner now has the raw comparisons, measurable results and assessment for review.

| Stage | Roadmap item | Status |
|---|---|---|
| 00 | Foundation & Local AI Benchmark | Complete, quality gate failed |
| 01 | Subtitle Intelligence Engine | Pending owner review |
| 02 | Backend & Storage | Pending |
| 03 | Media Integrations | Pending |
| 04 | Live Discovery & Automation | Pending |
| 05 | Frontend Integration | Pending |
| 06 | Docker Deployment | Pending |
| 07 | Quality & Reliability Audit | Pending |
| 08 | SCRIPT v1.0.0 Production Release | Pending |

SCRIPT remains an independent application. Bazarr's future role remains subtitle downloading and SCRIPT's role remains Arabic subtitle enhancement. Stage 01 has not started. Owner review is required before continuing.

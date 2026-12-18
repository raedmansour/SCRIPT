# SCRIPT Stage 00 benchmark

Run from the project root with Python 3.12 and the native Ollama server at `127.0.0.1:11434`. No Python packages or frontend changes are required. Inputs are explicitly fingerprinted to the supplied episode pair. All inputs and generated evidence stay local. `benchmark/output/` is ignored by Git.

```powershell
python -X utf8 benchmark/stage00.py inspect
python -X utf8 benchmark/stage00.py compare --model qwen3.5:9b-q4_K_M
python -X utf8 benchmark/stage00.py compare --model gemma4:12b-it-qat
python -X utf8 benchmark/stage00.py guarded --model qwen3.5:9b-q4_K_M
python -X utf8 benchmark/stage00.py guarded --model gemma4:12b-it-qat
python -X utf8 benchmark/stage00.py focused --model qwen3.5:9b-q4_K_M
python -X utf8 benchmark/stage00.py focused --model gemma4:12b-it-qat
python -X utf8 benchmark/summarize.py
```

Pull the reviewed local-only tags sequentially with Ollama. A fallback `qwen3:8b` is supported if needed. The code does not pull weights or call remote endpoints. Model files remain in Ollama's external model store.

## Design

- Arabic cue IDs and exact timestamps are authoritative. The English timeline is scaled using the verified 25/23.976 relationship and a median offset measured from 12 semantically matching anchor pairs. Each Arabic cue receives all sufficiently overlapping English cues and a confidence flag. Unmatched and ambiguous cues are explicitly recorded.
- Seven contiguous windows (57 target cues) cover ordinary dialogue, existing good translations, profanity and insults, a metaphor, idiom and banter, sexual dream imagery, emotional dialogue and a cultural reference. Each window includes three adjacent Arabic cues on both sides plus surrounding English. A directly enhances existing translations. A-review audits that draft. B translates without the original Arabic, then reconciles the result with it. Same context budget, seed, temperature, output limit and schema across models.
- The additional `guarded` mode presents each target's existing Arabic directly beside its overlapping English candidates and emphasizes keeping each spoken turn in its original time slot. It uses the same windows and records a separate comparison so its quality can be evaluated against the initial strategies.
- The `focused` diagnostic evaluates 18 selected cues from the seven windows, each with three surrounding cues, by requesting one target ID at a time. The same targets are used for both models. It tests whether smaller target sets and explicit semantic correction resolve the observed timing and preservation errors. Completed valid focused rows are reused on a resumed run.
- Each response must contain exactly the requested ordered cue IDs with nonempty Arabic text, no timestamps/tags/commentary, a maximum of two lines and 48 characters per line. One bounded retry is allowed. Outputs that fail are retained in the call log, never accepted as validated results. Data is rechecked after final serialization. Semantic accuracy, omissions, unintended dialogue, profanity fidelity and readability beyond the mechanical limits require bilingual review.
- The GPU monitor samples system-wide VRAM, utilization and physical RAM at roughly one-second intervals. Ollama's running model placement and actual model inventory accompany each call. Speed is generated tokens divided by evaluation duration. System-wide peaks can include other applications and are sampling estimates. Each run unloads the model in a finally block.

## Evidence

`input-audit.json` lists alignment candidates, source fingerprints and structural checks. Per-model `*-comparison.csv` and JSON provide English, original Arabic and each variant. `*-calls.jsonl` preserves individual attempts, invalid outputs, timings, tokens and memory placement; `*-inventory.json` records the installed model digest. A UTF-8 BOM on CSV enables Excel to detect Arabic. The original SRTs remain unchanged.

The full trial is conditional on comparative structural and qualitative results. Run with the selected model and `--strategy A`, `A_review`, `B` or `guarded`:

```powershell
python -X utf8 benchmark/stage00.py full --model qwen3.5:9b-q4_K_M --strategy A
```

The harness preserves the original contents of unmatched cues (including the Arabic-only songs and credit cue), logs a private full checkpoint, and writes `enhanced.ar.srt` only when all batches succeed and the re-parsed SRT has identical IDs/timing and nonempty one/two-line cues. Semantic owner acceptance is still required. A failed full trial leaves evidence and does not publish a final SRT.

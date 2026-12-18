# Stage 00 model selection and evaluation method

The NVIDIA RTX 4070 SUPER has 12,282 MiB total VRAM, with 9,572 MiB free at the initial GPU query. Windows display VRAM and runtime cache need headroom, so exact quantized tags and 4,096-token context are selected. Registry sizes below are decimal estimates, whereas local results use actual bytes.

| Candidate | Registry configuration | License | Decision |
|---|---|---|---|
| `qwen3.5:9b-q4_K_M` | 8.95B, Q4_K_M, 6.6 GB, registry digest prefix 56671c2ab938 | Apache 2.0 | First candidate; newer multilingual family with broad published linguistic coverage, sufficient headroom for structured context. |
| `gemma4:12b-it-qat` | 11.9B, Q4_0 QAT, 7.2 GB, prefix 38044be4f923 | Apache 2.0 | Second candidate; independent multilingual model family, compact quantization-aware variant and architectural diversity. |
| `qwen3:8b` | 8.19B, Q4_K_M, 5.2 GB, prefix 500a1f067a9f | Apache 2.0 | Reserve candidate only, if resource or reliability requires another test. |
| `qwen3:14b` | 14.8B, Q4_K_M, 9.3 GB | Apache 2.0 | Deferred given initial 9.35 GiB free VRAM and additional runtime/context memory. |
| `gemma3:12b-it-q4_K_M` | 11.8B, Q4_K_M, 8.2 GB | Gemma Terms of Use | Deferred in favor of smaller newer Gemma 4 QAT and Apache license. |

Sources: [Qwen3.5 9B](https://ollama.com/library/qwen3.5:9b-q4_K_M), [Gemma 4 12B QAT](https://ollama.com/library/gemma4:12b-it-qat), [Qwen3 8B](https://ollama.com/library/qwen3:8b), [Qwen3 14B](https://ollama.com/library/qwen3:14b), [Gemma 3 12B](https://ollama.com/library/gemma3:12b-it-q4_K_M), [Ollama Windows requirements](https://docs.ollama.com/windows), [structured outputs](https://docs.ollama.com/capabilities/structured-outputs), [chat API](https://docs.ollama.com/api/chat), [live model placement](https://docs.ollama.com/api/ps).

The registry disclosures are evidence for compatibility, quantization and language coverage, not proof of cinematic Arabic quality. Local-only inference, no cloud tags or paid API. We use one loaded model at a time, native Windows CUDA, identical prompt/settings and a schema with stable Arabic cue IDs.

## Weighted quality rubric

Each criterion is scored 0–5: 0 unusable; 1 severe errors; 2 substantial corrections; 3 mixed/adequate; 4 good with few issues; 5 strong. Weighted score out of 100 = sum(weight × score / 5). The mandatory structural gate is separate. A model output is judged against real bilingual source context, using both its improvements and regressions. Automated results measure formatting, successful cue IDs and timing, not cinematic quality. Provisional assistant assessment and later owner ratings should remain explicitly distinct.

| Criterion | Weight |
|---|---:|
| Semantic accuracy | 25% |
| Natural cinematic Arabic | 20% |
| Contextual understanding | 15% |
| Humor, sarcasm, idioms, and cultural references | 15% |
| Profanity and innuendo fidelity | 10% |
| Preservation of already-good translations | 10% |
| Subtitle readability | 5% |

Use the per-model comparison CSV, read all members of a dialogue window together, rate each strategy independently and note any hallucination, omissions, duplicate dialogue, SDH errors, tonal loss, censorship, exaggeration or new unnatural language. Review the A pass versus A-review against its additional time and rate strategy B only after reconciliation. Original Arabic is the baseline. Arabic cue segmentation must remain fixed.

Additional alternatives considered: [TranslateGemma 12B](https://ollama.com/library/translategemma:12b-it-q4_K_M), Q4_K_M 8.1 GB, Gemma Terms of Use, is specialized in direct translation including Arabic. Its recommended prompt produces a translation of one input, so structured cue reconciliation and editing would require a separate evaluation. [Aya Expanse 8B](https://ollama.com/library/aya-expanse:8b-q4_K_M), Q4_K_M 5.1 GB, CC BY-NC 4.0 with Acceptable Use Addendum, explicitly supports English and Arabic and has a noncommercial license. Neither was downloaded during the initial two-model comparison.

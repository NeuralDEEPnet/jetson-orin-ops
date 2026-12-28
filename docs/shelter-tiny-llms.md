# Tiny LLMs as AI Shelter helpers

Tested on the Orin (AGX Orin 64GB, MAXN), 28 Dec 2026. Code in [bench/tiny](../bench/tiny).

## Verdict

Worth doing, for the small jobs around an agent, not as the agent itself.
Three jobs were measured, all taken from the agent-shelter repo and live catalog:

| Job | What it is modelled on | Cases |
|---|---|---|
| route | Concierge recommending a resident (16 choices, including "none") | 24 + 22 |
| tool | Picking a hosted tool and filling arguments, or calling none | 20 + 14 |
| kind | `classify.ts` job-kind fallback in `packages/model-router` | 24 + 18 |

None of these is a drop-in replacement today. Shelter has no automatic routing
(Concierge recommends in free text), and it does not call the `classify.ts`
fallback, so wiring the helper in would add a feature.

The second number of each pair is a harder set (typos, other languages, look-alikes).

| Model (untrained) | Correct of 122 | Typical answer | Memory |
|---|---|---|---|
| Qwen3.5 4B | 118 | 0.69 s | 3.2 GB |
| Qwen4 35B-A3B (the main model, reference) | 117 | 0.84 s | 22.6 GB |
| Bonsai 2 4B | 115 | 0.56 s | 1.8 GB |
| Gemma 4 E2B (QAT) | 114 | 0.30 s | 1.7 GB |
| Qwen3.5 2B | 109 | 0.41 s | 1.7 GB |
| LFM3 1.7B | 105 | 0.27 s | 1.2 GB |
| Qwen3.5 0.8B | 81 | 0.28 s | 0.6 GB |
| Bonsai 2 2B | 79 | 0.31 s | 1.0 GB |
| FunctionGemma 270M | 32 | 0.30 s | 0.4 GB |

Times are the median on the first set, one request at a time. Board power during
tests was 16-37 W for the tiny models and 40 W for Qwen4.

The keyword regex in `classify.ts` got 4/24 and 3/18 on these messages. Callers
that pass `kind` explicitly never reach it, so this only affects the fallback.

## Fine-tuning

The local Qwen4 35B wrote 2,093 labelled messages (it saw label descriptions,
never test cases; tool arguments were sampled in code and checked to appear in
the message). LoRA r=16, one epoch, on the Orin beside the live model, then
merged and converted to Q8 GGUF. An untrained conversion of the same weights is
the control.

| Model | Untrained Q8 | Fine-tuned Q8 |
|---|---|---|
| Qwen3.5 0.8B (0.8 GB file, 0.25 s) | 82 | **109** |
| LFM3 1.7B (1.8 GB file, 0.30 s) | 112 | 110 |

The 0.8B model gained a lot. LFM3 did not: it improved on job kinds (21 to 24 of
24) but lost routing on the harder set (20 to 17 of 22), likely by learning the
generator's style. Qwen3.5 2B did not fit under the training memory cap beside the
live model. The tuned 0.8B and its data are in the private Hugging Face repo
`neuraldeepnet/shelter-helper-qwen3.5-0.8b`.

Recommendation: start with untrained Gemma 4 E2B as the helper. Move to the tuned
0.8B if memory or power matters more than the last few percent.

## How it would plug in

1. A `shelter-helper` model behind the existing gateway, loaded next to Qwen4.
2. A new free suggestion box: constrained JSON (enum of live resident slugs)
   picks the resident; "none" or a failure shows the normal resident list.
3. Hosted tool residents: the tiny model fills arguments, the tool validates them;
   a failed validation escalates to Qwen4, then cloud.
4. Surrendered agents (`kind: agent`) keep their prompt and tools. The helper only
   decides who and what, it does not write the paid answer.
5. New resident: add one line to the catalog, regenerate data, retrain (about
   20-40 minutes), ship only if both test sets hold.

Shelter is hosted on Adaptive and reaching the Orin from there needs an
authenticated route. That step is not built or approved here.

## "Developing" them, in order of payoff

1. Constrained output and tight tool descriptions (free).
2. LoRA on distilled data (this run).
3. Grow the test set from real visitor questions, then DPO on the misses.
4. Per-resident adapters only if one shared helper stops being enough.

## Limits

- 122 hand-written cases by one author. A difference of a few cases is noise.
- Stock Ollama tags use different quantisations from the Q8 conversions.
- Power is a board-rail average, and other services share the board.
- Nothing is deployed. Live Ollama and gateway settings are unchanged.

## Found on the way

- Bulk generation filled Qwen4's llama-server prompt cache (cap 8192 MiB), so free
  memory fell from about 19 GB to about 7 GB and stays there until the model
  reloads. Speed was unaffected (39 tok/s). Normal traffic can fill the same cache.
- Gemma 4, Qwen3.5 and Bonsai 2 are listed as Apache-2.0. LFM3 is free for
  commercial use only under USD 10M annual revenue.

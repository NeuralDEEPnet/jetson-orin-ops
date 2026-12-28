# Tiny models trained from scratch

Tested on the Orin (AGX Orin 64GB), 28 Dec 2026. Code in [bench/scratch](../bench/scratch).

## Verdict

Worth it for one kind of job: picking a label (which resident, which job kind).
Not yet worth it as a replacement for a small pretrained LLM.

- A from-scratch model gets 71 of 88 cases in under 1 ms on one CPU core. The
  best small LLMs get 82 to 85 and take about 0.3 to 0.5 s on the GPU.
- The best from-scratch model is not a transformer. A linear classifier on
  character n-grams beat the small transformers and trains in about a minute.
- Used as a first gate in front of an LLM it costs no accuracy: it answers half
  the cases itself and the total stays at the LLM's own score.

## What was compared

Two jobs from the [earlier helper test](https://github.com/NeuralDEEPnet/jetson-orin-ops/pull/4):
route (46 cases) and job kind (42 cases). "From scratch" means random weights
and, for the transformers, a tokenizer built from our own training text.

Score out of 88, by number of training messages (transformers: mean of 3 seeds).

| Model | Size | 1.3k | 5k | 10k | One message, 1 CPU core |
|---|---|---|---|---|---|
| n-gram linear (scratch) | 6.6M weights | 66 | 71 | 71 | 0.3 ms |
| Transformer XS (scratch) | 0.6M | 56 | 66 | 64 | 3 ms |
| Transformer S (scratch) | 1.8M | 56 | 65 | 66 | 6 ms |
| Transformer M (scratch) | 6.8M | 57 | 64 | 68 | 15 ms |
| M, masked-word pretraining first (1 seed) | 6.8M | 49 | - | 62 | 15 ms |
| e5-small, pretrained, linear layer only | 118M | 63 | 67 | 71 | not measured |
| e5-small, pretrained, fine-tuned (1 seed) | 118M | 64 | 63 | 64 | not measured |

For scale, from the earlier test on the same 88 cases: Qwen4 35B 87, Qwen3.5 4B
85, Gemma 4 E2B 82, fine-tuned Qwen3.5 0.8B 78, the `classify.ts` regex 7 of the
42 kind cases.

## What moved the score

- **Data, up to a point.** 1.3k to 5k messages added 5 to 10 cases. 5k to 10k
  added little.
- **Label quality is now the limit.** Accuracy on held-out generated messages
  stops near 0.83 for every model, including the pretrained encoder. The
  generated labels overlap and are sometimes wrong. More of the same data will
  not fix that.
- **Model size did not matter** from 0.6M to 6.8M weights.
- **Our pretraining did not help.** It was tiny (at most 4,000 steps on public
  utterances) and used a lower learning rate afterwards, so this is not proof
  that pretraining cannot help.

## Cascade

The n-gram model answers when its confidence passes a threshold; otherwise the
LLM is asked. The threshold was chosen on generated messages only.

| Threshold target on dev | n-gram answers | of those right | Total with Gemma 4 E2B |
|---|---|---|---|
| 90% precision | 67 of 88 | 60 | 78 |
| 95% precision | 45 of 88 | 43 | 82 (same as Gemma alone) |
| 98% precision | 19 of 88 | 19 | 83 |

At the middle setting the LLM is called half as often for the same score.

## Tool calls with arguments: Needle 3

[Needle 3](https://huggingface.co/Cactus-Compute/needle3) is a small tool-calling
model (121M weights as loaded here) that Cactus Compute trained from scratch.
Used as shipped, on the 34 tool cases, it
picked the right tool 19 times and got the tool and every argument right 12
times. LoRA tuning on our 793 rows did not finish: the compile step ran for over
15 minutes, free memory fell under the 2.5 GB floor set to protect the live
model, and the run was stopped. So the tuned score is unknown.

Gemma 4 E2B gets 32 of 34 and Qwen3.5 4B 33. Needle writes parameter names in
snake_case (`min_wall_mm` for `minWallMm`), so a caller has to map them back.
Its Python package sends anonymous usage counts unless `CACTUS_TELEMETRY=0`.

## Not attempted

A generative language model pretrained from scratch. Cactus reports 200 billion
pretraining tokens for the first, 26M-weight Needle
([model card](https://huggingface.co/Cactus-Compute/needle)), which is not a job
for this board beside the live model. A from-scratch classifier needs only the
data for its own job.

## Next

1. Log real visitor questions and label them. That is the data that can move
   the score, and a fairer test than 88 cases by one author.
2. Run the n-gram gate in shadow mode beside the LLM helper and compare.
3. Retrain on real data and reconsider the small transformer then.

## Limits

- 88 hand-written cases by one author. Differences under about 6 cases are
  noise; seeds of the same model differ by up to 6.
- Training messages were written by Qwen4, Qwen3.5 4B and Gemma 4 E2B.
- Fixed training schedules; nothing was tuned against the test cases. The
  cascade idea came after seeing the single-model scores.
- Nothing is deployed. The live Ollama and gateway settings are unchanged.

# Orin frontier roadmap (16 Dec 2026)

Goal: get the most out of the AGX Orin 64 GB as the local AI node behind 3dj.app, SketchMonkey, AiBeing and the NDN cloud.
Source: read-only audit of the device on 16 Dec 2026 (`bin/orin-audit.sh` reproduces it). Nothing on the device was changed.
Items marked **[Tom]** need an owner decision first (persistent change, root, reboot, service, or large download).

## What the audit found

| Area | State today | Verdict |
|---|---|---|
| Power | MAXN, 100 W USB-C PD supply, GPU 306-1300 MHz dynamic, guard steps down above 84 W (limit 88 W). 10 min soak with 11 CPU cores peaked at 77 W rails, Tj 75 C. Idle 11 W, Tj 43 C. | Healthy. This repo's README still describes the old 65 W / 60 W / 1122 MHz setup and needs updating. |
| Thermals | `nvfancontrol` running, 40-44 C idle. | No issue seen. Re-check under a long LLM soak. |
| Memory | 61 GB unified, **no swap, no zram**. 10.9 GB available with Qwen4 35B loaded (llama-server RSS 39 GB, `ollama ps` says 22 GB on GPU) plus ComfyUI in GPU mode (14.7 GB). | **Top risk.** One more model or a bigger context OOM-kills something. This already happened on 14 Dec (llama-bench killed, Orin Control restarted). |
| Inference | Ollama (llama.cpp) Qwen4 35B-A3B Q4_K_M: tg ~29-30 tok/s, pp 430-505 tok/s. Context pinned at 32k, keep-alive 24 h. | Decode is about a third of the bandwidth ceiling (see below). |
| Alternative engine | `ninfer-jetson-orin` with MTP on Qwen3.6 35B-A3B: tg 45.6 tok/s, pp 839 tok/s, 88% draft acceptance, 4k context only. | Best measured speedup so far (+56% decode, +66% prefill), but a different model and a short context, so not yet like for like. |
| Serving | Ollama on 127.0.0.1:11434, MedGemma gateway (auth, OpenAI-compatible), Orin Control MCP on 127.0.0.1:8787 via Funnel, ComfyUI :8188, gallery :8090, print agent :8765. | Works, but each product has its own front door and nothing queues or routes. |
| Reliability | Power guard and user services restart on exit. No swap, no memory guard, no health endpoint, no alerting. | Gaps listed below. |
| Security | `ndn` is no longer in the docker group (docker socket refused). `ndn` is in the sudo group but sudo needs a password. Funnel publishes Orin Control behind a secret link. | Good. Keep Funnel on the smallest surface. |
| SoloSpec | Assessed in PR #1: Blackwell-first, SGLang/vLLM only, no NVFP4 on sm_87. | Not a quick win. See "Speculation" below. |

Bandwidth ceiling: the Orin has about 205 GB/s. A 3B-active MoE at Q4 reads roughly 1.7 GB per token, so the theoretical decode is
well above 100 tok/s. At 30 tok/s llama.cpp reaches roughly a quarter of that, which is why a better engine or speculation is worth the effort.
This is an estimate from model size, not a measurement.

## Measured on 17 Dec 2026 (same harness, same 4 prompts, 192 tokens, greedy, rail watts)

| Engine and model | tok/s (geomean) | Rail W | tok/s per W |
|---|---|---|---|
| Ollama, Qwen4 35B-A3B Q4_K_M | 34.8 | 34.1 | **1.02** |
| ninfer MTP, Qwen3.6 35B-A3B | **45.8** | 51.3 | 0.89 |
| SoloSpec chain, Nemotron 3.5 Lightning 30B-A3B (FP4 Marlin fallback, eager) | 18.4 | 23.9 | 0.77 |
| Same Nemotron model without speculation | 10.1 | 16.7 | 0.60 |

- SoloSpec does work on the Orin: 1.82x over its own baseline. It is still slower and less efficient than Ollama on Qwen4, because Orin has no NVFP4 and the fallback path is slow. Not worth deploying now.
- (Superseded on 23 Dec: the Ollama power figure was wrong, see the next section.) Models differ (Qwen3.6 vs Qwen4), so quality is not compared. Use ninfer when latency matters, Ollama when the node is busy or hot.
- After the memory script (zram 16 GB, earlyoom) and the Ollama flash-attention + q8 KV settings were applied on 17 Dec: Qwen4 decodes at 32.5 tok/s, about 7% below the 34.8 before, with half the KV memory. The power reading in that run (16.5 W) disagrees with the 34 W earlier, so treat tok/s per watt from it as unreliable until re-measured.
- ninfer serves `/v1/chat/completions` only. The harness gained `--backend chat` for it.

## Re-measured on a quiet board, 23 Dec 2026 (supersedes the power numbers above)

Idle rails 7.3 W, load 0.2, GPU idle. Two repeat runs each, same prompts, 192 tokens, greedy.

| Engine and model | tok/s | Rail W | tok/s per W |
|---|---|---|---|
| Ollama, Qwen4 35B-A3B Q4_K_M (flash attention, q8 KV) | 35.7 / 36.0 | 46.4 / 48.2 | 0.77 / 0.75 |
| ninfer MTP, Qwen3.6 35B-A3B | 47.0 / 47.1 | 51.7 / 52.1 | 0.91 / 0.90 |

- The 17 Dec Ollama power numbers (34 W, 16.5 W) were wrong. They were taken while other work shared the board. Ignore them. The runs repeat within 1% now.
- On speed and power, ninfer wins: +31% tok/s and +20% tok/s per watt.
- **On quality and reliability, ninfer does not win.** Same 8 prompts on both. ninfer produced degenerate output (`!!!!!!!!...`) on a 72-token summarisation prompt, reproducibly at temperature 0 and 3 times in a row, while a shorter summarisation prompt worked. MTP acceptance collapses and decode drops to 14 tok/s on that prompt. Qwen4 on Ollama answered all 8 sensibly, with the better German and the more specific memory tips. ninfer gave the cleaner raw JSON; Qwen4 wrapped it in a code fence despite "ONLY JSON". Both missed "exactly five words".
- Decision: Ollama with Qwen4 stays the default and the only lane behind the gateway. ninfer stays an experiment until the degenerate-output bug is understood. A fast lane would need a guard that drops to the Ollama lane when output is repetitive or MTP acceptance falls under about 50%.
- Repro: `~/ndn-bench/repro_ninfer.sh` on the Orin; the prompt is the `sum` entry in `~/ndn-bench/qa.py`.

## Concurrent requests, 23 Dec 2026

llama.cpp `llama-server -np 4` on the same Qwen4 Q4_K_M file, flash attention, q8 KV, 160-token replies, different prompts at once, two repeats each, board quiet.

| Parallel requests | Aggregate tok/s | Per request tok/s | Rail W | tok/s per W |
|---|---|---|---|---|
| 1 | 33.5 / 34.7 | 34 | 38-39 | 0.89 |
| 2 | 43.7 / 46.3 | 25-31 | 41 | 1.06 / 1.12 |
| 4 | 51.3 / 52.7 | 15-20 | 39-40 | 1.29 / 1.34 |

- Decode is memory-bandwidth bound, so extra requests ride along almost free: 4 at once gives +53% total throughput and +50% tok/s per watt, at about half the speed per user.
- Before the change below, Ollama on the Orin ran one request at a time (`-np 1`), so every extra caller waited in the gateway queue. `OLLAMA_NUM_PARALLEL=2` was expected to capture most of the gain (+35%) while keeping each user near 28 tok/s. Ollama allocates the context once per slot, so the KV cache doubles.
- **Applied 23 Dec** with `setup/ollama-parallel.sh`: Ollama runs `-np 2 -c 65536`, the gateway allows 2. Two simultaneous requests overlap and total 46-48 tok/s once warm (24-25 each), through the gateway and direct. The first pairs after the restart were slower (31 and 38 tok/s). Single requests measured 27-36 tok/s depending on the prompt.
- The first version of the script also tried to cut context to 16384. That had no effect, because `ndn.conf` sorts after `20-ndn-parallel.conf` and wins. Each request keeps 32768, and about 20 GB of memory was still available, so the script no longer touches context.
- Queue wait: with two slots a typical reply takes 5-6 s and four callers fit in about 11 s, so a 15 s wait is enough to drain a normal burst locally.

## Roadmap

### P0, this week (low risk, high value)
1. **Memory safety net** **[Tom]** (needs root): add 16-24 GB zram swap with `vm.swappiness` around 10, and install `earlyoom` configured to prefer ComfyUI and bench jobs over Ollama and Orin Control. Without root the equivalent is `systemd-run --user -p MemoryMax=` caps on ComfyUI and bench jobs (already used for llama-bench).
2. **One resident LLM policy**: keep Qwen4 resident, load ComfyUI in GPU mode only while a design job runs (the heavy lock already exists), and unload it afterwards. This frees about 14 GB with no new software.
3. **Ollama settings** **[Tom]** (service drop-in, restart): `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`, and a measured choice of `OLLAMA_CONTEXT_LENGTH`. KV quantisation roughly halves KV memory. Benchmark quality on one AiBeing and one SketchMonkey prompt set before keeping it.
4. **Docs**: update README for the 100 W supply, 88 W limit and 1300 MHz ceiling, and add `orin-audit.sh` (this PR).

### P1, next two weeks
5. **Engine bake-off, like for like**: same model, same prompts, same 8k and 32k contexts, on llama.cpp, Ollama, ninfer (MTP) and the ISTA IQ3_XXS build. Report tok/s, tok/s per watt (rails) and quality on a small eval. Run it as one heavy job at a time, after the SoloSpec thread's runs finish. The existing `bench/llm_decode_bench.py` from PR #1 is the harness.
6. **Model lineup by role** (all already on disk): Qwen4 35B-A3B for general and agentic work, gemma4 12b or gemma3 4b for low-latency short replies, MedGemma for AiBeing health content, with a router choosing by request size and latency target. Add one small fast model for routing and drafts.
7. **Health endpoint**: a tiny local service exposing power, thermals, memory headroom, loaded models and queue depth as JSON and Prometheus text, written by a systemd user timer from the same sensors as the audit script. Feed it into the NDN cloud monitoring.
8. **Alerting**: notify on Tj above 85 C, available memory under 4 GB, power guard at its floor, or a service restart loop.

### P2, this month
9. **One front door** (live on the Orin since 17 Dec as the user service `ndn-gateway`; its code, with the capped cloud spillover, is in PR #3): extend the MedGemma gateway pattern into a single authenticated OpenAI-compatible gateway with per-product API keys, per-key rate limits, a queue that respects the heavy-job lock, and model routing. Expose the same capabilities as MCP tools (chat, vision, transcribe, image, CAD render) so 3dj.app, SketchMonkey and AiBeing call one stable interface.
10. **Cloud handoff policy** (in the gateway): local first for private data and for requests under a latency budget. Spill to the NDN cloud when the queue is deeper than N, the heavy lock is held longer than M minutes, the requested model is not local, or the local node is unhealthy. Mark private-flagged requests as never leaving the device. Enforce a daily spend cap and log every handoff with its reason and cost.
11. **Model update channel**: pull new GGUF and ninfer artifacts from the cloud on a schedule into a staging directory, verify checksums, benchmark, then promote. No auto-promote.
12. **Backup and rebuild**: the repo already has `backup/jetson-backup.sh`. Add a one-command rebuild of the user services from `systemd/` so the node can be reproduced.

### P3, frontier bets
13. **Speculation on this hardware**: ninfer MTP already shows it works on Orin. Treat SoloSpec as a later spike, only if an sm_87 path (FP4 Marlin fallback or requantised weights) appears. See `docs/solospec-orin-assessment.md` in PR #1.
14. **TensorRT-Edge-LLM or TensorRT 11.4** for the small always-on models (voice, vision, embeddings), where fixed engines pay off most.
15. **Robotics on the shared budget**: GR00T N1.7 and ROS 2 compete with the LLM for the same unified memory. Reserve a fixed slice (for example 12 GB) and a priority class so a robot control loop never waits behind a design job.
16. **Power per token as a first-class metric**: log rail watts with every request, and let the router prefer the cheapest model that meets the quality target.

## Open questions for Tom
- OK to apply P0 items 1 and 3 (root and a service restart)? Each is reversible.
- Which product has the strictest latency target? It decides the router thresholds.
- What monthly cloud spend cap should the handoff enforce?

---
Designed and built by Neural Deep Net, [neuraldeep.net](https://neuraldeep.net)

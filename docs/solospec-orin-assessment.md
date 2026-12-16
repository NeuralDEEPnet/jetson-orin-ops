# SoloSpec on the Jetson AGX Orin 64 GB: assessment (16 Dec 2026)

**Verdict: real release, worth a time-boxed spike, but not a drop-in win.** Do not expect 3.65x or 1,000 tok/s on the Orin.

## What is verified
- NVIDIA published SoloSpec adapters on Hugging Face: `nvidia/Qwen3.8-27B-SoloSpec`, `nvidia/NVIDIA-Nemotron-3.5-Lightning-30B-A3B-SoloSpec`, `nvidia/diffusiongemma-26B-A4B-it-NVFP4-SoloSpec`. Code: `NVlabs/SoloSpec`, paper page nvlabs.github.io/SoloSpec.
- Method: one LoRA adapter turns the frozen model into its own drafter (adapter on = draft many tokens in parallel, adapter off = verify). A small "LiteTree" head ranks candidate branches. Verification keeps the target's output distribution, so quality equals the target model.
- Qwen3.8-27B card: rank-128 LoRA (92M params) + LiteTree (8.3M). Base is `Qwen3.8-27B-NVFP4`. Runtimes named: SGLang (serving) and PyTorch (BF16 reference). The repo also has a vLLM guide (Nemotron). No TensorRT-LLM, no llama.cpp.
- Hardware tested: Blackwell only (GB200, RTX PRO 6000, GB300, DGX Spark). Batch size 1.

## Reality check on the numbers
- Card: 3.2x decode throughput on a 71-prompt coding set, 2.59x end to end (RTX PRO 6000 vs SGLang baseline of 168 tok/s). Paper geomean 3.07x (RTX PRO 6000), 3.32x (DGX Spark) for Qwen.
- The post's "3.65x" and "1,016 tok/s" do not match any figure I could find on the cards. 168 x 3.2 is about 540 tok/s. Treat them as best case on unknown settings.
- One third-party write-up reports 1.38x on DGX Spark for Nemotron and notes the released checkpoint is an earlier training step than the paper's. I could not confirm that against the paper. Nobody has published independent numbers yet.
- Licences differ per repo (Qwen card: NVIDIA Open Model Agreement; Nemotron write-ups: OpenMDW 1.1). Read each card before commercial use.

## Fit on the Orin (sm_87 Ampere, 204.8 GB/s, JetPack 7.2, CUDA 13.2)
- **No NVFP4 tensor-core path on Ampere.** Options: (a) vLLM's weight-only FP4 fallback (Marlin-style, W4A16) on the NVFP4 checkpoint, about 15 GB; (b) FP8 or INT4 requantisation of the target, which shifts the target away from what the adapter was trained on and lowers acceptance. It stays lossless relative to whichever target we serve.
- **Memory:** 27B at 4-bit is about 15 GB plus 0.1 GB adapter plus KV. Fits easily next to the 22 GB Qwen4 model currently loaded in Ollama. BF16 (54 GB) does not fit alongside anything.
- **Speed estimate (mine, not measured):** decode is bandwidth bound, so a 4-bit dense 27B tops out near 13 tok/s and realistically 9 to 11. A 2x to 3x gain would put it at about 20 to 30 tok/s. The Orin already runs Qwen4 35B-A3B Q4_K_M at about 29 to 30 tok/s (our bench logs), because only 3B parameters are active per token. So SoloSpec on the dense 27B roughly matches what the MoE does today, with higher quality ceiling but much more setup.
- **Where it could pay off most:** dense models where we want quality, batch size 1 (robot brain, coding agent). Speculation helps MoE less, because verifying many tokens touches more experts.
- **Software risk (main one):** SGLang or vLLM on aarch64 + CUDA 13 + sm_87, with Gated DeltaNet kernels (Qwen3.8 hybrid) and custom SoloSpec attention masks. Blackwell-pinned containers will not run as is. llama.cpp is not an option until someone ports it.

## Plan (nothing touches the device until approved)
1. **Baseline (30 min):** run `bench/llm_decode_bench.py` against the current llama.cpp/Ollama servers to fix tok/s and watts.
2. **Spike A (half day):** vLLM image already on the Orin; try Nemotron-3.5-Lightning-30B-A3B SoloSpec (documented for vLLM, MoE, small active params). Pass = server starts and accepted length > 3.
3. **Spike B (1 day):** Qwen3.8-27B with the Marlin FP4 fallback in SGLang or vLLM, adapter on. Compare against its own autoregressive baseline using the same script.
4. **Decision gate:** adopt only if the same-model speedup is at least 1.8x at batch 1 and the power guard (88 W limit) stays happy. Otherwise keep llama.cpp and watch for a llama.cpp or TensorRT-LLM port.
5. Also on the watch list: INT4 requant plus adapter finetune (needs a GPU box, not the Orin).

## Spike result (16 Dec 2026): blocked, not feasible on the Orin today
- **Baseline measured** with `bench/llm_decode_bench.py` on Ollama, Qwen4 35B-A3B Q4_K_M: 34.8 tok/s geomean at about 34 W rail power (about 1.0 tok/s per W).
- **Nemotron SoloSpec on vLLM needs** a pinned `vllm/vllm-openai` image plus three unmerged upstream vLLM PRs (#71391 LiteTree, #71888 shared-expert routing, #71887 Nemotron worker), NVFP4 weights, fp8 KV cache and the flashinfer Mamba backend. It is documented only for a GB200 (arm64, Blackwell) with Docker, at batch 1 and 4096 context.
- **On our Orin** that means building a patched vLLM from source for sm_87 and CUDA 13 with no Blackwell kernels, and Docker is off limits for `ndn`. The PyTorch reference needs a BF16 target (54 GB for Qwen3.8-27B, about 60 GB for Nemotron), which does not fit in 64 GB shared memory next to the OS.
- **Decision:** wait for upstream vLLM merge of the SoloSpec PRs and a Hopper/Ampere-capable path, or for an INT4 community port. Re-check in a few weeks. Meanwhile the existing ninfer MTP engine already gives about 45 tok/s on a 35B-A3B model on this box.

## Benchmark script
`bench/llm_decode_bench.py` (stdlib only). Example:
```
python3 bench/llm_decode_bench.py --url http://127.0.0.1:30000 --backend sglang --label solospec-fp4 --out results.jsonl
python3 bench/llm_decode_bench.py --url http://127.0.0.1:8080 --backend openai --label baseline-qwen4 --out results.jsonl
```
It reports median tok/s per prompt, the geomean, average INA3221 rail watts and tok/s per watt. Syntax-checked here; not yet run against a live server.

## Sources
- https://huggingface.co/nvidia/Qwen3.8-27B-SoloSpec
- https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Lightning-30B-A3B-SoloSpec
- https://github.com/NVlabs/SoloSpec
- https://explainx.ai/blog/nvidia-solospec-nemotron-3-5-lightning-self-speculative-decoding-lora-litetree-adapter-claimed-vs-verified-december-2026

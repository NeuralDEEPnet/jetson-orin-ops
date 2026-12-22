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

## Spike result (17 Dec 2026): it runs on the Orin, 1.8x measured, but not a win over what we run today
**Measured on the Orin** (numbers are end-to-end tok/s including prefill of short prompts, taken with the first version of the script; the script now also reports first-token-to-last decode tok/s and excludes warm-up from the power average) (Nemotron-3.5-Lightning-30B-A3B NVFP4 via vLLM, batch 1, 192 tokens, temperature 0, `bench/llm_decode_bench.py`):

| Setup | end-to-end tok/s (geomean) | avg rail W | note |
|---|---|---|---|
| Same engine, no speculation (eager, FP4 Marlin) | 10.1 | 16.7 | control |
| SoloSpec chain (linear) mode, 7 draft tokens | 18.4 (15.0 to 26.1 by prompt) | 23.9 | 1.8x vs control; about 2.5 of 7 draft tokens accepted per round |
| Ollama Qwen4 35B-A3B Q4_K_M (different model) | 34.8 | 34.1 | what we run today |

So SoloSpec works here and gives about 1.8x on its own model, far from the claimed 3.65x. In absolute terms it is still about half the speed of our current Qwen4 setup, because this run is slowed by items below.

**What it took (no Docker, no root)**
1. Pull the pinned `vllm/vllm-openai` image layers from the registry with curl and unpack them into a folder (11.5 GB compressed, 26 GB unpacked). The image's Python 3.14 runs on the host with `LD_LIBRARY_PATH` pointing at its CUDA libs. Its vLLM and PyTorch kernels include sm_87 (checked with `cuobjdump`) and PyTorch sees the Orin as (8, 7).
2. Run SoloSpec's `runtime.py compose` and `install`, then `prepare.py --adapter ...` (add `--chain` for linear mode). Adapter and runtime hashes verified.
3. Set `TORCH_CUDA_ARCH_LIST=8.7 FLASHINFER_CUDA_ARCH_LIST=8.7`, put the image's `ninja` on PATH (FlashInfer JIT-builds kernels for sm_87), and give Triton a `pyconfig.h` shim through `C_INCLUDE_PATH`. First start JIT-compiles for several minutes.
4. Serve with `--enforce-eager --gpu-memory-utilization 0.6` and the chain adapter. Needs Ollama and ComfyUI stopped (about 52 GB otherwise in use).

**Limits found**
- **Tree mode (the 3x headline) is Blackwell only.** SoloSpec raises "tree verification requires a GPU with compute capability 10.x or 12.x". Only linear chain drafting runs on Ampere.
- **No CUDA graphs:** the draft block needs full CUDA graphs, which the FlashInfer attention backend does not provide here, so everything runs eager (slow kernel launches).
- **No fused SoloSpec kernels** (fused Mamba and MoE kernels need SM100/SM120), and NVFP4 runs through the Marlin weight-only fallback.
- The test files (about 50 GB: unpacked image, weights, adapter) were deleted from the Orin on 22 Dec; the recipe above rebuilds them in about 30 minutes. Ollama and ComfyUI were paused for the runs and restored afterwards.

**Decision:** not worth adopting now. Revisit if upstream adds CUDA-graph support for the FlashInfer backend on Ampere or a non-Blackwell tree path. The cheaper lever today is the existing ninfer MTP engine (about 45 tok/s on a 35B-A3B model).

## Benchmark script
`bench/llm_decode_bench.py` (stdlib only). Example:
```
python3 bench/llm_decode_bench.py --url http://127.0.0.1:30000 --backend sglang --label solospec-fp4 --out results.jsonl
python3 bench/llm_decode_bench.py --url http://127.0.0.1:8080 --backend openai --label baseline-qwen4 --out results.jsonl
```
It reports median end-to-end tok/s and (openai backend, streamed) decode tok/s per prompt, the geomeans, average INA3221 rail watts over the measured runs and tok/s per watt. Syntax-checked here; not yet run against a live server.

## Sources
- https://huggingface.co/nvidia/Qwen3.8-27B-SoloSpec
- https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Lightning-30B-A3B-SoloSpec
- https://github.com/NVlabs/SoloSpec
- https://explainx.ai/blog/nvidia-solospec-nemotron-3-5-lightning-self-speculative-decoding-lora-litetree-adapter-claimed-vs-verified-december-2026

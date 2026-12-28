#!/usr/bin/env python3
"""LoRA fine-tune a tiny model on train.jsonl, merge it, save HF weights.

  train.py --base LiquidAI/LFM3-1.7B --out out/lfm3 [--epochs 3]
"""
import argparse, json, math, os, random, time

import torch
from peft import LoraConfig, get_peft_model
from transformers import AutoModelForCausalLM, AutoTokenizer

import bench, tasks

MARK = "<|im_start|>assistant\n"


def messages(row, system):
    user = {"role": "user", "content": row["q"]}
    head = [{"role": "system", "content": system[row["task"]]}, user]
    if row["task"] == "route":
        reply = {"role": "assistant", "content": json.dumps({"resident": row["label"]})}
    elif row["task"] == "kind":
        reply = {"role": "assistant", "content": json.dumps({"kind": row["label"]})}
    elif row["tool"]:
        reply = {"role": "assistant", "content": "", "tool_calls": [{"type": "function", "function": {"name": row["tool"], "arguments": row["args"]}}]}
    else:
        reply = {"role": "assistant", "content": "No tool is needed for that."}
    return head + [reply]


def encode(tok, row, system, extra):
    kw = dict(tokenize=False, **extra)
    if row["task"] == "tool":
        kw["tools"] = tasks.TOOLS
    text = tok.apply_chat_template(messages(row, system), **kw)
    cut = text.rindex(MARK) + len(MARK)
    ids = tok(text, add_special_tokens=False)["input_ids"]
    n = len(tok(text[:cut], add_special_tokens=False)["input_ids"])
    return ids, [-100] * n + ids[n:]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--batch", type=int, default=4)
    ap.add_argument("--accum", type=int, default=2, help="batches per optimizer step")
    ap.add_argument("--cap-gb", type=float, default=float(os.environ.get("TINY_CAP_GB", 5.5)), help="hard GPU memory cap: the live model shares this memory")
    a = ap.parse_args()
    torch.manual_seed(7)
    random.seed(7)
    total = torch.cuda.get_device_properties(0).total_memory
    torch.cuda.set_per_process_memory_fraction(min(1.0, a.cap_gb * 1024**3 / total))
    tok = AutoTokenizer.from_pretrained(a.base)
    model = AutoModelForCausalLM.from_pretrained(a.base, dtype=torch.bfloat16).to("cuda")

    if a.epochs:
        extra = {"enable_thinking": False} if "Qwen" in a.base else {}
        system = bench.system_prompts()
        rows = [json.loads(line) for line in open("train.jsonl")]
        data = [encode(tok, r, system, extra) for r in rows]
        print(f"{len(data)} examples, max {max(len(i) for i, _ in data)} tokens", flush=True)
        model = get_peft_model(model, LoraConfig(r=16, lora_alpha=32, lora_dropout=0.05, target_modules="all-linear", task_type="CAUSAL_LM"))
        model.print_trainable_parameters()
        model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
        model.enable_input_require_grads()
        model.train()
        steps = a.epochs * math.ceil(math.ceil(len(data) / a.batch) / a.accum)
        opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=2e-4)
        sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=2e-4, total_steps=steps, pct_start=0.1)
        pad = tok.pad_token_id if tok.pad_token_id is not None else tok.eos_token_id
        step, t0 = 0, time.time()
        for _ in range(a.epochs):
            random.shuffle(data)
            batches = range(0, len(data), a.batch)
            for n, i in enumerate(batches, 1):
                chunk = data[i:i + a.batch]
                width = max(len(ids) for ids, _ in chunk)
                ids = torch.tensor([x + [pad] * (width - len(x)) for x, _ in chunk], device="cuda")
                labels = torch.tensor([y + [-100] * (width - len(y)) for _, y in chunk], device="cuda")
                mask = torch.tensor([[1] * len(x) + [0] * (width - len(x)) for x, _ in chunk], device="cuda")
                # Logits only where there is a label: the full table would not fit beside the live model.
                target = labels[:, 1:]
                keep = (target != -100).any(0).nonzero().squeeze(1)
                logits = model(input_ids=ids, attention_mask=mask, use_cache=False, logits_to_keep=keep).logits
                loss = torch.nn.functional.cross_entropy(logits.float().flatten(0, 1), target[:, keep].flatten(), ignore_index=-100)
                (loss / a.accum).backward()
                if n % a.accum and n < len(batches):
                    continue
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                opt.step()
                sched.step()
                opt.zero_grad()
                step += 1
                if step % 25 == 0 or step == steps:
                    print(f"step {step}/{steps} loss {loss.item():.4f} peak {torch.cuda.max_memory_allocated()/1e9:.1f} GB {time.time()-t0:.0f}s", flush=True)
        model = model.merge_and_unload()

    model.save_pretrained(a.out)
    tok.save_pretrained(a.out)
    print("saved", a.out)


if __name__ == "__main__":
    main()

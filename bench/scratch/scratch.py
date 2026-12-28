#!/usr/bin/env python3
"""Tiny models from random weights for two Shelter jobs: route and job kind.

Compares, on the same hand-written cases and the same training rows:
  ngram      linear classifier on character n-grams (no neural language model)
  xs/s/m     small Transformer encoders, random start, own BPE tokenizer
  m-pre      m, first pretrained from scratch on public utterances (MASSIVE)
  e5-frozen  pretrained 118M encoder, only a linear layer trained
  e5-tuned   the same encoder fine-tuned end to end
The test cases are never trained on and nothing is tuned against them.
"""
import argparse, gzip, json, math, os, random, statistics, time, zlib

import torch
import torch.nn.functional as F
from torch import nn

import tasks, tasks_hard

DEV = "cuda" if torch.cuda.is_available() else "cpu"
HEADS = {"route": list(tasks.RESIDENTS), "kind": list(tasks.KINDS)}
LABELS = [(t, l) for t, ls in HEADS.items() for l in ls]
INDEX = {x: i for i, x in enumerate(LABELS)}
MASK = {t: torch.tensor([x[0] == t for x in LABELS], device=DEV) for t in HEADS}
TEST = {"route": [(q, w) for m in (tasks, tasks_hard) for q, w in m.ROUTE],
        "kind": [(q, w) for m in (tasks, tasks_hard) for q, w in m.KIND]}
SIZES = {"xs": (64, 2, 4), "s": (128, 4, 4), "m": (256, 6, 8)}  # width, layers, heads
MAXLEN, VOCAB = 96, 8000


def noisy(text, rng):
    """Typos and dropped words, so small models do not memorise exact strings."""
    words = text.split()
    if len(words) > 3 and rng.random() < 0.3:
        del words[rng.randrange(len(words))]
    s = list(" ".join(words))
    for _ in range(len(s) // 40):
        i = rng.randrange(len(s))
        s[i] = rng.choice([s[i] * 2, "", rng.choice("abcdefghijklmnopqrstuvwxyz")])
    out = "".join(s)
    return out.lower() if rng.random() < 0.3 else out


def logits_for(logits, task_names):
    mask = torch.stack([MASK[t] for t in task_names])
    return logits.float().masked_fill(~mask, -1e9)


# ---------- models ----------

class NGram(nn.Module):
    buckets = 1 << 18

    def __init__(self):
        super().__init__()
        self.bag = nn.EmbeddingBag(self.buckets, len(LABELS), mode="sum")
        nn.init.zeros_(self.bag.weight)

    def forward(self, texts):
        ids, offs, weights = [], [], []
        for t in texts:
            s = f" {' '.join(t.lower().split())} "
            grams = [s[i:i + n] for n in (2, 3, 4, 5) for i in range(len(s) - n + 1)] + ["w:" + w for w in s.split()]
            offs.append(len(ids))
            ids += [zlib.crc32(g.encode()) % self.buckets for g in grams]
            weights += [1 / math.sqrt(len(grams))] * len(grams)
        d = self.bag.weight.device
        return self.bag(torch.tensor(ids, device=d), torch.tensor(offs, device=d),
                        per_sample_weights=torch.tensor(weights, device=d))


class Tiny(nn.Module):
    def __init__(self, tok, size):
        super().__init__()
        width, layers, heads = SIZES[size]
        self.tok, self.vocab = tok, tok.get_vocab_size()
        self.emb = nn.Embedding(self.vocab, width, padding_idx=0)
        self.pos = nn.Parameter(torch.zeros(1, MAXLEN, width))
        nn.init.normal_(self.emb.weight, std=0.02)
        nn.init.normal_(self.pos, std=0.02)
        layer = nn.TransformerEncoderLayer(width, heads, width * 4, 0.1, "gelu", batch_first=True, norm_first=True)
        self.enc = nn.TransformerEncoder(layer, layers, norm=nn.LayerNorm(width), enable_nested_tensor=False)
        self.head = nn.Linear(width, len(LABELS))

    def ids(self, texts):
        rows = [self.tok.encode(t).ids[:MAXLEN] or [1] for t in texts]
        n = max(map(len, rows))
        return torch.tensor([r + [0] * (n - len(r)) for r in rows], device=self.emb.weight.device)

    def hidden(self, ids):
        pad = ids == 0
        x = self.emb(ids) + self.pos[:, :ids.shape[1]]
        return self.enc(x, src_key_padding_mask=pad), ~pad

    def forward(self, texts):
        h, keep = self.hidden(self.ids(texts))
        keep = keep.unsqueeze(-1)
        return self.head((h * keep).sum(1) / keep.sum(1))


class E5(nn.Module):
    def __init__(self, tune):
        super().__init__()
        from transformers import AutoModel, AutoTokenizer
        name = "intfloat/multilingual-e5-small"
        self.tok = AutoTokenizer.from_pretrained(name)
        self.body = AutoModel.from_pretrained(name, dtype=torch.float32)
        self.tune = tune
        self.body.requires_grad_(tune)
        self.head = nn.Linear(self.body.config.hidden_size, len(LABELS))

    def forward(self, texts):
        b = self.tok(["query: " + t for t in texts], padding=True, truncation=True, max_length=MAXLEN,
                     return_tensors="pt").to(self.head.weight.device)
        if not self.tune:
            self.body.eval()
        h = self.body(**b).last_hidden_state
        m = b["attention_mask"].unsqueeze(-1)
        v = F.normalize((h * m).sum(1) / m.sum(1), dim=-1)
        return self.head(v * (1 if self.tune else 20))


# ---------- training ----------

def bpe(texts):
    from tokenizers import Tokenizer, decoders, models, normalizers, pre_tokenizers, trainers
    tok = Tokenizer(models.BPE(unk_token="[UNK]", continuing_subword_prefix="##"))
    tok.normalizer = normalizers.Sequence([normalizers.NFKC(), normalizers.Lowercase()])
    tok.pre_tokenizer = pre_tokenizers.Whitespace()
    tok.decoder = decoders.WordPiece()
    tok.train_from_iterator(texts, trainers.BpeTrainer(vocab_size=VOCAB, special_tokens=["[PAD]", "[UNK]", "[MASK]"],
                                                       continuing_subword_prefix="##", show_progress=False))
    return tok


def fit(model, rows, steps, lr, batch, seed, augment=True):
    rng = random.Random(seed)
    params = [p for p in model.parameters() if p.requires_grad]
    opt = torch.optim.AdamW(params, lr=lr, weight_decay=0.05)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=lr, total_steps=steps, pct_start=0.1)
    order = []
    model.train()
    for _ in range(steps):
        while len(order) < batch:
            order += rng.sample(range(len(rows)), len(rows))
        chunk, order = [rows[i] for i in order[:batch]], order[batch:]
        texts = [noisy(r["q"], rng) if augment else r["q"] for r in chunk]
        y = torch.tensor([INDEX[r["task"], r["label"]] for r in chunk], device=DEV)
        loss = F.cross_entropy(logits_for(model(texts), [r["task"] for r in chunk]), y, label_smoothing=0.05)
        opt.zero_grad()
        loss.backward()
        torch.nn.utils.clip_grad_norm_(params, 1.0)
        opt.step()
        sched.step()
    model.eval()
    return model


def pretrain(model, texts, steps, seed, batch=256, lr=6e-4):
    """Masked-word prediction from random weights (BERT style, tied output layer)."""
    rng = random.Random(seed)
    head = nn.Sequential(nn.Linear(model.emb.embedding_dim, model.emb.embedding_dim), nn.GELU(),
                         nn.LayerNorm(model.emb.embedding_dim)).to(DEV)
    params = [p for p in [*model.parameters(), *head.parameters()]]
    opt = torch.optim.AdamW(params, lr=lr, weight_decay=0.05)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=lr, total_steps=steps, pct_start=0.05)
    model.train()
    for step in range(steps):
        ids = model.ids(rng.sample(texts, batch))
        hide = (torch.rand(ids.shape, device=DEV) < 0.15) & (ids > 2)
        hide[:, 0] |= ~hide.any(1)
        h, _ = model.hidden(ids.masked_fill(hide, 2))
        loss = F.cross_entropy(head(h[hide]) @ model.emb.weight.T, ids[hide])
        opt.zero_grad()
        loss.backward()
        torch.nn.utils.clip_grad_norm_(params, 1.0)
        opt.step()
        sched.step()
        if step % 500 == 0 or step == steps - 1:
            print(f"  pretrain {step}/{steps} loss {loss.item():.3f}", flush=True)


@torch.no_grad()
def predict(model, task, texts):
    out = []
    for i in range(0, len(texts), 128):
        chunk = texts[i:i + 128]
        out += logits_for(model(chunk), [task] * len(chunk)).argmax(1).tolist()
    return [LABELS[i][1] for i in out]


def score(model, dev):
    res = {}
    for task, cases in TEST.items():
        got = predict(model, task, [q for q, _ in cases])
        res[task] = sum(g == w for g, (_, w) in zip(got, cases))
        res[task + "_wrong"] = [[q, w, g] for g, (q, w) in zip(got, cases) if g != w]
    hits = sum(p == r["label"] for t in HEADS for rows in [[r for r in dev if r["task"] == t]]
               for p, r in zip(predict(model, t, [r["q"] for r in rows]), rows))
    res["dev_acc"] = hits / max(len(dev), 1)
    return res


@torch.no_grad()
def cpu_ms(model):
    """Median time for one message on one CPU core."""
    threads = torch.get_num_threads()
    torch.set_num_threads(1)
    model.cpu()
    for t in MASK:
        MASK[t] = MASK[t].cpu()
    times = []
    for q, _ in TEST["route"]:
        t0 = time.perf_counter()
        logits_for(model([q]), ["route"]).argmax()
        times.append((time.perf_counter() - t0) * 1000)
    torch.set_num_threads(threads)
    for t in MASK:
        MASK[t] = MASK[t].to(DEV)
    model.to(DEV)
    return statistics.median(times)


def read_rows(paths):
    rows, seen = [], set()
    for p in paths:
        for line in open(p):
            r = json.loads(line)
            key = (r["task"], " ".join(r.get("q", "").lower().split()))
            if r["task"] in HEADS and key not in seen:
                seen.add(key)
                rows.append(r)
    return rows


def massive_texts():
    from huggingface_hub import hf_hub_download
    out = []
    for lang in ("en", "de", "fr", "it", "es", "mt"):
        for split in ("train", "validation"):
            try:
                path = hf_hub_download("mteb/amazon_massive_intent", f"{split}/{lang}.json.gz", repo_type="dataset")
            except Exception as e:
                print("skip", lang, split, type(e).__name__)
                continue
            out += [json.loads(line)["text"] for line in gzip.open(path, "rt")]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=os.path.expanduser("~/ndn-bench/tiny/train.jsonl"))
    ap.add_argument("--extra", default="gen2.jsonl")
    ap.add_argument("--out", default="results.json")
    ap.add_argument("--models", default="ngram,xs,s,m,m-pre,e5-frozen,e5-tuned")
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--data", help="comma list of data sizes to run (default: all of them)")
    ap.add_argument("--cap-gb", type=float, default=4.0, help="GPU memory cap: the live model shares this memory")
    a = ap.parse_args()
    if DEV == "cuda":
        total = torch.cuda.get_device_properties(0).total_memory
        torch.cuda.set_per_process_memory_fraction(min(1.0, a.cap_gb * 1024**3 / total))

    base = read_rows([a.base])
    every = read_rows([a.base, a.extra])
    random.Random(1).shuffle(every)
    keys = {(r["task"], r["q"]) for r in base}
    new = [r for r in every if (r["task"], r["q"]) not in keys]
    dev, new = new[:1000], new[1000:]
    data = {"first-1.3k": base}
    if len(new) > 6000:
        data["5k"] = base + new[:5000 - len(base)]
    data["all"] = base + new
    print({k: len(v) for k, v in data.items()}, "dev", len(dev), flush=True)

    public = massive_texts() if "m-pre" in a.models else []
    results = []
    for dname, rows in data.items():
        if a.data and dname not in a.data.split(","):
            continue
        tok = bpe([r["q"] for r in rows] + public[::4])
        for name in a.models.split(","):
            for seed in range(1 if name in ("ngram", "e5-frozen", "m-pre") else a.seeds):
                torch.manual_seed(seed)
                steps = max(1200, len(rows) * 8 // 64)
                t0 = time.time()
                if name == "ngram":
                    model = fit(NGram().to(DEV), rows, steps, 0.5, 64, seed)
                elif name in SIZES:
                    model = fit(Tiny(tok, name).to(DEV), rows, steps, 1e-3, 64, seed)
                elif name == "m-pre":
                    model = Tiny(tok, "m").to(DEV)
                    pretrain(model, public + [r["q"] for r in rows], 2000, seed, batch=128)
                    model = fit(model, rows, steps, 3e-4, 64, seed)
                elif name == "e5-frozen":
                    model = fit(E5(False).to(DEV), rows, steps, 1e-2, 64, seed, augment=False)
                else:
                    model = fit(E5(True).to(DEV), rows, max(400, len(rows) * 3 // 32), 3e-5, 32, seed)
                res = {"data": dname, "rows": len(rows), "model": name, "seed": seed, "train_s": time.time() - t0,
                       "params": sum(p.numel() for p in model.parameters()), **score(model, dev)}
                if seed == 0:
                    try:
                        res["cpu_ms"] = cpu_ms(model)
                    except (RuntimeError, NotImplementedError) as e:
                        # Some loaded encoders bind CUDA-only kernels and cannot move to CPU.
                        print("no cpu timing:", type(e).__name__)
                        for t in MASK:
                            MASK[t] = MASK[t].to(DEV)
                        model.to(DEV)
                    if dname == "all":
                        os.makedirs("out", exist_ok=True)
                        state = {k: v.cpu() for k, v in model.state_dict().items()}
                        torch.save(state, f"out/{name}.pt")
                        if hasattr(model, "tok") and name in (*SIZES, "m-pre"):
                            model.tok.save(f"out/{name}.tokenizer.json")
                results.append(res)
                json.dump(results, open(a.out, "w"), indent=1, ensure_ascii=False)
                print(f"{dname:10} {name:9} seed {seed} route {res['route']}/{len(TEST['route'])} "
                      f"kind {res['kind']}/{len(TEST['kind'])} dev {res['dev_acc']:.3f} "
                      f"params {res['params']:,} train {res['train_s']:.0f}s cpu {res.get('cpu_ms', 0):.1f}ms", flush=True)
                del model
                torch.cuda.empty_cache()
    print("DONE", flush=True)


if __name__ == "__main__":
    main()

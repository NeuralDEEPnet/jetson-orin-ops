# NDN gateway: local models first, cloud spillover under a hard monthly cap

`ndn_gateway.py` is the OpenAI-compatible front door on the Orin (`127.0.0.1:8800`, user service `ndn-gateway`,
config `~/.config/ndn/gateway.json`). Local models answer first. This adds an **optional cloud spillover with a hard
monthly spend cap of $200**, and an alert at 80%.

## When the cloud is used

Only for `POST /v1/chat/completions`, only when the Orin cannot serve the request right now:

| Reason | Meaning |
|---|---|
| `heavy` | a design job holds the heavy lock (or the `heavy_job` marker exists) |
| `busy` | the local queue stayed full for `queue_wait_s` |
| `down` | the local upstream (Ollama etc.) did not answer |

It is never used for models not listed in `cloud.models` (so private models such as `medgemma*` never leave the box),
never for a key with `"allow_cloud": false`, and never for embeddings or other paths. Replies served from the cloud
carry the header `X-NDN-Served-By: cloud` and keep the local model name in `model`.

## How the cap is enforced (fail closed)

1. Before each cloud call the gateway **reserves the worst-case cost** (prompt size estimate + `max_tokens`, clamped to
   `max_output_tokens`, at the configured price x `safety_factor`). If `spent + reserved + worst case > cap`, the call is
   **not sent**; the caller gets the normal local 503 and can retry.
2. After the call the real cost is booked from the reply's `usage` (`total_tokens - prompt_tokens` is billed as output,
   so hidden thinking tokens count). No usage reported, a timeout or a 5xx: the worst case is booked. Rejected requests
   (400/401/403/404/429) cost 0.
3. Spend lives in an append-only ledger, `~/.local/state/ndn-gateway/spend.jsonl`, one UTC month at a time. It survives
   restarts. If the ledger cannot be read or written, spillover turns itself off.
4. Spillover needs `"cloud_enabled": true` **and** a complete `cloud` block (`monthly_cap_usd`, `models`,
   `prices_usd_per_mtok`, `key_file`). Anything missing: it stays off and says so in the journal.

The cap bounds what the *gateway* sends. Check the key's own quota/billing alerts in Google AI Studio too, and keep the
`prices_usd_per_mtok` table current: the cap is only as exact as those prices (the safety factor adds 25% headroom).

## The 80% alert

At `alert_pct` (default 80) of the cap, once per month (and again with "CAP REACHED" at 100%):

- a line in the journal: `journalctl --user -u ndn-gateway | grep ALERT`
- a line appended to `~/.local/state/ndn-gateway/ALERT`
- `"cloud": {"alert": "alert" | "capped", ...}` in `GET /healthz`
- a JSON `POST {"text": "..."}` to `cloud.alert_webhook_url` if set (Slack-style incoming webhook)

## Watching it

```bash
curl -s 127.0.0.1:8800/healthz | python3 -m json.tool     # cloud: month, spent_usd, reserved_usd, cap_usd, pct, alert
tail ~/.local/state/ndn-gateway/spend.jsonl                  # every cloud call: key, model, reason, usd
```

## Install / update

```bash
cp gateway/ndn_gateway.py ~/ndn-gateway/ndn_gateway.py
# add the "cloud" block from gateway/gateway.example.json to ~/.config/ndn/gateway.json, set cloud_enabled
systemctl --user restart ndn-gateway && journalctl --user -u ndn-gateway -n 5   # "cloud spillover ON: cap $200.00/month"
```

To change the cap, edit `monthly_cap_usd` and restart. To switch spillover off: `"cloud_enabled": false` and restart.

## Tests

```bash
python3 -m unittest tests/test_gateway_cap.py -v   # fake Ollama + fake cloud, no network, no keys
```

Covers: off by default, spill reasons, private model/key never leave, reserve-before-send, cap never exceeded (also
under 50 concurrent reservations), 80% alert once and not repeated after a restart, ledger failure fails closed,
month rollover, rejected calls cost nothing, key never exposed.

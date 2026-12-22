"""Tests for the gateway's cloud spend cap. No network, no secrets: a fake Ollama and a fake cloud run locally.
Run: python3 -m unittest tests/test_gateway_cap.py -v
"""
import importlib.util, json, os, sys, tempfile, threading, unittest, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

spec = importlib.util.spec_from_file_location("gw", os.path.join(os.path.dirname(__file__), "..", "gateway", "ndn_gateway.py"))
gw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gw)


def serve(handler):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


class Fake(BaseHTTPRequestHandler):
    calls = []
    usage = {"prompt_tokens": 100, "completion_tokens": 100, "total_tokens": 200}
    status = 200

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n))
        type(self).calls.append((self.path, body, self.headers.get("Authorization")))
        out = json.dumps({"choices": [{"message": {"content": "hi"}}], "usage": type(self).usage, "model": body["model"]}).encode()
        self.send_response(type(self).status)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


def make_fake():
    return type("F", (Fake,), {"calls": [], "usage": dict(Fake.usage), "status": 200})


class CapTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.local, self.cloud = make_fake(), make_fake()
        self.lsrv, self.csrv = serve(self.local), serve(self.cloud)
        self.keyfile = os.path.join(self.tmp, "cloud.env")
        open(self.keyfile, "w").write("GEMINI_API_KEY=test-secret-key\n")
        self.heavy = os.path.join(self.tmp, "heavy_job")
        gw.HEAVY_FILE = self.heavy
        gw.STUDIO_LOCK = os.path.join(self.tmp, "no-such-lock")  # isolate from a real design job on the host
        self.conf = os.path.join(self.tmp, "gw.json")
        self.cap = 1.0
        self.reload()

    def tearDown(self):
        self.lsrv.shutdown(); self.csrv.shutdown()

    def reload(self, **over):
        lport, cport = self.lsrv.server_address[1], self.csrv.server_address[1]
        c = {"listen": "127.0.0.1:0", "keys": {"sk-ndn-a": {"name": "a", "rpm": 1000}, "sk-ndn-priv": {"name": "priv", "rpm": 1000, "allow_cloud": False}},
             "routes": {"qwen": f"http://127.0.0.1:{lport}", "medgemma": f"http://127.0.0.1:{lport}"},
             "queue_wait_s": 0.2, "cloud_enabled": True,
             "cloud": {"base_url": f"http://127.0.0.1:{cport}/v1", "key_file": self.keyfile, "state_dir": os.path.join(self.tmp, "state"),
                       "monthly_cap_usd": self.cap, "alert_pct": 80, "models": {"qwen": "cloud-model"},
                       "prices_usd_per_mtok": {"cloud-model": {"in": 1000.0, "out": 1000.0}}, "safety_factor": 1.0,
                       "max_output_tokens": 100, "default_max_tokens": 100}}
        c.update(over)
        json.dump(c, open(self.conf, "w"))
        gw.CONF = self.conf
        gw.load()
        self.srv = serve(gw.H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def post(self, model="qwen", key="sk-ndn-a", path="/v1/chat/completions"):
        req = urllib.request.Request(self.url + path, json.dumps({"model": model, "messages": [{"role": "user", "content": "hi"}]}).encode(),
                                     {"Authorization": "Bearer " + key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, r.headers.get("X-NDN-Served-By"), json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, None, json.load(e)

    def go_heavy(self):
        open(self.heavy, "w").close()

    def test_off_by_default_when_not_enabled(self):
        self.reload(cloud_enabled=False)
        self.go_heavy()
        self.assertEqual(self.post()[0], 503)
        self.assertEqual(self.cloud.calls, [])
        self.assertIsNone(gw.budget)

    def test_incomplete_config_stays_off(self):
        self.reload(cloud={"monthly_cap_usd": 200})
        self.assertIsNone(gw.budget)

    def test_local_served_when_free_and_cloud_unused(self):
        code, by, _ = self.post()
        self.assertEqual((code, by), (200, None))
        self.assertEqual(self.cloud.calls, [])

    def test_spills_when_heavy_and_books_cost(self):
        self.go_heavy()
        code, by, obj = self.post()
        self.assertEqual((code, by, obj["model"]), (200, "cloud", "qwen"))
        self.assertEqual(self.cloud.calls[0][1]["model"], "cloud-model")
        self.assertEqual(self.cloud.calls[0][1]["max_tokens"], 100)
        self.assertEqual(self.cloud.calls[0][2], "Bearer test-secret-key")
        self.assertAlmostEqual(gw.budget.status()["spent_usd"], 0.2, places=4)  # 200 tokens * $1000/M

    def test_spills_when_upstream_down(self):
        self.lsrv.shutdown(); self.lsrv.server_close()
        self.assertEqual(self.post()[:2], (200, "cloud"))

    def test_spills_when_busy(self):
        gw.sems[self.local_url()].acquire()
        try:
            self.assertEqual(self.post()[:2], (200, "cloud"))
        finally:
            gw.sems[self.local_url()].release()

    def local_url(self):
        return gw.cfg["routes"]["qwen"]

    def test_private_model_never_goes_to_cloud(self):
        self.go_heavy()
        self.assertEqual(self.post("medgemma")[0], 503)
        self.assertEqual(self.cloud.calls, [])

    def test_key_with_allow_cloud_false_never_goes_to_cloud(self):
        self.go_heavy()
        self.assertEqual(self.post(key="sk-ndn-priv")[0], 503)
        self.assertEqual(self.cloud.calls, [])

    def test_only_chat_completions_spill(self):
        self.go_heavy()
        self.assertEqual(self.post(path="/v1/embeddings")[0], 503)
        self.assertEqual(self.cloud.calls, [])

    def test_cap_is_never_exceeded(self):
        self.go_heavy()
        self.cap = 0.5  # each call books $0.20 (reserve worst case: ~$0.2+)
        self.reload()
        codes = [self.post()[0] for _ in range(10)]
        st = gw.budget.status()
        self.assertLessEqual(st["spent_usd"], 0.5)
        self.assertIn(503, codes)
        self.assertEqual(codes.count(200), len(self.cloud.calls))
        n = len(self.cloud.calls)
        self.post(); self.post()
        self.assertEqual(len(self.cloud.calls), n, "no cloud calls once the cap is reached")

    def test_worst_case_reserved_before_sending(self):
        self.go_heavy()
        self.cap = 0.05  # actual cost would be 0.2, but worst case alone (>= 100 out tokens * $1000/M = 0.1) already exceeds the cap
        self.reload()
        self.assertEqual(self.post()[0], 503)
        self.assertEqual(self.cloud.calls, [], "refused before any request was sent")

    def test_alert_fires_once_at_80_percent_and_survives_restart(self):
        self.go_heavy()
        self.cap = 2.0
        self.reload()
        self.cloud.usage = {"prompt_tokens": 100, "completion_tokens": 700, "total_tokens": 800}  # $0.8 per call
        self.post()
        self.assertIsNone(gw.budget.status()["alert"])          # 40%
        self.post()
        self.assertEqual(gw.budget.status()["alert"], "alert")  # 80%
        self.post()                                              # 120% of... capped
        alert_file = os.path.join(self.tmp, "state", "ALERT")
        lines = open(alert_file).read().splitlines()
        self.assertEqual(sum("CAP REACHED" not in l for l in lines), 1)  # 80% line once
        self.reload()                                            # restart: no second alert
        self.post()
        self.assertEqual(len(open(alert_file).read().splitlines()), len(lines))

    def test_alert_webhook_posted(self):
        hook = make_fake(); hsrv = serve(hook)
        try:
            self.go_heavy(); self.cap = 1.0
            self.reload()
            gw.budget.webhook = f"http://127.0.0.1:{hsrv.server_address[1]}/h"
            self.cloud.usage = {"prompt_tokens": 100, "completion_tokens": 700, "total_tokens": 800}
            self.post()
            for _ in range(50):
                if hook.calls: break
                threading.Event().wait(0.05)
            self.assertTrue(hook.calls and "80%" in hook.calls[0][1]["text"])
        finally:
            hsrv.shutdown()

    def test_ledger_unreadable_fails_closed(self):
        self.go_heavy()
        open(os.path.join(self.tmp, "state", "spend.jsonl"), "w").write("not json\n")
        self.reload()
        self.assertEqual(self.post()[0], 503)
        self.assertEqual(self.cloud.calls, [])

    def test_spend_persists_across_restart(self):
        self.go_heavy()
        self.post()
        before = gw.budget.status()["spent_usd"]
        self.reload()
        self.assertEqual(gw.budget.status()["spent_usd"], before)

    def test_month_rollover_resets_spend(self):
        b = gw.CloudBudget(os.path.join(self.tmp, "r", "s.jsonl"), 10, now=lambda: 1767225600 + 15 * 86400)  # 2026-01-15
        b.reserve(1); b.settle(1, 1)
        self.assertEqual(b.status()["spent_usd"], 1.0)
        b.now = lambda: 1767225600 + 50 * 86400  # next month
        self.assertEqual(b.status()["spent_usd"], 0.0)

    def test_concurrent_reservations_cannot_overshoot(self):
        b = gw.CloudBudget(os.path.join(self.tmp, "c", "s.jsonl"), 1.0)
        ok = []
        ts = [threading.Thread(target=lambda: ok.append(b.reserve(0.1))) for _ in range(50)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(sum(ok), 10)

    def test_cloud_http_error_not_billed_and_falls_back_to_local_failure(self):
        self.go_heavy()
        self.cloud.status = 400
        self.assertEqual(self.post()[0], 503)
        self.assertEqual(gw.budget.status()["spent_usd"], 0.0)

    def test_key_never_in_logs_or_health(self):
        self.go_heavy(); self.post()
        h = json.load(urllib.request.urlopen(self.url + "/healthz"))
        self.assertNotIn("test-secret-key", json.dumps(h))
        self.assertEqual(h["cloud"]["cap_usd"], self.cap)


if __name__ == "__main__":
    unittest.main()

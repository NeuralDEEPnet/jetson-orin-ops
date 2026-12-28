import base64, json, os, sys, threading, time, unittest, urllib.request, urllib.error
from http.server import ThreadingHTTPServer

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "helper"))
import shelter_helper as h

PEOPLE = [{"slug": "cad", "about": "checks 3D prints"}, {"slug": "seo", "about": "audits llms.txt"}]


def body(text="will my bracket print?", residents=PEOPLE):
    return json.dumps({"text": text, "residents": residents}).encode()


class Helper(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.private = Ed25519PrivateKey.generate()
        h._key = cls.private.public_key()
        h.heavy_running = lambda: False
        cls.picked = "cad"
        h.ask_model = lambda payload, timeout: {"message": {"content": json.dumps({"resident": cls.picked})}}
        h.route.__defaults__ = (h.ask_model,)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), h.H)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        h._calls.clear()
        h._seen.clear()
        type(self).picked = "cad"

    def post(self, data, key=None, stamp=None, path="/v1/route"):
        stamp = stamp or str(int(time.time()))
        sig = base64.b64encode((key or self.private).sign(stamp.encode() + b"." + data)).decode()
        req = urllib.request.Request(f"http://127.0.0.1:{self.server.server_port}{path}", data,
                                     {"X-Shelter-Time": stamp, "X-Shelter-Signature": sig})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read())

    def test_signed_request_gets_a_resident(self):
        status, out = self.post(body())
        self.assertEqual((status, out["resident"]), (200, "cad"))

    def test_none_and_unknown_slugs_become_null(self):
        for pick in ("none", "not-listed"):
            type(self).picked = pick
            h._seen.clear()
            self.assertIsNone(self.post(body())[1]["resident"])

    def test_refuses_other_keys_old_stamps_and_replays(self):
        self.assertEqual(self.post(body(), key=Ed25519PrivateKey.generate())[0], 401)
        self.assertEqual(self.post(body(), stamp=str(int(time.time()) - 600))[0], 401)
        stamp = str(int(time.time()))
        self.assertEqual(self.post(body(), stamp=stamp)[0], 200)
        self.assertEqual(self.post(body(), stamp=stamp)[0], 401)

    def test_refuses_bad_input_and_other_paths(self):
        self.assertEqual(self.post(body(text="x" * 501))[0], 400)
        self.assertEqual(self.post(body(residents=[]))[0], 400)
        self.assertEqual(self.post(b"x" * 40_000)[0], 413)
        self.assertEqual(self.post(body(), path="/v1/chat/completions")[0], 404)

    def test_busy_during_a_design_job(self):
        h.heavy_running = lambda: True
        try:
            self.assertEqual(self.post(body())[0], 503)
        finally:
            h.heavy_running = lambda: False

    def test_rate_limit(self):
        h._calls.extend([time.time()] * h.PER_MINUTE)
        self.assertEqual(self.post(body())[0], 429)


if __name__ == "__main__":
    unittest.main()

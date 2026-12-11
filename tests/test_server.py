import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fincakg.server import App, make_handler  # noqa: E402


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = App(ROOT / "data")
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(cls.app))
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.docs = cls.app.sample()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def get(self, path):
        with urllib.request.urlopen(self.base + path) as r:
            return r.status, r.read()

    def post(self, path, body):
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_index_and_static(self):
        status, body = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn(b"fincakg-lite", body)
        self.assertEqual(self.get("/static/app.js")[0], 200)

    def test_static_traversal_blocked(self):
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.get("/static/../server.py")
        self.assertEqual(cm.exception.code, 404)

    def test_build_returns_both_graphs_and_trace(self):
        status, r = self.post("/api/build", {"docs": self.docs})
        self.assertEqual(status, 200)
        self.assertGreater(r["onto"]["stats"]["relations"], r["plain"]["stats"]["relations"])
        self.assertEqual(len(r["trace"]), r["log"]["sentences"])
        gained = [t for t in r["trace"] if len(t.get("pairs_onto", [])) > len(t.get("pairs_plain", []))]
        self.assertTrue(gained)

    def test_explore(self):
        status, r = self.post("/api/explore", {"docs": self.docs, "anchor": "Bad debt", "graph": "onto", "depth": 2})
        self.assertEqual(status, 200)
        self.assertIn("Derivative (finance)", [c for c, _ in r["direct_causes"]])
        self.assertTrue(r["inferred_causes"])
        self.assertIn("Derivative (finance)", r["evidence"])

    def test_validation_errors(self):
        self.assertEqual(self.post("/api/build", {"docs": {}})[0], 400)
        self.assertEqual(self.post("/api/build", {"docs": {"a": 3}})[0], 400)
        self.assertEqual(self.post("/api/explore", {"docs": self.docs})[0], 400)

    def test_eval(self):
        status, body = self.get("/api/eval")
        r = json.loads(body)
        self.assertEqual(status, 200)
        self.assertIn("step1", r["scores"])
        self.assertEqual(len(r["examples"]), 15)

    def test_bonding_option(self):
        status, cart = self.post("/api/build", {"docs": self.docs})
        status2, clause = self.post("/api/build", {"docs": self.docs, "bonding": "clause"})
        self.assertEqual((status, status2), (200, 200))
        self.assertEqual((cart["bonding"], clause["bonding"]), ("cartesian", "clause"))
        edges = {(e["source"], e["target"]) for e in clause["onto"]["edges"]}
        self.assertIn(("Inflation", "Cost of goods sold"), edges)
        status, err = self.post("/api/build", {"docs": self.docs, "bonding": "nope"})
        self.assertEqual(status, 400)

    def test_eval_has_edge_scores(self):
        _, body = self.get("/api/eval")
        edges = json.loads(body)["edges"]
        self.assertEqual(set(edges["table"]), {"cartesian", "clause"})
        self.assertEqual(len(edges["bootstrap"]), 3)

    def test_explore_returns_ranked_hypotheses(self):
        status, r = self.post("/api/explore", {"docs": self.docs, "anchor": "Bad debt", "depth": 2})
        self.assertEqual(status, 200)
        self.assertTrue(all("evidence" in h and "score" in h for h in r["inferred_causes"]))


if __name__ == "__main__":
    unittest.main()

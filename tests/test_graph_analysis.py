"""Runs the Graph tab's pure analysis code (static/analysis.js) under node."""

import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fincakg.server import App  # noqa: E402

SCRIPT = ROOT / "src/fincakg/static/analysis.js"


def edges(*pairs):
    return [{"source": s, "target": t, "weight": 1} for s, t in pairs]


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class GraphAnalysisTests(unittest.TestCase):
    def run_js(self, expr, data):
        code = (f"const K = require({json.dumps(str(SCRIPT))});"
                f"const d = JSON.parse(require('fs').readFileSync(0, 'utf8'));"
                f"console.log(JSON.stringify({expr}));")
        out = subprocess.run(["node", "-e", code], input=json.dumps(data), capture_output=True, text=True, check=True)
        return json.loads(out.stdout)

    def test_paths_are_shortest_first_and_survive_loops(self):
        data = edges(("A", "B"), ("B", "C"), ("A", "C"), ("C", "A"), ("C", "D"))
        paths = self.run_js("K.findPaths(d, 'A', 'D').map(p => p.map(e => e.source + e.target))", data)
        self.assertEqual(paths, [["AC", "CD"], ["AB", "BC", "CD"]])
        self.assertEqual(self.run_js("K.findPaths(d, 'D', 'A')", data), [])

    def test_drivers_count_downstream_terms(self):
        top = self.run_js("K.drivers(d)", edges(("A", "B"), ("B", "C"), ("X", "C")))
        self.assertEqual(top[0], {"id": "A", "direct": 1, "reach": 2, "root": True})
        self.assertFalse(next(d for d in top if d["id"] == "B")["root"])

    def test_layers_increase_along_causal_links_and_ignore_the_closing_link_of_a_loop(self):
        layer = dict(self.run_js("[...K.layers(d)]", edges(("A", "B"), ("B", "C"), ("A", "C"), ("C", "B"))))
        self.assertEqual(layer, {"A": 0, "B": 1, "C": 2})

    def test_gain_and_reports_agree_with_the_pipeline(self):
        app = App(ROOT / "data")
        docs = app.sample()
        for bonding in ("cartesian", "clause"):
            built = app.build_payload(docs, bonding)
            plain, onto = ({(e["source"], e["target"]) for e in built[g]["edges"]} for g in ("plain", "onto"))
            gain = self.run_js("[...K.ontologyGain(d.plain, d.onto).edges].map(JSON.parse)", built)
            self.assertEqual({tuple(e) for e in gain}, onto - plain)
            parts = self.run_js(f"{json.dumps(list(docs))}.map(n => K.forReport(d.onto, d.trace, n, 'onto').edges)", built)
            self.assertEqual({(e["source"], e["target"]) for p in parts for e in p}, onto)
            self.assertEqual(sum(e["weight"] for p in parts for e in p), built["onto"]["stats"]["relations"])

    def test_minimum_score_keeps_unscored_links(self):
        data = {"edges": edges(("A", "B"), ("B", "C"), ("C", "D")), "taxonomy": [],
                "nodes": [{"id": n, "types": []} for n in "ABCD"]}
        data["edges"][0]["score"], data["edges"][1]["score"] = 0.9, 0.2
        g = self.run_js("K.aboveScore(d, 0.5)", data)
        self.assertEqual([e["source"] for e in g["edges"]], ["A", "C"])


if __name__ == "__main__":
    unittest.main()

"""Local web UI: a small JSON API over the pipeline plus static files.

Standard library only. Binds to 127.0.0.1 by default; there is no
authentication, so do not expose it on a public interface.
"""

from __future__ import annotations

import hashlib
import json
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .checker import LinkChecker, evaluate_checker
from .evaluate import compare_bonding, evaluate, evaluate_edges, load_gold, paired_bootstrap
from .graph import CausalKG
from .pipeline import Pipeline, Resources, read_documents
from .steps import BONDERS, ConnectiveSpanIdentifier, LexiconSentenceClassifier

STATIC = Path(__file__).resolve().parent / "static"
MAX_BODY = 2 * 1024 * 1024  # 2 MiB of text is plenty for an interactive demo
MAX_DOCS = 50
CONTENT_TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml"}


def graph_payload(kg: CausalKG, links: dict[tuple[str, str], dict] | None = None) -> dict:
    links = links or {}
    degree: dict[str, int] = {}
    for c, e in kg.causal:
        degree[c] = degree.get(c, 0) + 1
        degree[e] = degree.get(e, 0) + 1
    nodes = [
        {"id": n, "types": sorted(t), "degree": degree.get(n, 0)}
        for n, t in sorted(kg.node_types.items())
        if n in degree or t & {"FIBO_concept", "FIBO_instance"}
    ]
    ids = {n["id"] for n in nodes}
    return {
        "name": kg.name,
        "stats": kg.stats(),
        "nodes": nodes,
        "edges": [
            {"source": c, "target": e, "weight": w, "docs": len(kg.edge_docs.get((c, e), ())),
             "evidence": kg.evidence.get((c, e), []),
             **({"score": links[c, e]["score"], "why": links[c, e]["why"]} if (c, e) in links else {})}
            for (c, e), w in sorted(kg.causal.items())
        ],
        "taxonomy": [
            {"source": a, "target": b, "rel": rel}
            for rel, edges in (("subClassOf", kg.subclass_of), ("type", kg.type_of))
            for a, b in sorted(edges)
            if a in ids and b in ids
        ],
    }


class App:
    """Holds resources and caches the most recent build."""

    def __init__(self, data_dir: Path, ontology: Path | None = None):
        self.data_dir = data_dir
        self.resources = Resources.from_dir(data_dir, ontology)
        self._lock = threading.Lock()
        self._cache: tuple[str, tuple] | None = None
        self._eval: dict | None = None
        # The link checker learns from the labelled edges; without them there are no scores.
        gold = data_dir / "gold_edges.jsonl"
        self.checker = LinkChecker(load_gold(gold), self.resources) if gold.is_file() else None

    def sample(self) -> dict[str, str]:
        return read_documents(self.data_dir / "sample_reports")

    def build(self, docs: dict[str, str], bonding: str = "cartesian"):
        key = hashlib.sha256(json.dumps([bonding, docs], sort_keys=True).encode()).hexdigest()
        with self._lock:
            if self._cache and self._cache[0] == key:
                return self._cache[1]
            result = Pipeline(self.resources, bonder=BONDERS[bonding]()).run(docs)
            self._cache = (key, result)
            return result

    def build_payload(self, docs: dict[str, str], bonding: str = "cartesian") -> dict:
        plain, onto, log = self.build(docs, bonding)
        trace = log.trace
        best: dict[tuple[str, str], dict] = {}
        if self.checker:
            trace = [{**t, "links": self.checker.score(t["sentence"], t["pairs_onto"])} if t.get("pairs_onto") else t
                     for t in trace]
            for link in (x for t in trace for x in t.get("links", ())):
                key = (link["cause"], link["effect"])  # a link is as good as its best supporting sentence
                if key not in best or link["score"] > best[key]["score"]:
                    best[key] = link
        return {
            "bonding": bonding,
            "log": {k: v for k, v in vars(log).items() if k not in {"spans", "trace", "mentions"}},
            "trace": trace,
            "plain": graph_payload(plain, best),
            "onto": graph_payload(onto, best),
        }

    def explore(self, docs: dict[str, str], anchor: str, graph: str, depth: int, bonding: str = "cartesian") -> dict:
        plain, onto, log = self.build(docs, bonding)
        kg = onto if graph == "onto" else plain
        result = kg.explore(anchor, self.resources.ontology if graph == "onto" else None, depth,
                            mentions=log.mentions, sentences=log.sentence_texts())
        result["effects"] = kg.effects_of(anchor)
        result["types"] = sorted(kg.node_types.get(anchor, ()))
        result["evidence"] = {c: kg.evidence.get((c, anchor), []) for c, _ in result["direct_causes"]}
        result["effect_evidence"] = {e: kg.evidence.get((anchor, e), []) for e, _ in result["effects"]}
        return result

    def eval_payload(self) -> dict:
        gold = load_gold(self.data_dir / "gold_spans.jsonl")
        scores = evaluate(gold, LexiconSentenceClassifier(), ConnectiveSpanIdentifier())
        rows = {k: {"precision": v.precision, "recall": v.recall, "f1": v.f1, "tp": v.tp, "fp": v.fp, "fn": v.fn}
                for k, v in scores.items()}
        ident, clf = ConnectiveSpanIdentifier(), LexiconSentenceClassifier()
        examples = []
        for ex in gold:
            pred_causal = clf.is_causal(ex["sentence"])
            out = ident.identify(ex["sentence"]) if pred_causal and ex["causal"] else None
            examples.append({
                **ex,
                "pred_causal": pred_causal,
                "pred_cause": out.cause if out else None,
                "pred_effect": out.effect if out else None,
            })
        return {"scores": rows, "examples": examples, "edges": self.edge_payload()}

    def edge_payload(self) -> dict:
        """Edge-level evaluation (Steps 1-4); deterministic, so computed once."""
        if self._eval is None:
            gold = load_gold(self.data_dir / "gold_edges.jsonl")
            a = Pipeline(self.resources, bonder=BONDERS["cartesian"]())
            b = Pipeline(self.resources, bonder=BONDERS["clause"]())
            test = [e for e in gold if e.get("split") == "test"]
            self._eval = {
                "table": compare_bonding(gold, self.resources),
                "bootstrap": [
                    {"label": "Clause-aware vs Cartesian, FinCaKG-Onto, test split",
                     **paired_bootstrap(test, a, b, "onto")},
                    {"label": "Clause-aware vs Cartesian, FinCaKG-Onto, all sentences",
                     **paired_bootstrap(gold, a, b, "onto")},
                    {"label": "FinCaKG-Onto vs FinCaKG, Cartesian (paper), all sentences",
                     **paired_bootstrap(gold, a, a, "onto", graph_a="plain")},
                ],
                "checker": evaluate_checker(gold, self.resources),
                "examples": {
                    "cartesian": evaluate_edges(gold, a)["examples"],
                    "clause": evaluate_edges(gold, b)["examples"],
                },
            }
        return self._eval


def _validate_docs(body: dict) -> dict[str, str]:
    docs = body.get("docs")
    if not isinstance(docs, dict) or not docs:
        raise ValueError("'docs' must be a non-empty object of {name: text}")
    if len(docs) > MAX_DOCS:
        raise ValueError(f"at most {MAX_DOCS} documents")
    if not all(isinstance(k, str) and isinstance(v, str) for k, v in docs.items()):
        raise ValueError("document names and texts must be strings")
    return docs


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        server_version = "fincakg-lite"

        def log_message(self, fmt, *args):  # quieter console
            pass

        def _send(self, status: int, body: bytes, ctype: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", f"{ctype}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, payload, status: int = 200) -> None:
            self._send(status, json.dumps(payload).encode(), "application/json")

        def _error(self, status: int, msg: str) -> None:
            self._json({"error": msg}, status)

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path == "/api/sample":
                return self._json({"docs": app.sample()})
            if path == "/api/eval":
                return self._json(app.eval_payload())
            name = "index.html" if path in ("/", "/index.html") else path.removeprefix("/static/")
            file = (STATIC / name).resolve()
            if STATIC not in file.parents or not file.is_file() or file.suffix not in CONTENT_TYPES:
                return self._error(HTTPStatus.NOT_FOUND, "not found")
            self._send(200, file.read_bytes(), CONTENT_TYPES[file.suffix])

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > MAX_BODY:
                return self._error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "body missing or larger than 2 MiB")
            try:
                body = json.loads(self.rfile.read(length))
                docs = _validate_docs(body)
                bonding = body.get("bonding", "cartesian")
                if bonding not in BONDERS:
                    raise ValueError(f"'bonding' must be one of {sorted(BONDERS)}")
                if self.path == "/api/build":
                    return self._json(app.build_payload(docs, bonding))
                if self.path == "/api/explore":
                    anchor = str(body.get("anchor", "")).strip()
                    if not anchor:
                        raise ValueError("'anchor' is required")
                    graph = "plain" if body.get("graph") == "plain" else "onto"
                    depth = max(1, min(int(body.get("depth", 1)), 4))
                    return self._json(app.explore(docs, anchor, graph, depth, bonding))
                return self._error(HTTPStatus.NOT_FOUND, "unknown endpoint")
            except (ValueError, TypeError, json.JSONDecodeError) as exc:
                return self._error(HTTPStatus.BAD_REQUEST, str(exc))

    return Handler


def serve(data_dir: Path, ontology: Path | None, host: str, port: int, open_browser: bool) -> None:
    app = App(data_dir, ontology)
    httpd = ThreadingHTTPServer((host, port), make_handler(app))
    url = f"http://{host}:{port}/"
    print(f"fincakg-lite UI running at {url}  (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()

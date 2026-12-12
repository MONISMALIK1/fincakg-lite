"""Evaluation for Steps 1 and 2, using the same metrics as the paper:
binary precision/recall/F1 for causal sentence extraction (Table 3) and
strict span-level sequence-labelling scores, as seqeval computes them, for
cause/effect span identification (Figure 2)."""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from pathlib import Path

from .steps import SentenceClassifier, SpanIdentifier, bio_tags
from .text import tokenize


@dataclass
class PRF:
    tp: int = 0
    fp: int = 0
    fn: int = 0

    @property
    def precision(self) -> float:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else 0.0

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else 0.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if p + r else 0.0

    def row(self, name: str) -> str:
        return f"{name:<10} P={self.precision:6.2%}  R={self.recall:6.2%}  F1={self.f1:6.2%}  (tp={self.tp} fp={self.fp} fn={self.fn})"


def spans_from_bio(tags: list[str]) -> set[tuple[str, int, int]]:
    """Strict BIO decoding: a span is (type, start, end); I- without B- is ignored."""
    spans: set[tuple[str, int, int]] = set()
    cur: tuple[str, int] | None = None
    for i, tag in enumerate(tags + ["O"]):
        if tag.startswith("B-") or tag == "O" or (tag.startswith("I-") and (cur is None or cur[0] != tag[2:])):
            if cur is not None:
                spans.add((cur[0], cur[1], i))
                cur = None
            if tag.startswith("B-"):
                cur = (tag[2:], i)
    return spans


def load_gold(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def evaluate(gold: list[dict], classifier: SentenceClassifier, identifier: SpanIdentifier) -> dict[str, PRF]:
    step1, per_type = PRF(), {"C": PRF(), "E": PRF()}
    for ex in gold:
        pred = classifier.is_causal(ex["sentence"])
        if pred and ex["causal"]:
            step1.tp += 1
        elif pred:
            step1.fp += 1
        elif ex["causal"]:
            step1.fn += 1
        if not ex["causal"]:
            continue
        tokens = tokenize(ex["sentence"])
        gold_spans = spans_from_bio(bio_tags(tokens, ex["cause"], ex["effect"]))
        out = identifier.identify(ex["sentence"]) if pred else None
        pred_spans = spans_from_bio(out.tags) if out else set()
        for t, prf in per_type.items():
            g = {s for s in gold_spans if s[0] == t}
            p = {s for s in pred_spans if s[0] == t}
            prf.tp += len(g & p)
            prf.fp += len(p - g)
            prf.fn += len(g - p)
    micro = PRF(*(sum(getattr(x, k) for x in per_type.values()) for k in ("tp", "fp", "fn")))
    return {"step1": step1, "CAUSE": per_type["C"], "EFFECT": per_type["E"], "span_micro": micro}


# ---------------------------------------------------------------- edges
# The paper compares the two graphs by size only (Table 5). This evaluates
# the graph itself: for each gold sentence, the (cause, effect) entity pairs
# produced by Steps 1-4 are compared with hand-labelled gold pairs.


@dataclass
class EdgeScore:
    prf: PRF
    reversed: int = 0  # predicted (a, b) where gold has (b, a): direction errors

    def as_dict(self) -> dict:
        p = self.prf
        return {"precision": p.precision, "recall": p.recall, "f1": p.f1,
                "tp": p.tp, "fp": p.fp, "fn": p.fn, "reversed": self.reversed}


def predict_edges(pipeline, sentence: str) -> tuple[set, set]:
    """Steps 1-4 on one sentence; returns (FinCaKG pairs, FinCaKG-Onto pairs)."""
    if not pipeline.classifier.is_causal(sentence):
        return set(), set()
    spans = pipeline.span_identifier.identify(sentence)
    if spans is None:
        return set(), set()
    plain, onto = pipeline.bond_pair(spans.cause, spans.effect)
    return set(plain), set(onto)


def evaluate_edges(gold: list[dict], pipeline, split: str | None = None) -> dict:
    """Micro P/R/F1 over (sentence, cause, effect) triples for both graphs."""
    scores = {"plain": EdgeScore(PRF()), "onto": EdgeScore(PRF())}
    rows = []
    for ex in gold:
        if split and ex.get("split") != split:
            continue
        g = {tuple(e) for e in ex["edges"]}
        preds = dict(zip(("plain", "onto"), predict_edges(pipeline, ex["sentence"])))
        for key, pred in preds.items():
            s = scores[key]
            s.prf.tp += len(pred & g)
            s.prf.fp += len(pred - g)
            s.prf.fn += len(g - pred)
            s.reversed += sum((b, a) in g for a, b in pred - g)
        rows.append({**ex, "pred_plain": sorted(preds["plain"]), "pred_onto": sorted(preds["onto"])})
    return {"scores": {k: v.as_dict() for k, v in scores.items()}, "examples": rows}


def compare_bonding(gold: list[dict], resources) -> dict:
    """Edge scores for every Step 4 strategy x graph x split."""
    from .pipeline import Pipeline
    from .steps import BONDERS

    out = {}
    for name, factory in BONDERS.items():
        pipe = Pipeline(resources, bonder=factory())
        out[name] = {split: evaluate_edges(gold, pipe, split)["scores"] for split in ("dev", "test")}
    return out


def _counts(pipeline, gold: list[dict], graph: str) -> list[tuple[int, int, int]]:
    idx = 0 if graph == "plain" else 1
    out = []
    for ex in gold:
        g, pred = {tuple(e) for e in ex["edges"]}, predict_edges(pipeline, ex["sentence"])[idx]
        out.append((len(pred & g), len(pred - g), len(g - pred)))
    return out


def _f1(rows) -> float:
    return PRF(*map(sum, zip(*rows))).f1 if rows else 0.0


def paired_bootstrap(gold: list[dict], pipe_a, pipe_b, graph: str = "onto",
                     n: int = 2000, seed: int = 0, graph_a: str | None = None) -> dict:
    """Paired bootstrap over sentences (Koehn 2004; Berg-Kirkpatrick et al. 2012).

    Resamples gold sentences with replacement and recomputes micro F1 for both
    systems on the same sample (system A may use another graph via graph_a,
    e.g. FinCaKG vs FinCaKG-Onto from one pipeline). Returns the observed F1 difference (B - A),
    a 95% percentile interval, and p = share of resamples where B <= A.
    """
    a, b = _counts(pipe_a, gold, graph_a or graph), _counts(pipe_b, gold, graph)
    return {**bootstrap_counts(a, b, n, seed), "resamples": n}


def bootstrap_counts(a: list[tuple[int, int, int]], b: list[tuple[int, int, int]], n: int = 2000, seed: int = 0) -> dict:
    """Paired bootstrap on per-sentence (tp, fp, fn) counts; differences are b - a."""
    rng, k = random.Random(seed), len(a)
    diffs = []
    for _ in range(n):
        ids = [rng.randrange(k) for _ in range(k)]
        diffs.append(_f1([b[i] for i in ids]) - _f1([a[i] for i in ids]))
    diffs.sort()
    return {
        "delta_f1": _f1(b) - _f1(a),
        "ci95": (diffs[int(0.025 * n)], diffs[int(0.975 * n) - 1]),
        "p_value": sum(d <= 0 for d in diffs) / n,
        "sentences": k,
    }

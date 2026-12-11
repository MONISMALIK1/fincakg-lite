"""Evaluation for Steps 1 and 2, using the same metrics as the paper:
binary precision/recall/F1 for causal sentence extraction (Table 3) and
strict span-level sequence-labelling scores, as seqeval computes them, for
cause/effect span identification (Figure 2)."""

from __future__ import annotations

import json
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
    spans, cur = set(), None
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

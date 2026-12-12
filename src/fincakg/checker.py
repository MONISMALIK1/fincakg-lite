"""Link checker: a logistic regression that scores each bonded cause -> effect pair.

Step 4 bonds keywords without asking whether a pair makes sense. This module
learns that from the hand-labelled edges: P(link is correct | text features,
ontology features). It is a pilot on a tiny gold set, so

  * settings (L2 = 1, threshold = 0.5) are fixed, not tuned on the results;
  * every reported number and every score shown for a labelled sentence comes
    from a model that did not see that sentence (leave-one-sentence-out).

Standard library only: the fit is Newton's method on <20 features.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from .evaluate import PRF, bootstrap_counts, predict_edges
from .pipeline import Pipeline, Resources
from .resources import Ontology
from .steps import _CONCESSION_RE, _CONN_RE, _INITIAL_RE, _OFFSET_RE, BONDERS
from .text import tokenize

L2 = 1.0
THRESHOLD = 0.5

# name -> (group, reason shown when the value is high, reason when it is low or None)
FEATURES: dict[str, tuple[str, str, str | None]] = {
    "extra_connective": ("text", "another causal phrase sits between the two terms", None),
    "contrast": ("text", "one term is in a 'despite' / 'compared with' / 'offset by' clause", None),
    "cause_distance": ("text", "cause is far from the causal phrase", "cause is close to the causal phrase"),
    "effect_distance": ("text", "effect is far from the causal phrase", "effect is close to the causal phrase"),
    "cause_modifier": ("text", "cause only describes the next word", None),
    "effect_modifier": ("text", "effect only describes the next word", None),
    "cause_prepositions": ("text", "cause is deep inside its phrase", "cause leads its phrase"),
    "effect_prepositions": ("text", "effect is deep inside its phrase", "effect leads its phrase"),
    "cause_nested": ("text", "cause is part of a longer term", None),
    "effect_nested": ("text", "effect is part of a longer term", None),
    "cause_onto_only": ("ontology", "cause is known only to the ontology", None),
    "effect_onto_only": ("ontology", "effect is known only to the ontology", None),
    "cause_breadth": ("ontology", "cause is a broad ontology class", None),
    "effect_breadth": ("ontology", "effect is a broad ontology class", None),
    "cause_instance": ("ontology", "cause is a specific ontology instance", None),
    "same_branch": ("ontology", "both terms are in the same ontology branch", None),
}
TEXT_FEATURES = [k for k, v in FEATURES.items() if v[0] == "text"]
ALL_FEATURES = list(FEATURES)

_PREP_RE = re.compile(r"\b(?:on|of|in|for|among|with|to|from|against|at|under|during|following)\b", re.I)
_BREAK_RE = re.compile(r"[,;.]")
_FUNCTION_WORDS = set(
    "a an and are as at because been by compared despite driven due during for from had has have in into is its led may "
    "of on or our over primarily mainly largely partly partially resulted than that the their to under was were which "
    "while with among against following rose fell increased decreased declined improved contributed caused".split()
)

Pair = tuple[str, str]
Place = tuple[int, int]  # character offsets in the sentence


# ---------------------------------------------------------------- features


class FeatureExtractor:
    def __init__(self, pipeline: Pipeline):
        self.pipeline = pipeline
        self.onto: Ontology = pipeline.resources.ontology
        self._breadth: dict[str, float] = {}

    def _places(self, sentence: str) -> dict[str, list[tuple[Place, str]]]:
        """entity -> [(offsets, step)] for every mention in the sentence."""
        out: dict[str, list[tuple[Place, str]]] = {}
        for m in self.pipeline.detect_onto(sentence):
            rx = re.compile(r"\s*".join(re.escape(t) for t in tokenize(m.surface)))
            for hit in rx.finditer(sentence):
                item = (hit.span(), m.step)
                if item not in out.setdefault(m.entity, []):
                    out[m.entity].append(item)
        return out

    def breadth(self, label: str) -> float:
        if label not in self._breadth:
            self._breadth[label] = math.log1p(len(self.onto.subclasses(label, 10)))
        return self._breadth[label]

    def _ancestors(self, label: str) -> set[str]:
        seen, queue = {label}, [label]
        while queue:
            node = queue.pop()
            for up in self.onto.parents.get(node, set()) | self.onto.types.get(node, set()):
                if up not in seen:
                    seen.add(up)
                    queue.append(up)
        return seen

    def same_branch(self, a: str, b: str) -> bool:
        return bool(self.onto.kind(a) and self.onto.kind(b) and self._ancestors(a) & self._ancestors(b))

    def extract(self, sentence: str, pairs: list[Pair]) -> list[dict[str, float]]:
        places = self._places(sentence)
        conns = _merge([m.span() for rx, _ in [*_CONN_RE, (_INITIAL_RE, "")] for m in rx.finditer(sentence)])
        spans = {p for items in places.values() for p, _ in items}
        return [self._one(sentence, c, e, places, conns, spans) for c, e in pairs]

    def _one(self, text: str, c: str, e: str, places, conns: list[Place], spans: set[Place]) -> dict[str, float]:
        f = dict.fromkeys(FEATURES, 0.0)
        for role, label in (("cause", c), ("effect", e)):
            f[f"{role}_breadth"] = self.breadth(label)
            steps = {s for _, s in places.get(label, [])}
            f[f"{role}_onto_only"] = float(steps == {"3*"})
        f["cause_instance"] = float(self.onto.kind(c) == "FIBO_instance")
        f["same_branch"] = float(self.same_branch(c, e))
        if c not in places or e not in places:
            return f
        # several mentions: use the two that stand closest together
        cp, ep = min(((a, b) for a, _ in places[c] for b, _ in places[e]),
                     key=lambda ab: (abs(ab[0][0] - ab[1][0]), ab))
        lo, hi = sorted((cp, ep))
        between = [k for k in conns if lo[1] <= k[0] and k[1] <= hi[0]]
        f["extra_connective"] = float(len(between) > 1)
        gap = text[lo[1]: hi[0]]
        f["contrast"] = float(bool(_CONCESSION_RE.search(gap)) or (hi == ep and bool(_OFFSET_RE.search(gap))))
        for role, p in (("cause", cp), ("effect", ep)):
            f[f"{role}_distance"] = math.log1p(min((len(tokenize(_gap(text, p, k))) for k in conns), default=0))
            nxt = re.match(r"\s+([A-Za-z-]+)", text[p[1]:])
            f[f"{role}_modifier"] = float(nxt is not None and nxt.group(1).lower() not in _FUNCTION_WORDS)
            starts = [k[1] for k in conns if k[1] <= p[0]] + [m.end() for m in _BREAK_RE.finditer(text, 0, p[0])]
            f[f"{role}_prepositions"] = float(len(_PREP_RE.findall(text[max(starts, default=0): p[0]])))
            f[f"{role}_nested"] = float(any(s != p and s[0] <= p[0] and p[1] <= s[1] for s in spans))
        return f


def _merge(spans: list[Place]) -> list[Place]:
    out: list[Place] = []
    for s in sorted(spans):
        if out and s[0] < out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], s[1]))
        else:
            out.append(s)
    return out


def _gap(text: str, a: Place, b: Place) -> str:
    return text[a[1]: b[0]] if a[1] <= b[0] else text[b[1]: a[0]]


# ---------------------------------------------------------------- model


def _sigmoid(z: float) -> float:
    return 1 / (1 + math.exp(-z)) if z >= 0 else math.exp(z) / (1 + math.exp(z))


def _solve(a: list[list[float]], b: list[float]) -> list[float]:
    """Gaussian elimination with partial pivoting (a is small and positive definite)."""
    n = len(b)
    m = [row[:] + [v] for row, v in zip(a, b)]
    for i in range(n):
        p = max(range(i, n), key=lambda r: abs(m[r][i]))
        m[i], m[p] = m[p], m[i]
        for r in range(i + 1, n):
            k = m[r][i] / m[i][i]
            for j in range(i, n + 1):
                m[r][j] -= k * m[i][j]
    x = [0.0] * n
    for i in reversed(range(n)):
        x[i] = (m[i][n] - sum(m[i][j] * x[j] for j in range(i + 1, n))) / m[i][i]
    return x


@dataclass
class LogisticRegression:
    names: list[str]
    mean: list[float]
    std: list[float]
    weights: list[float]  # on standardised features
    bias: float

    @classmethod
    def fit(cls, rows: list[dict[str, float]], labels: list[int], names: list[str], l2: float = L2,
            steps: int = 25) -> "LogisticRegression":
        n, d = len(rows), len(names)
        mean = [sum(r[k] for r in rows) / n for k in names]
        std = [math.sqrt(sum((r[k] - m) ** 2 for r in rows) / n) or 1.0 for k, m in zip(names, mean)]
        x = [[1.0] + [(r[k] - m) / s for k, m, s in zip(names, mean, std)] for r in rows]
        w = [0.0] * (d + 1)
        for _ in range(steps):
            p = [_sigmoid(sum(a * b for a, b in zip(w, xi))) for xi in x]
            grad = [sum((pi - yi) * xi[j] for pi, yi, xi in zip(p, labels, x)) + (l2 * w[j] if j else 0.0)
                    for j in range(d + 1)]
            hess = [[sum(pi * (1 - pi) * xi[j] * xi[k] for pi, xi in zip(p, x))
                     + ((l2 if j else 1e-6) if j == k else 0.0) for k in range(d + 1)] for j in range(d + 1)]
            step = _solve(hess, grad)
            w = [a - b for a, b in zip(w, step)]
            if max(map(abs, step)) < 1e-8:
                break
        return cls(names, mean, std, w[1:], w[0])

    def contributions(self, row: dict[str, float]) -> dict[str, float]:
        return {k: w * (row[k] - m) / s for k, w, m, s in zip(self.names, self.weights, self.mean, self.std)}

    def score(self, row: dict[str, float]) -> float:
        return _sigmoid(self.bias + sum(self.contributions(row).values()))

    def reasons(self, row: dict[str, float], top: int = 3) -> list[dict]:
        """The features that moved this score most, in words."""
        out = []
        for k, c in sorted(self.contributions(row).items(), key=lambda kv: -abs(kv[1])):
            high = row[k] > self.mean[self.names.index(k)]
            text = FEATURES[k][1] if high else FEATURES[k][2]
            if text and abs(c) >= 0.15:
                out.append({"text": text, "effect": round(c, 2), "group": FEATURES[k][0]})
        return out[:top]


# ---------------------------------------------------------------- checker


@dataclass
class Example:
    sentence: str
    pairs: list[Pair]
    rows: list[dict[str, float]]
    labels: list[int]


class LinkChecker:
    """Trained on all gold sentences; labelled sentences are scored by a model
    fitted without them, so a displayed score is never a memorised answer."""

    def __init__(self, gold: list[dict], resources: Resources, names: list[str] | None = None):
        self.names = names or ALL_FEATURES
        self.extractor = FeatureExtractor(Pipeline(resources))
        self.pipes = {k: Pipeline(resources, bonder=make()) for k, make in BONDERS.items()}
        self.gold = gold
        self.examples = [self._example(ex) for ex in gold]
        self.model = self._fit(None)
        self._held_out = {ex.sentence: self._fit(i) for i, ex in enumerate(self.examples)}

    def _example(self, ex: dict) -> Example:
        # candidates of every bonding strategy, so one model serves them all
        pairs = sorted(set().union(*(predict_edges(p, ex["sentence"])[1] for p in self.pipes.values())))
        gold = {tuple(e) for e in ex["edges"]}
        return Example(ex["sentence"], pairs, self.extractor.extract(ex["sentence"], pairs), [int(p in gold) for p in pairs])

    def _fit(self, without: int | None) -> LogisticRegression:
        use = [ex for i, ex in enumerate(self.examples) if i != without]
        return LogisticRegression.fit([r for ex in use for r in ex.rows], [y for ex in use for y in ex.labels], self.names)

    def score(self, sentence: str, pairs: list[Pair]) -> list[dict]:
        model = self._held_out.get(sentence, self.model)
        return [{"cause": p[0], "effect": p[1], "score": round(model.score(r), 3), "why": model.reasons(r)}
                for p, r in zip(pairs, self.extractor.extract(sentence, pairs))]

    # ------------------------------------------------------------ evaluation
    def counts(self, bonding: str, check: bool, graph: str = "onto") -> list[tuple[int, int, int]]:
        """(tp, fp, fn) per gold sentence, with or without dropping links below the threshold."""
        out = []
        for ex in self.gold:
            gold = {tuple(e) for e in ex["edges"]}
            pred = predict_edges(self.pipes[bonding], ex["sentence"])[0 if graph == "plain" else 1]
            if check:
                pred = {(s["cause"], s["effect"]) for s in self.score(ex["sentence"], sorted(pred)) if s["score"] >= THRESHOLD}
            out.append((len(pred & gold), len(pred - gold), len(gold - pred)))
        return out

    def auc(self) -> float:
        """Chance that a correct link outscores a wrong one, over held-out scores."""
        scored = [(s["score"], y) for ex in self.examples for s, y in zip(self.score(ex.sentence, ex.pairs), ex.labels)]
        good, bad = [s for s, y in scored if y], [s for s, y in scored if not y]
        return sum((g > b) + 0.5 * (g == b) for g in good for b in bad) / (len(good) * len(bad))


def evaluate_checker(gold: list[dict], resources: Resources) -> dict:
    """Leave-one-sentence-out results, with an ablation that removes the ontology features."""
    full, text = LinkChecker(gold, resources), LinkChecker(gold, resources, TEXT_FEATURES)
    runs = {(b, s): m.counts(b, s != "none") for b in BONDERS for s, m in (("none", full), ("text", text), ("full", full))}

    def prf(rows) -> dict:
        p = PRF(*map(sum, zip(*rows)))
        return {"precision": p.precision, "recall": p.recall, "f1": p.f1, "tp": p.tp, "fp": p.fp, "fn": p.fn}

    labels = [y for ex in full.examples for y in ex.labels]
    tests = [
        ("Paper's bonding: with checker vs without", ("cartesian", "none"), ("cartesian", "full")),
        ("Clause-aware: with checker vs without", ("clause", "none"), ("clause", "full")),
        ("Paper's bonding + checker vs clause-aware alone", ("clause", "none"), ("cartesian", "full")),
        ("Ontology features vs text only, paper's bonding", ("cartesian", "text"), ("cartesian", "full")),
        ("Ontology features vs text only, clause-aware", ("clause", "text"), ("clause", "full")),
    ]
    return {
        "threshold": THRESHOLD, "l2": L2, "candidates": len(labels), "wrong": labels.count(0), "sentences": len(gold),
        "auc": {"full": full.auc(), "text": text.auc()},
        "rows": [{"bonding": b, "checker": s, **prf(rows)} for (b, s), rows in runs.items()],
        "bootstrap": [{"label": lbl, **bootstrap_counts(runs[a], runs[b])} for lbl, a, b in tests],
        "weights": sorted(({"name": k, "group": FEATURES[k][0], "text": FEATURES[k][1], "weight": w}
                           for k, w in zip(full.model.names, full.model.weights)), key=lambda r: -abs(r["weight"])),
    }

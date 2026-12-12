# Findings

What a small re-implementation of FinCaKG / FinCaKG-Onto
([Xu & Ichise, JSAI 2024](https://doi.org/10.11517/pjsai.JSAI2024.0_2Q5IS102)) showed when its
links were scored one by one. The paper compares the two graphs by size. The question here
is whether the links the ontology adds are **correct**, and whether wrong ones can be caught.

**Read this first.** This is a pilot: 33 sentences, written and labelled by one person, three
fictional company reports, a 36-term FIBO-style taxonomy instead of the FIBO release, and
rule-based steps in place of the paper's neural models. The numbers show what is worth
testing properly. They are not benchmark results.

| # | Finding | Strength of evidence |
| --- | --- | --- |
| 1 | The ontology doubles the causal links in the sample (30 → 60) | Direct count on 3 sample reports |
| 2 | It finds many more correct links (recall 55% → 86%) | F1 +13.5 points, 95% CI [+4.3, +24.1] |
| 3 | It may cost precision (76% → 70%) | Seen on dev sentences, not on test |
| 4 | Keeping causal chains beats linking everything to everything | F1 +9.9 points, 95% CI [+3.0, +18.6] |
| 5 | A small model can catch wrong links, but adds little to good rules | +6.0 [+0.2, +11.1] on the paper's method; +0.7 [-4.4, +4.6] on clause-aware |
| 6 | Ontology features did not measurably improve that model | Inconclusive: 27 wrong links only |

## 1. The ontology doubles the links

![Cause to effect view; orange links exist only with the ontology](screenshots/graph-flow.png)

Left to right, root causes to final effects. Orange links appear only in FinCaKG-Onto; grey
links are in both graphs. From the same text, 30 of 60 links and 22 of 59 terms come from
the ontology. The paper reports the same direction at scale: 11,633 → 32,994 relations.

## 2 and 3. More correct links, at a possible cost in precision

Links scored against hand-labelled (cause, effect) pairs, using the paper's bonding:

| Sentences | Graph | Precision | Recall | F1 |
| --- | --- | ---: | ---: | ---: |
| Dev (19) | FinCaKG | 80.0% | 52.2% | 63.2% |
| Dev (19) | FinCaKG-Onto | 70.0% | 91.3% | 79.2% |
| Test (14) | FinCaKG | 70.8% | 60.7% | 65.4% |
| Test (14) | FinCaKG-Onto | 71.0% | 78.6% | 74.6% |
| **All (33)** | FinCaKG | 75.9% | 55.4% | 64.1% |
| **All (33)** | FinCaKG-Onto | 70.3% | 86.5% | 77.6% |

Recall rises in both splits. Precision falls on dev and stays level on test, so the cost is
a hypothesis to check on more data. Many of the new errors link a word that only describes
another one, as in *"demand for our commodity **futures** clearing services"*.

![Edge-level evaluation](screenshots/evaluation.png)

## 4. Causal chains should stay chains

The paper links every cause keyword to every effect keyword. In *"gross margin decreased due
to higher cost of goods sold driven by inflation"* that yields Inflation → Gross margin. The
clause-aware variant keeps Inflation → Cost of goods sold → Gross margin, and ignores
*"despite …"* and *"compared with …"* clauses. On all 33 sentences F1 goes from 77.6% to 87.5%.

## 5. A link checker helps the paper's method

A logistic regression scores each link from 0 to 1, with reasons. Every sentence is scored by a
model trained without it.

![Link scores and the reasons behind them](screenshots/graph-scores.png)

| FinCaKG-Onto, all 33 sentences | Precision | Recall | F1 |
| --- | ---: | ---: | ---: |
| Paper's bonding | 70.3% | 86.5% | 77.6% |
| Paper's bonding + checker | 84.7% | 82.4% | 83.6% |
| Clause-aware bonding | 81.4% | 94.6% | 87.5% |
| Clause-aware bonding + checker | 85.9% | 90.5% | 88.2% |

The strongest signals are another causal phrase between the two terms and contrast clauses.
The clause rules already handle both, which explains the small gain there.

![Link checker results](screenshots/link-checker.png)

## 6. Can the ontology check links, not only add them?

Not shown here. Adding 6 ontology features to 10 text features changes F1 by +0.3 to +0.4 points
(both intervals span zero), and ranking quality drops (AUC 0.88 → 0.85).

The clearest failure is the paper's own example, **Derivative (finance) → Bad debt**. It is
correct but scores 0.00, mainly because the model learned that broad ontology classes are
suspicious causes. A class can be broad and still be the right answer, so breadth alone is
a poor test. Formal rules such as disjoint classes, domains and ranges were not tried: the small
taxonomy has none.

## Also in the app

Causal paths between two terms, with the sentence behind each step. A path joins links from
separate sentences, so it is a lead to check, not proof.

![Causal path from Crude oil to Write-off](screenshots/graph-path.png)

## Limits

- One annotator, who also wrote the sentences. No agreement score is possible.
- The checker's settings were fixed in advance, but its features were designed after reading the
  errors on these same sentences. Expect lower scores on new text.
- The test split was held out only while the clause-aware method was developed.

## What would settle the open questions

1. Real 10-K text with several annotators and agreement scores.
2. The full FIBO release, including its formal rules, not only the class hierarchy.
3. The paper's neural models for Steps 1 to 3*, so that errors from the simple rules here are
   not mistaken for limits of the method.

## Reproduce

```bash
pip install -e .
fincakg eval   # every table above except the combined FinCaKG row
fincakg ui     # the screenshots
```

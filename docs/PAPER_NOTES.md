# Paper notes: FinCaKG with and without ontology

**Paper.** Ziwei Xu and Ryutaro Ichise. *Comparing Foundations: Insights into the
Construction of Financial Causal Knowledge Graphs with and without Ontology.*
JSAI 2024, session 2Q5-IS-1-02. DOI
[10.11517/pjsai.JSAI2024.0_2Q5IS102](https://doi.org/10.11517/pjsai.JSAI2024.0_2Q5IS102).

**Builds on.** Xu, Takamura & Ichise, *A Framework to Construct Financial
Causality Knowledge Graph from Text* (IEEE ICSC 2024), and Xu et al., *iLab at
FinCausal 2022* (FNP 2022). **Continued in.** *FinCaKG-Onto* (Applied
Intelligence 55, 2025), which I could not access; these notes do not rely on it.

## 1. The problem in one paragraph

Causal knowledge bases (ConceptNet, CauseNet, Cause Effect Graph) store causality
as disconnected word pairs with weak finance coverage. FinCaKG builds a connected
causality graph from 10-K reports. It is a *mono-relation* graph: there is only
one edge type, `cause`. That keeps it easy to navigate but leaves out the
hierarchy (*is-a*, *instance-of*) that commonsense graphs have. The paper asks
whether injecting an expert ontology (FIBO) into the construction process makes
the graph more useful, and it answers by building both graphs from the same text
and comparing them.

## 2. Pipeline (Figure 1)

| Step | Task | Paper's model / resource | Output |
| --- | --- | --- | --- |
| 1 | Causal sentence extraction | BERT sequence classifier, labels 0/1, trained on FinCausal (R1) | causal sentences |
| 2 | Cause/effect span identification | ilab-FinCau: BERT + Cause Effect Graph knowledge (R2) via GNN + BiLSTM + Viterbi; tags B-C I-C B-E I-E O | cause span, effect span |
| 3 | Financial keyword prediction | XLM-RoBERTa token classifier, B-F I-F O; training labels = Investopedia NPs (R3) found in the corpus | keywords (Investo_concept) |
| 3* | Entity linking (ontology path only) | GENRE + mGENRE through Wikidata (R5) to FIBO terms (R4) | FIBO_concept / FIBO_instance mentions |
| 4 | Causality bonding | keywords in the cause span → keywords in the effect span | causal keyword pairs |
| 5 | KG generation | all pairs; plus FIBO `rdfs:subClassOf` (T-Box) and `rdf:type` (A-Box) for the Onto graph | FinCaKG, FinCaKG-Onto |

The worked example (Table 1): *"The increase in provision for bad debts … primarily
related to $2.7 million of client OTC derivative account deficits …"* Step 3 finds
`Bad debt` in the effect span. Only Step 3* finds `Derivative (finance)` in the
cause span. So the pair `Derivative (finance) → Bad debt` exists **only** in
FinCaKG-Onto.

**Key insight.** The ontology helps in two separate ways:
1. **Recall during construction.** Step 3* is a second, independent mention
   detector. Spans whose keywords are not in the Investopedia list still produce
   edges. This explains about 3× more relations (11,633 → 32,994) from the same
   5,093 reports.
2. **Inference after construction.** Taxonomy edges let you hypothesise new
   causes. If `Derivative (finance)` causes `Bad debt`, its subclasses (*Forward
   contract*, *Currency swap*, *Entitlement*) *might* too (Section 6.2).

## 3. Reported numbers

| | FinCaKG | FinCaKG-Onto | Cause@ConceptNet |
| --- | ---: | ---: | ---: |
| #Docs | 5,093 | 5,093 | – |
| #Nodes | 1,317 | 1,554 | 12,832 |
| #Relations | 11,633 | 32,994 | 16,801 |
| Density | 0.39% | 0.96% | 0.01% |
| Node degree | 13.55 | 21.76 | 2.62 |

Step 1: F1 96.19% (validation) and 95.91% (prediction). Step 3: mean F1 98.70% over
10 folds. Step 2: training curves only (Figure 2).

## 4. Critical reading (questions I would ask the authors)

1. **Graph statistics cannot be reproduced from the table.** With N = 1,317 and
   E = 11,633, directed density is E/N(N−1) ≈ 0.67%, undirected is ≈ 1.34%, and
   mean degree is 2E/N ≈ 17.7. None of these matches 0.39% or 13.55. The paper
   probably counts unique edges, or uses another definition, but it does not say.
   This repo states its definitions explicitly in `CausalKG.stats()`.
2. **Step 3's 98.7% F1 measures memorisation.** The gold labels are vocabulary
   matches. A tagger that reproduces a dictionary lookup scores close to 100%.
   The paper itself notes the models "remember well which are terms of ground
   truth". The scores say little about finding *new* financial keywords.
3. **Bonding is a Cartesian product.** Every cause keyword is linked to every
   effect keyword. In a span such as *"higher jet fuel prices and increased labor
   costs"* that is correct. For nested causality (*"cost of goods sold driven by
   inflation"*) it flattens a chain A → B → C into A → C and B → C. Direction and
   granularity are lost.
4. **Ontology inference is unsound as stated.** "A subclass of a cause might also
   be a cause" is a heuristic, not entailment. It holds for *Forward contract →
   Derivative*, but it would equally propose every FIBO subclass, most of them
   irrelevant. It needs a ranking or a validation step. The paper's own future
   work, "causality vanishing along chains", is the same problem in another form.
5. **No evaluation of the graph itself.** The only comparison is graph size.
   Nothing measures precision of edges, correctness of direction, or usefulness
   on a downstream task. The later ETE-FinCa paper (arXiv 2411.17542) does use
   FinCaKG downstream.
6. **The node-count gain is small next to the relation gain** (+18% nodes, +184%
   relations). The ontology mostly densifies links between known concepts rather
   than adding new ones. Whether those extra links are correct is unmeasured.

## 5. Where I would take it (master's research direction)

- **LLM-based extraction constrained by the ontology.** Replace Steps 2–3* with an
  LLM that extracts typed (cause, effect) pairs, with FIBO classes as the allowed
  output vocabulary. Compare it against the paper's pipeline on precision and
  ontology consistency.
- **Edge-level evaluation.** A human-reviewed gold set of causal edges, and
  metrics for correct edges, correct direction, and ontology consistency of node
  types.
- **Ranked, verifiable inference.** Score taxonomy-derived hypotheses with
  textual evidence retrieval. A hypothesis is promoted to a fact only after
  evidence or review. My project LoreMesh already separates predictions from
  facts and keeps the source of every fact.
- **Temporal causality**, the paper's stated future work. Attach the report year
  to each edge and track how causal links appear and vanish over time.

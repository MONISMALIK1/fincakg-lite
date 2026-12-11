"""Loaders for the external resources the paper calls R3, R4 and R5.

R3  financial keyword vocabulary (Investopedia in the paper)
R4  FIBO ontology: rdfs:subClassOf between concepts, rdf:type concept->instance
R5  Wikidata, used by the paper as an alias / redirect dictionary for entity
    linking. Here it is replaced by a plain alias table (see aliases.tsv).
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from .text import normalize


def _rows(path: Path):
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.rstrip("\n")
        if line.strip() and not line.lstrip().startswith("#"):
            yield [c.strip() for c in line.split("\t")]


@dataclass
class Vocabulary:
    """R3: canonical financial keywords, indexed by normalised form."""

    terms: dict[str, str] = field(default_factory=dict)  # norm -> canonical label

    @classmethod
    def load(cls, path: Path) -> "Vocabulary":
        vocab = cls()
        for row in _rows(path):
            vocab.add(row[0])
        return vocab

    def add(self, label: str) -> None:
        self.terms[normalize(label)] = label

    def get(self, norm: str) -> str | None:
        return self.terms.get(norm)


@dataclass
class AliasTable:
    """R5 stand-in: surface form -> canonical entity label."""

    aliases: dict[str, str] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> "AliasTable":
        table = cls()
        for row in _rows(path):
            if len(row) >= 2:
                table.aliases[normalize(row[0])] = row[1]
        return table

    def get(self, norm: str) -> str | None:
        return self.aliases.get(norm)


@dataclass
class Ontology:
    """R4: the taxonomic part of FIBO (T-Box concepts plus A-Box instances)."""

    concepts: set[str] = field(default_factory=set)
    instances: set[str] = field(default_factory=set)
    parents: dict[str, set[str]] = field(default_factory=dict)  # child -> superclasses
    types: dict[str, set[str]] = field(default_factory=dict)  # instance -> classes

    # -- loading ---------------------------------------------------------
    @classmethod
    def load(cls, path: Path) -> "Ontology":
        if path.suffix.lower() in {".rdf", ".owl", ".xml"}:
            return cls.load_rdfxml([path])
        onto = cls()
        for row in _rows(path):
            kind, subj = row[0], row[1]
            obj = row[2] if len(row) > 2 else ""
            if kind == "class":
                onto.concepts.add(subj)
            elif kind == "subclass":
                onto.add_subclass(subj, obj)
            elif kind == "instance":
                onto.add_instance(subj, obj)
            else:
                raise ValueError(f"{path}: unknown row kind {kind!r}")
        return onto

    @classmethod
    def load_rdfxml(cls, paths: list[Path]) -> "Ontology":
        """Read rdfs:subClassOf and rdf:type from real FIBO RDF/XML files.

        Only named classes with an rdfs:label are kept; anonymous restriction
        classes (owl:Restriction) are skipped, as the paper keeps taxonomy only.
        """
        rdf = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
        rdfs = "{http://www.w3.org/2000/01/rdf-schema#}"
        owl = "{http://www.w3.org/2002/07/owl#}"
        labels: dict[str, str] = {}
        sub_edges: list[tuple[str, str]] = []
        type_edges: list[tuple[str, str]] = []
        for path in paths:
            root = ET.parse(path).getroot()
            for el in root:
                iri = el.get(f"{rdf}about")
                if not iri:
                    continue
                label = el.find(f"{rdfs}label")
                if label is not None and label.text:
                    labels[iri] = label.text.strip()
                if el.tag == f"{owl}Class":
                    for sc in el.findall(f"{rdfs}subClassOf"):
                        parent = sc.get(f"{rdf}resource")
                        if parent:
                            sub_edges.append((iri, parent))
                elif el.tag == f"{owl}NamedIndividual":
                    for t in el.findall(f"{rdf}type"):
                        res = t.get(f"{rdf}resource", "")
                        if res and not res.startswith(owl):
                            type_edges.append((iri, res))
        onto = cls()
        for child, parent in sub_edges:
            if child in labels and parent in labels:
                onto.add_subclass(labels[child], labels[parent])
        for inst, cls_iri in type_edges:
            if inst in labels and cls_iri in labels:
                onto.add_instance(labels[inst], labels[cls_iri])
        return onto

    # -- building --------------------------------------------------------
    def add_subclass(self, child: str, parent: str) -> None:
        self.concepts.update((child, parent))
        self.parents.setdefault(child, set()).add(parent)

    def add_instance(self, instance: str, concept: str) -> None:
        self.concepts.add(concept)
        self.instances.add(instance)
        self.types.setdefault(instance, set()).add(concept)

    # -- queries ---------------------------------------------------------
    def kind(self, label: str) -> str | None:
        if label in self.instances:
            return "FIBO_instance"
        if label in self.concepts:
            return "FIBO_concept"
        return None

    def labels(self) -> set[str]:
        return self.concepts | self.instances

    def subclasses(self, concept: str, depth: int = 1) -> list[tuple[str, int]]:
        """Descendants of a concept (subclasses and instances), with their depth."""
        children: dict[str, set[str]] = {}
        for child, ps in self.parents.items():
            for p in ps:
                children.setdefault(p, set()).add(child)
        for inst, cs in self.types.items():
            for c in cs:
                children.setdefault(c, set()).add(inst)
        out, frontier, seen = [], [concept], {concept}
        for level in range(1, depth + 1):
            nxt = []
            for node in frontier:
                for ch in sorted(children.get(node, ())):
                    if ch not in seen:
                        seen.add(ch)
                        out.append((ch, level))
                        nxt.append(ch)
            frontier = nxt
        return out

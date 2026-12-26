"""Salience != Corroboration, transferred from distillwire to papers.

- Relevance (salience): how well a paper matches a topic profile.
  BM25-flavoured term scoring in stdlib, field-weighted
  (title x3, keywords x2, abstract x1), saturated to 0..1.
- Corroboration: how independently the paper's existence/metadata are
  confirmed across registries. Index echoes (same work in several
  indexes) are NOT independent evidence for the paper's claims; they
  only confirm the record. Shared-origin indexes are down-weighted
  (OpenAlex/Semantic Scholar ingest overlapping feeds: 0.5 each).
  Crossref (publisher DOI registry) and PubMed (curated) count 1.0.
- Psi (Power Level): relevance gated by corroboration, so a loud but
  unconfirmed hit stays visible but damped, never sold as a trend.
"""
from __future__ import annotations

import math
import re
from collections import Counter

from .models import Paper, transliterate

STOPWORDS = set("""a an the of and or in on for to with by from at as is are was were
be been being this that these those it its we our their they them he she his her
not no than then thus however also using used use based study studies results
show shows shown found effect effects role human humans""".split())

from .screening import SOURCE_PROFILES, screen

SOURCE_INDEPENDENCE = {name: w for name, (_, w) in SOURCE_PROFILES.items()}


def _stem(token: str) -> str:
    """Light, symmetric normalization only (no Porter collisions):
    emotions->emotion, interfaces->interface, studies->study."""
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 4 and token.endswith("es") and not token.endswith("ses"):
        return token[:-2] if token.endswith(("ches", "shes", "xes")) \
            else token[:-1]
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def tokenize(text: str) -> list[str]:
    # Hyphens split (brain-computer == brain computer), unicode folds
    # (Emotionen/Ärger stay tokens), light stemming is symmetric for
    # query and fields so it can only repair plural mismatches.
    raw = re.findall(r"[a-z][a-z0-9]{2,}", transliterate(text or ""))
    return [_stem(t) for t in raw if t not in STOPWORDS]


def relevance(paper: Paper, query: str, topic_weight: float = 1.0) -> float:
    """0..1 topic fit. No abstract -> scored on title/keywords only,
    which naturally yields a lower, honest score (thin evidence)."""
    profile = Counter(tokenize(query))
    if not profile:
        return 0.0
    fields = [(paper.title, 3.0), (" ".join(paper.keywords), 2.0),
              (paper.abstract, 1.0), (paper.venue, 0.5)]
    score = 0.0
    for text, weight in fields:
        counts = Counter(tokenize(text))
        for term in profile:
            tf = counts.get(term, 0)
            if tf:
                score += weight * (tf / (tf + 1.5))  # BM25-style saturation
    # Normalize by best achievable: every profile term in the title.
    ceiling = (3.0 + 2.0 + 1.0) * len(profile) * (1 / 2.5)
    raw = score / ceiling if ceiling else 0.0
    return round(min(1.0, raw * topic_weight * 1.25), 4)


# Known ingestion echoes: when the left source is present, the right
# one's record is largely the same record, so it counts at the reduced
# weight instead of its full independence weight. Europe PMC ingests
# PubMed and the bio/medRxiv feeds; Semantic Scholar/OpenAlex ingest
# arXiv. Discounting echoes is the distillwire rule, made pairwise.
_ECHO_DISCOUNTS = {
    ("pubmed", "europepmc"): 0.3,
    ("biorxiv", "europepmc"): 0.3,
    ("medrxiv", "europepmc"): 0.3,
    ("arxiv", "semanticscholar"): 0.25,
    ("arxiv", "openalex"): 0.25,
}


def corroboration(paper: Paper) -> float:
    """Weighted count of independent registries confirming this record,
    with pairwise echo discounts for known ingestion overlap."""
    sources = set(paper.sources)
    total = 0.0
    for src in sources:
        weight = SOURCE_INDEPENDENCE.get(src, 0.5)
        for (origin, echo), reduced in _ECHO_DISCOUNTS.items():
            if echo == src and origin in sources:
                weight = min(weight, reduced)
        total += weight
    return round(total, 2)


def psi(relevance_score: float, corroboration_score: float,
        quality_score: float = 0.5) -> float:
    """Relevance gated by corroboration AND quality — without diluting
    either: a relevant, corroborated but likely-slop paper is damped,
    a trusted one is not inflated beyond its relevance."""
    gate = 0.55 + 0.45 * min(corroboration_score, 3.0) / 3.0
    quality_gate = 0.65 + 0.35 * max(0.0, min(1.0, quality_score))
    return round(relevance_score * gate * quality_gate, 4)


def score_paper(paper: Paper, query: str, topic_weight: float = 1.0) -> Paper:
    paper.relevance = relevance(paper, query, topic_weight)
    paper.corroboration = corroboration(paper)
    screen(paper)
    paper.psi = psi(paper.relevance, paper.corroboration, paper.quality_score)
    return paper


def quadrant(paper: Paper) -> str:
    high_rel = paper.relevance >= 0.5
    high_corr = paper.corroboration >= 2.0
    if high_rel and high_corr:
        return "read-first"
    if high_rel:
        return "fresh-unconfirmed"
    if high_corr:
        return "confirmed-peripheral"
    return "peripheral"

"""Explainable trust / slop screening — heuristic, never a truth verdict.

Same methodology as distillwire/MiDe: separate loudness from evidence,
discount echoes, show every criterion. Each criterion contributes a
signed delta with a human-readable reason; the tier is derived from the
sum. Likely slop is quarantined and labelled, never silently deleted —
the human decides.
"""
from __future__ import annotations

import re

from .models import Paper

# Trust profile per source: (kind, independence weight for corroboration)
SOURCE_PROFILES = {
    "crossref": ("Publisher-DOI-Register", 1.0),
    "pubmed": ("kuratierter biomedizinischer Index", 1.0),
    "doaj": ("kuratiertes OA-Journal-Verzeichnis (Peer-Review geprüft)", 0.9),
    "arxiv": ("Preprint-Server (kein Peer Review)", 0.8),
    "biorxiv": ("Preprint-Server (kein Peer Review)", 0.8),
    "medrxiv": ("Preprint-Server (kein Peer Review)", 0.8),
    "psyarxiv": ("Preprint-Server via OSF (kein Peer Review)", 0.8),
    "europepmc": ("Aggregator (PubMed + Preprints, Teil-Echo)", 0.8),
    "core": ("OA-Aggregator (Echo-prone)", 0.5),
    "openalex": ("Aggregator (Echo-prone)", 0.5),
    "semanticscholar": ("Aggregator (Echo-prone)", 0.5),
    "zenodo": ("Repository (Selbstarchivierung möglich)", 0.4),
}

PREPRINT_SOURCES = {"arxiv", "biorxiv", "medrxiv", "psyarxiv"}
INDEXED_SOURCES = {"pubmed", "doaj", "europepmc"}

TIER_TRUSTED = "vertrauenswürdig"
TIER_CHECK = "prüfen"
TIER_SLOP = "wahrscheinlich Slop"

_HYPE = ("revolutionary", "groundbreaking", "miracle", "cure-all",
         "100%", "guaranteed", "secret", "shocking", "paradigm-shattering")
# Word-boundary hype: substring matching flagged "secretion" as "secret".
_HYPE_RE = re.compile(r"\b(" + "|".join(re.escape(h) for h in _HYPE) + r")\b")
# Retraction is a notice, not a topic: only title patterns that mark the
# record itself as retracted/withdrawn count. "Socially withdrawn
# children" and "Why papers get retracted" are legitimate research and
# must never hard-quarantine; registry signals carry the real verdict.
_RETRACTION_TITLE_RE = re.compile(
    r"^\s*(\[\s*(retracted|withdrawn)\s*\]|"
    r"(retraction|withdrawal|retracted|withdrawn)\s*(notice)?\s*[:\u2014\-])",
    re.IGNORECASE)
REPOSITORY_VENUES = {"zenodo", "osf", "figshare", "ssrn"}
_METHOD_WORDS = ("randomi", "preregist", "registered report", "open data",
                 "data availability", "code availability", "replication",
                 "meta-analysis", "systematic review", "sample", "participants")


def _is_preprint(paper: Paper) -> bool:
    t = (paper.type or "").lower()
    return bool(paper.signals.get("preprint")) or "preprint" in t or \
        bool(set(paper.sources) & PREPRINT_SOURCES) and not paper.venue or \
        paper.venue in ("arXiv", "bioRxiv", "medRxiv", "PsyArXiv")


def screen(paper: Paper) -> Paper:
    """Score 0..1 + tier + reasons. Retraction is a hard quarantine."""
    reasons: list[str] = []
    score = 0.5

    def add(delta: float, reason: str) -> None:
        nonlocal score
        score += delta
        reasons.append(f"{'+' if delta >= 0 else ''}{delta:.2f} {reason}")

    sig = paper.signals or {}
    title_l = paper.title.lower()
    abstract_l = (paper.abstract or "").lower()

    if sig.get("retracted") or _RETRACTION_TITLE_RE.search(paper.title) or \
            "retraction" in (paper.type or "").lower() or \
            (paper.type or "").lower() in ("withdrawn", "retracted"):
        paper.quality_score = 0.0
        paper.quality_tier = TIER_SLOP
        paper.quality_reasons = ["RETRACTION/WITHDRAWAL-Signal — "
                                 "sofort prüfen, nicht zitieren"]
        return paper
    if sig.get("correction"):
        # A registered correction is transparency, not slop evidence.
        add(-0.05, "Correction/Update zum Paper registriert (Transparenz)")

    preprint = _is_preprint(paper)
    repository = paper.venue.lower() in REPOSITORY_VENUES or \
        bool(sig.get("repository"))
    if preprint:
        add(-0.05, "Preprint (kein Peer Review) — klar getrennt bewerten")
    elif repository:
        add(-0.02, f"Repository ({paper.venue or sig.get('repository')}) — Selbstarchivierung möglich, "
                   "kein Journal-Venue")
    elif paper.venue:
        add(0.12, f"Venue angegeben: {paper.venue}")
    else:
        add(-0.12, "Kein Venue/Journal angegeben")

    if sig.get("doaj_indexed") or "doaj" in paper.sources:
        add(0.15, "Journal in DOAJ (Peer-Review-Kriterien geprüft)")
    if "pubmed" in paper.sources:
        add(0.12, "In PubMed indexiert (kuratiert)")
    if sig.get("crossref_registered") or "crossref" in paper.sources:
        add(0.08, "DOI beim Publisher registriert (Crossref)")
    if paper.doi:
        add(0.05, "DOI vorhanden")
    else:
        add(-0.08, "Kein DOI")
    if sig.get("oa_status"):
        add(0.04, f"Open Access ({sig['oa_status']}) — Volltext prüfbar")
    if sig.get("has_fulltext") or paper.pdf_url:
        add(0.04, "Volltext/PDF erreichbar")

    if paper.cited_by_count >= 50:
        add(0.10, f"{paper.cited_by_count} Zitationen (etabliert)")
    elif paper.cited_by_count >= 5:
        add(0.05, f"{paper.cited_by_count} Zitationen")
    # 0 citations is neutral for fresh papers — no penalty.

    if len(paper.authors) >= 2:
        add(0.04, f"{len(paper.authors)} Autoren")
    elif not paper.authors:
        add(-0.15, "Keine Autoren angegeben")
    if sig.get("institutions"):
        add(0.05, "Institutionen/Affiliationen angegeben")

    words = len(abstract_l.split())
    if words >= 120:
        add(0.08, f"Substanzielles Abstract ({words} Wörter)")
    elif words >= 50:
        add(0.03, f"Abstract vorhanden ({words} Wörter)")
    elif words:
        add(-0.08, f"Sehr kurzes Abstract ({words} Wörter)")
    else:
        add(-0.12, "Kein Abstract — nicht vorscreenbar")

    hits = [w for w in _METHOD_WORDS if w in abstract_l]
    if hits:
        add(min(0.10, 0.03 * len(hits)),
            f"Methoden-/Transparenz-Signale: {', '.join(hits[:4])}")
    if sig.get("preregistered") or "osf.io" in abstract_l or \
            "zenodo" in abstract_l or sig.get("data_code_links"):
        add(0.08, "Präregistrierung/Daten/Code verlinkt")

    hype = sorted(set(_HYPE_RE.findall(title_l + " " + abstract_l)))
    if hype:
        add(-0.12, f"Übertriebene Claims im Text: {', '.join(hype[:3])}")
    if paper.venue and not preprint and not repository and not (
            set(paper.sources) & INDEXED_SOURCES) and \
            "crossref" not in paper.sources:
        add(-0.10, "Venue in keinem kuratierten Index gefunden "
                   "(Predatory-Verdacht prüfen)")

    paper.quality_score = round(max(0.0, min(1.0, score)), 3)
    paper.quality_tier = (TIER_TRUSTED if paper.quality_score >= 0.78 else
                          TIER_CHECK if paper.quality_score >= 0.45 else
                          TIER_SLOP)
    paper.quality_reasons = reasons
    return paper


def screen_library_entry(entry: dict) -> Paper:
    """Screen an existing GitRef entry (retraction warning for stock)."""
    authors = [a.strip() for a in re.split(r"\s+and\s+", entry.get("author", ""))
               if a.strip()]
    paper = Paper(
        title=entry.get("title", ""), authors=authors,
        year=int(entry["year"]) if str(entry.get("year", "")).isdigit() else None,
        doi=entry.get("doi", ""), arxiv_id=entry.get("eprint", ""),
        venue=entry.get("journal", ""), abstract=entry.get("abstract", ""),
        url=entry.get("url", ""), type=entry.get("type", ""))
    return screen(paper)

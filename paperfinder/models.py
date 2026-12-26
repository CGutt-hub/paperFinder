"""Canonical paper record shared by all source adapters."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field, asdict
from typing import Any


def normalize_doi(doi: str | None) -> str:
    if not doi:
        return ""
    d = doi.strip().lower()
    d = re.sub(r"^https?://(dx\.)?doi\.org/", "", d)
    return d.strip(" .")


def normalize_title(title: str) -> list[str]:
    return re.sub(r"[^a-z0-9 ]+", " ", transliterate(title)).split()


_TRANSLIT = {"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "æ": "ae",
             "ø": "oe", "å": "aa", "ð": "d", "þ": "th", "ł": "l"}


def transliterate(text: str) -> str:
    """ASCII-fold for keys/tokens: Müller -> mueller, not mller."""
    out = "".join(_TRANSLIT.get(c, c) for c in (text or "").lower())
    return unicodedata.normalize("NFKD", out).encode(
        "ascii", "ignore").decode("ascii")


_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "phd", "md"}


def author_surname(name: str) -> str:
    """Surname from 'First Middle Last' AND 'Last, First Middle'.

    Sources disagree on author order (Zenodo/DOAJ deliver comma form);
    taking the last token of 'Barrett, Lisa Feldman' yields 'Feldman' —
    a wrong BibTeX key and a broken dedupe guard. Particles (van der)
    keep their last component, matching GitRef's lastname+year scheme.
    """
    name = re.sub(r"\s+", " ", (name or "")).strip().strip(",")
    if not name:
        return ""
    head = name.split(",")[0] if "," in name else name
    tokens = [t.strip(".") for t in head.split() if t.strip(".")]
    while tokens and tokens[-1].lower() in _SUFFIXES:
        tokens.pop()
    return tokens[-1] if tokens else ""


@dataclass
class Paper:
    title: str
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    doi: str = ""
    arxiv_id: str = ""
    pmid: str = ""
    url: str = ""
    pdf_url: str = ""
    venue: str = ""
    abstract: str = ""
    keywords: list[str] = field(default_factory=list)
    type: str = ""
    cited_by_count: int = 0
    sources: list[str] = field(default_factory=list)  # provenance: which APIs returned it
    relevance: float = 0.0
    corroboration: float = 0.0
    psi: float = 0.0
    topic: str = ""
    project: str = ""
    quality_score: float = 0.0
    quality_tier: str = ""
    quality_reasons: list[str] = field(default_factory=list)
    signals: dict = field(default_factory=dict)  # trust signals from sources

    def __post_init__(self) -> None:
        self.doi = normalize_doi(self.doi)
        self.arxiv_id = re.sub(r"v\d+$", "", self.arxiv_id.strip())
        self.title = re.sub(r"\s+", " ", self.title).strip()

    @property
    def identity(self) -> str:
        """Stable identity key, strongest identifier first."""
        if self.doi:
            return f"doi:{self.doi}"
        if self.arxiv_id:
            return f"arxiv:{self.arxiv_id}"
        if self.pmid:
            return f"pmid:{self.pmid}"
        return "title:" + " ".join(normalize_title(self.title))

    def merge(self, other: "Paper") -> None:
        """Merge a duplicate hit (index echo) into this record.

        Provenance accumulates; empty fields fill in; the longer abstract wins.
        Bibliographic fields prefer the record that has a DOI/venue.
        """
        for s in other.sources:
            if s not in self.sources:
                self.sources.append(s)
        for attr in ("doi", "arxiv_id", "pmid", "url", "pdf_url"):
            if not getattr(self, attr) and getattr(other, attr):
                setattr(self, attr, getattr(other, attr))
        # Published venue/type beat preprint-server venue/type when an
        # echo of the published version merges with the preprint record.
        _preprint_venues = {"arxiv", "biorxiv", "medrxiv", "psyarxiv", "zenodo"}
        if other.venue and (not self.venue or
                            self.venue.lower() in _preprint_venues
                            and other.venue.lower() not in _preprint_venues):
            self.venue = other.venue
        if other.type and (not self.type or "preprint" in self.type.lower()
                           and "preprint" not in other.type.lower()):
            self.type = other.type
        if self.year is None:
            self.year = other.year
        if len(other.abstract) > len(self.abstract):
            self.abstract = other.abstract
        if len(other.authors) > len(self.authors):
            self.authors = other.authors
        for k in other.keywords:
            if k not in self.keywords:
                self.keywords.append(k)
        self.cited_by_count = max(self.cited_by_count, other.cited_by_count)
        # Signals merge by OR for booleans: a False from one index must
        # never block a True from another (retracted=False from OpenAlex
        # once hid retracted=True from Crossref after the echo merge).
        for k, v in (other.signals or {}).items():
            if isinstance(v, bool) or isinstance(self.signals.get(k), bool):
                self.signals[k] = bool(self.signals.get(k)) or bool(v)
            elif v and not self.signals.get(k):
                self.signals[k] = v

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Paper":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in d.items() if k in known})

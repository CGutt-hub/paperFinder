"""Canonical paper record shared by all source adapters."""
from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict
from typing import Any


def normalize_doi(doi: str | None) -> str:
    if not doi:
        return ""
    d = doi.strip().lower()
    d = re.sub(r"^https?://(dx\.)?doi\.org/", "", d)
    return d.strip(" .")


def normalize_title(title: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", title.lower()).split()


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
        for attr in ("doi", "arxiv_id", "pmid", "url", "pdf_url", "venue", "type"):
            if not getattr(self, attr) and getattr(other, attr):
                setattr(self, attr, getattr(other, attr))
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
        for k, v in (other.signals or {}).items():
            self.signals.setdefault(k, v)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Paper":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in d.items() if k in known})

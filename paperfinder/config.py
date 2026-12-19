"""Configuration: projects, topics, sources. TOML, editable, no secrets required."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_TOPICS = [
    {"name": "embodied-emotions", "query": "constructed emotion embodied emotion interoception", "weight": 1.0},
    {"name": "consciousness", "query": "consciousness neural correlates embodied cognition", "weight": 0.9},
    {"name": "physio-synchrony", "query": "physiological synchrony autonomic neural synchrony", "weight": 1.0},
    {"name": "bci-hmi", "query": "brain-computer interface human-machine interaction", "weight": 0.7},
    {"name": "open-science", "query": "open science reproducibility preregistration", "weight": 0.6},
]

ALL_SOURCES = ["openalex", "crossref", "semanticscholar", "arxiv", "pubmed", "europepmc"]


@dataclass
class Topic:
    name: str
    query: str
    weight: float = 1.0


@dataclass
class Project:
    name: str
    library: str = "~/GitRef"          # GitRef library folder for this project
    tags: list[str] = field(default_factory=list)
    topics: list[Topic] = field(default_factory=list)
    review_threshold: float = 0.25     # relevance below this: logged only, no inbox
    auto_accept: bool = False          # opt-in per project
    auto_accept_relevance: float = 0.85
    auto_accept_corroboration: float = 2.0


@dataclass
class Config:
    contact_email: str = ""            # for polite pools (OpenAlex/Crossref/PubMed)
    lookback_days: int = 30            # first run / no watermark yet
    limit_per_query: int = 25
    sources: list[str] = field(default_factory=lambda: list(ALL_SOURCES))
    projects: list[Project] = field(default_factory=list)
    state_dir: str = "~/.local/share/paperfinder"

    @property
    def db_path(self) -> Path:
        return Path(self.state_dir).expanduser() / "paperfinder.db"


def default_config() -> Config:
    return Config(projects=[Project(
        name="default", tags=["paperfinder"],
        topics=[Topic(**t) for t in DEFAULT_TOPICS])])


def load_config(path: str | Path | None = None) -> Config:
    """Load TOML config; fall back to defaults only for *configuration*,
    never for paper data. A missing file is an honest, visible default."""
    candidates = [Path(path)] if path else [
        Path(os.environ.get("PAPERFINDER_CONFIG", "")),
        Path("paperfinder.toml"),
        Path("~/.config/paperfinder/paperfinder.toml").expanduser(),
    ]
    for cand in candidates:
        if str(cand) and cand.is_file():
            data = tomllib.loads(cand.read_text(encoding="utf-8"))
            return _from_dict(data)
    return default_config()


def _from_dict(data: dict) -> Config:
    cfg = Config(
        contact_email=data.get("contact_email", ""),
        lookback_days=int(data.get("lookback_days", 30)),
        limit_per_query=int(data.get("limit_per_query", 25)),
        sources=list(data.get("sources", ALL_SOURCES)),
        state_dir=data.get("state_dir", "~/.local/share/paperfinder"),
    )
    projects = data.get("projects", {})
    if isinstance(projects, dict):
        items = projects.items()
    else:
        items = [(p.get("name", "default"), p) for p in projects]
    for name, p in items:
        topics = [Topic(name=t["name"], query=t["query"], weight=float(t.get("weight", 1.0)))
                  for t in p.get("topics", [])] or [Topic(**t) for t in DEFAULT_TOPICS]
        cfg.projects.append(Project(
            name=name,
            library=p.get("library", "~/GitRef"),
            tags=list(p.get("tags", ["paperfinder"])),
            topics=topics,
            review_threshold=float(p.get("review_threshold", 0.25)),
            auto_accept=bool(p.get("auto_accept", False)),
            auto_accept_relevance=float(p.get("auto_accept_relevance", 0.85)),
            auto_accept_corroboration=float(p.get("auto_accept_corroboration", 2.0)),
        ))
    if not cfg.projects:
        cfg.projects = default_config().projects
    return cfg

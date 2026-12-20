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

ALL_SOURCES = ["openalex", "crossref", "semanticscholar", "arxiv", "pubmed",
               "europepmc", "doaj", "core", "zenodo", "psyarxiv", "biorxiv", "medrxiv"]

# Optional API keys: environment wins over config file. Keys raise rate
# limits but are never required, never logged, and must never be committed
# to a repo — prefer the environment variables.
API_KEY_ENV = {
    "openalex": "OPENALEX_API_KEY",
    "semanticscholar": "SEMANTIC_SCHOLAR_API_KEY",
    "pubmed": "NCBI_API_KEY",
}

_PLACEHOLDER_DOMAINS = ("example.org", "example.com", "example.net")


def sanitize_contact_email(email: str) -> str:
    """A placeholder like you@example.org must never be sent as a real
    mailto — it would fake polite-pool membership. Treat it as unset."""
    email = (email or "").strip()
    if not email or "@" not in email:
        return ""
    local, _, domain = email.partition("@")
    if domain.lower() in _PLACEHOLDER_DOMAINS or local.lower() in ("you", "your-email"):
        return ""
    return email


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
    api_keys: dict = field(default_factory=dict)  # optional, see API_KEY_ENV
    autostart_cooldown_minutes: int = 360  # no autostart poll if last run fresher
    lookback_days: int = 30            # first run / no watermark yet
    limit_per_query: int = 25
    sources: list[str] = field(default_factory=lambda: list(ALL_SOURCES))
    projects: list[Project] = field(default_factory=list)
    state_dir: str = "~/.local/share/paperfinder"

    def warnings(self) -> list[str]:
        """Honest configuration warnings, shown instead of silently
        running against shared IP rate-limit budgets."""
        out = []
        if not self.contact_email:
            out.append(
                "contact_email ist nicht gesetzt: OpenAlex/Crossref/PubMed "
                "laufen dann gegen das geteilte IP-Budget statt in ihren "
                "Polite Pools — HTTP 429 wird wahrscheinlicher. Echte "
                "E-Mail in paperfinder.toml eintragen (wird nur als "
                "mailto/User-Agent an die APIs geschickt).")
        return out

    @property
    def db_path(self) -> Path:
        return Path(self.state_dir).expanduser() / "paperfinder.db"


def default_config() -> Config:
    return Config(
        contact_email=sanitize_contact_email(os.environ.get("PAPERFINDER_CONTACT_EMAIL", "")),
        api_keys={src: os.environ[env] for src, env in API_KEY_ENV.items()
                  if os.environ.get(env)},
        projects=[Project(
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
    api_keys = {str(k): str(v) for k, v in (data.get("api_keys") or {}).items() if v}
    for source, env_name in API_KEY_ENV.items():
        if os.environ.get(env_name):
            api_keys[source] = os.environ[env_name]
    cfg = Config(
        contact_email=sanitize_contact_email(
            os.environ.get("PAPERFINDER_CONTACT_EMAIL") or data.get("contact_email", "")),
        api_keys=api_keys,
        autostart_cooldown_minutes=int(data.get("autostart_cooldown_minutes", 360)),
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

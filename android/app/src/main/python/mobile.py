"""Android bridge: the same paperFinder engine, on the phone.

Autostart: init() immediately starts a live poll in a background
thread — opening the app means it is already running. Real data only:
degraded sources are reported with their real error, an empty inbox
stays empty, nothing is seeded or faked.

GitRef honesty: the phone has no local GitRef folder. Accepting a
paper appends it (in GitRef's exact BibTeX format, via the engine's
own append_papers) to an on-device export library; the BibTeX export
is the bridge to the desktop program / GitRef sync.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path

from paperfinder.config import default_config
from paperfinder.engine import Engine
from paperfinder.gitref import bib_path

_engine: Engine | None = None
_lock = threading.Lock()
_polling = False
_last_report: str = ""
_last_poll_at: str = ""
_source_errors: dict[str, str] = {}
_sources_ok: list[str] = []


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def init(files_dir: str) -> str:
    """Set up engine in app-private storage and autostart a live poll."""
    global _engine
    cfg = default_config()
    cfg.state_dir = str(Path(files_dir) / "state")
    for project in cfg.projects:
        # On-device export library (GitRef format), NOT a GitRef folder.
        project.library = str(Path(files_dir) / "export-library")
        project.auto_accept = False
    _engine = Engine(cfg)
    _start_poll()
    return state()


def _start_poll() -> bool:
    global _polling
    with _lock:
        if _polling or _engine is None:
            return False
        _polling = True
    threading.Thread(target=_run_poll, daemon=True).start()
    return True


def _run_poll() -> None:
    global _polling, _last_report, _last_poll_at, _source_errors, _sources_ok
    try:
        reports = _engine.poll_all()  # type: ignore[union-attr]
        _last_report = "\n".join(r.summary() for r in reports)
        _source_errors = {}
        _sources_ok = []
        for r in reports:
            _source_errors.update(r.source_errors)
            for s in r.sources_ok:
                if s not in _sources_ok:
                    _sources_ok.append(s)
    except Exception as e:  # honest error, never fabricated papers
        _last_report = f"Poll fehlgeschlagen: {type(e).__name__}: {e}"
    finally:
        _last_poll_at = _now()
        with _lock:
            _polling = False


def poll() -> str:
    _start_poll()
    return state()


def decide(identity: str, decision: str) -> str:
    """accept -> export library (GitRef BibTeX); reject/snooze -> store."""
    if _engine is None:
        return state()
    if decision == "accepted":
        project = _engine.config.projects[0]
        _engine.accept(project, [identity])
    elif decision in ("rejected", "snoozed"):
        _engine.store.set_state(identity, decision)
    return state()


def export_bib() -> str:
    return state(include_bib=True)


def state(include_bib: bool = False) -> str:
    if _engine is None:
        return json.dumps({"ready": False, "polling": False, "papers": [],
                           "counts": {}, "report": "", "source_errors": {},
                           "sources_ok": [], "last_poll_at": "", "bib": ""})
    papers = []
    # Quarantine is visible and decidable on the phone too — labelled,
    # never silently hidden (same rule as desktop/Space).
    for state_name in ("pending", "quarantine"):
        for identity, p in _engine.store.inbox(state=state_name, limit=100):
            papers.append({
                "identity": identity, "state": state_name,
                "title": p.title, "authors": p.authors,
                "year": p.year, "venue": p.venue, "doi": p.doi, "url": p.url,
                "abstract": p.abstract[:1200], "topic": p.topic,
                "sources": p.sources, "relevance": round(p.relevance, 3),
                "corroboration": round(p.corroboration, 2),
                "psi": round(p.psi, 3),
                "quality_tier": p.quality_tier,
                "quality_score": round(p.quality_score, 2),
                "quality_reasons": p.quality_reasons[:4],
            })
    bib = ""
    if include_bib:
        path = bib_path(_engine.config.projects[0].library)
        bib = path.read_text(encoding="utf-8") if path.exists() else ""
    return json.dumps({
        "ready": True, "polling": _polling, "papers": papers,
        "counts": _engine.store.counts(), "report": _last_report,
        "source_errors": _source_errors, "sources_ok": _sources_ok,
        "last_poll_at": _last_poll_at, "bib": bib,
        "topics": [t.name for t in _engine.config.projects[0].topics],
    }, ensure_ascii=False)

"""Polling engine: sources -> dedupe/echo-merge -> score -> inbox.

distillwire transfer: per (source x topic) watermarks, provenance kept,
index echoes merged (never counted as independent evidence), degraded
sources reported honestly, watermark advances only on full success.
No fallback data: if every source fails, the run fails loudly.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from difflib import SequenceMatcher

from .config import Config, Project
from .gitref import append_papers, find_duplicate, load_library
from .http_client import HttpClient, SourceError
from .models import Paper, author_surname, normalize_title
from .scoring import score_paper
from .sources import make_adapters
from .store import Store

OVERLAP_DAYS = 7  # re-scan a week behind the watermark; dedupe absorbs it


@dataclass
class PollReport:
    project: str
    hits: int = 0
    new: int = 0
    merged: int = 0
    below_threshold: int = 0
    duplicates_in_library: int = 0
    quarantined: int = 0
    tiers: dict = field(default_factory=dict)
    auto_accepted: list[str] = field(default_factory=list)
    source_errors: dict[str, str] = field(default_factory=dict)
    sources_ok: list[str] = field(default_factory=list)
    truncated: list[str] = field(default_factory=list)  # source:topic at limit

    @property
    def total_failure(self) -> bool:
        return not self.sources_ok and bool(self.source_errors)

    def summary(self) -> str:
        lines = [f"[{self.project}] {self.hits} hits, {self.new} new in inbox, "
                 f"{self.merged} merged echoes, {self.below_threshold} below threshold, "
                 f"{self.duplicates_in_library} already in GitRef library, "
                 f"{self.quarantined} quarantined as likely slop"]
        if self.tiers:
            lines.append("  quality tiers: " + ", ".join(
                f"{k}={v}" for k, v in sorted(self.tiers.items())))
        if self.auto_accepted:
            lines.append(f"  auto-accepted into GitRef: {', '.join(self.auto_accepted)}")
        for item in self.truncated:
            lines.append(f"  TRUNCATED {item}: hit the per-query limit — "
                         "more papers may exist in the window than were "
                         "fetched (raise limit_per_query to see them)")
        for src, err in self.source_errors.items():
            lines.append(f"  DEGRADED {src}: {err} (watermark unchanged)")
        if self.total_failure:
            lines.append("  ALL SOURCES FAILED — no data was fabricated to fill the gap.")
        return "\n".join(lines)


def dedupe(papers: list[Paper]) -> list[Paper]:
    """Merge index echoes: same DOI/arXiv/PMID, else fuzzy title with guard."""
    by_identity: dict[str, Paper] = {}
    ordered: list[Paper] = []
    for paper in papers:
        existing = by_identity.get(paper.identity)
        if existing is None:
            # fuzzy title check against kept papers
            title_norm = " ".join(normalize_title(paper.title))
            surname = author_surname(paper.authors[0]).lower() \
                if paper.authors else ""
            for kept in ordered:
                # Conflicting strong identifiers never fuzzy-merge:
                # two DOIs are two records (comment/correction/version),
                # however similar their titles. Merging would silently
                # drop one identity.
                if paper.doi and kept.doi and paper.doi != kept.doi:
                    continue
                if paper.arxiv_id and kept.arxiv_id and \
                        paper.arxiv_id != kept.arxiv_id:
                    continue
                kept_norm = " ".join(normalize_title(kept.title))
                ratio = SequenceMatcher(None, title_norm, kept_norm).ratio()
                same_author = bool(surname) and bool(kept.authors) and \
                    author_surname(kept.authors[0]).lower() == surname
                year_close = (paper.year is None or kept.year is None
                              or abs(paper.year - kept.year) <= 1)
                # Generic short titles ("Editorial", "Introduction")
                # need the author guard even at near-identity.
                generic = len(title_norm.split()) < 4
                if year_close and ((ratio >= 0.92 and not generic)
                                   or (ratio >= 0.85 and same_author)):
                    existing = kept
                    break
        if existing is None:
            by_identity[paper.identity] = paper
            ordered.append(paper)
        else:
            # keep the higher-relevance topic assignment
            keep_topic = paper.topic if paper.relevance > existing.relevance else existing.topic
            existing.merge(paper)
            existing.topic = keep_topic
            by_identity[paper.identity] = existing
    return ordered


class Engine:
    def __init__(self, config: Config, store: Store | None = None):
        self.config = config
        self.store = store or Store(config.db_path)
        self.http = HttpClient(contact_email=config.contact_email,
                               api_keys=config.api_keys)
        self.adapters = make_adapters(config.sources, self.http)

    def poll_project(self, project: Project, today: date | None = None) -> PollReport:
        today = today or date.today()
        report = PollReport(project=project.name)
        library_entries = load_library(project.library)
        collected: list[Paper] = []
        rate_limited: set[str] = set()  # circuit breaker for this poll
        for topic in project.topics:
            for source_name, adapter in self.adapters.items():
                if source_name in rate_limited:
                    continue  # already 429'd: don't hammer it per topic
                wm = self.store.watermark(source_name, project.name, topic.name)
                since = (date.fromisoformat(wm) - timedelta(days=OVERLAP_DAYS)) if wm \
                    else today - timedelta(days=self.config.lookback_days)
                try:
                    hits = adapter.search(topic.query, since, self.config.limit_per_query)
                except SourceError as e:
                    if e.rate_limited:
                        rate_limited.add(source_name)
                        report.source_errors[source_name] = (
                            e.message + " Übrige Themen dieser Quelle wurden "
                            "in diesem Lauf übersprungen.")
                    else:
                        report.source_errors[source_name] = e.message
                    self.store.log_run(project.name, source_name, topic.name,
                                       "error", 0, e.message)
                    continue
                if len(hits) >= self.config.limit_per_query:
                    # Honest truncation: the window may hold more than
                    # the limit returned. Say so instead of implying
                    # completeness (watermark still advances; the
                    # 7-day overlap re-scan is the safety net).
                    report.truncated.append(f"{source_name}:{topic.name}")
                if source_name not in report.sources_ok:
                    report.sources_ok.append(source_name)
                self.store.log_run(project.name, source_name, topic.name, "ok", len(hits))
                self.store.set_watermark(source_name, project.name, topic.name,
                                         today.isoformat())
                for paper in hits:
                    paper.project = project.name
                    paper.topic = topic.name
                    score_paper(paper, topic.query, topic.weight)
                    collected.append(paper)
        report.hits = len(collected)
        deduped = dedupe(collected)
        report.merged += len(collected) - len(deduped)
        for paper in deduped:
            # re-score after merge: corroboration grew with provenance
            topic = next((t for t in project.topics if t.name == paper.topic), None)
            if topic:
                score_paper(paper, topic.query, topic.weight)
            if paper.relevance < project.review_threshold:
                report.below_threshold += 1
                continue
            if find_duplicate(library_entries, paper):
                report.duplicates_in_library += 1
                self.store.upsert(paper)
                self.store.set_state(paper.identity, "duplicate",
                                     project=project.name)
                continue
            report.tiers[paper.quality_tier] = \
                report.tiers.get(paper.quality_tier, 0) + 1
            result = self.store.upsert(paper)
            # Quarantine follows the current screening in both
            # directions: a pending paper that now screens as slop
            # (e.g. a retraction signal arrived via a later echo) moves
            # to quarantine; a quarantined paper that now screens clean
            # returns to pending. Decided states never move.
            stored = self.store.get(paper.identity, project.name)
            tier = stored.quality_tier if stored else paper.quality_tier
            if result in ("new", "merged") and tier == "wahrscheinlich Slop":
                self.store.set_state(paper.identity, "quarantine",
                                     project=project.name)
                report.quarantined += 1
                continue
            if result == "quarantine" and tier != "wahrscheinlich Slop":
                self.store.set_state(paper.identity, "pending",
                                     project=project.name)
                result = "new"  # counted once, in the branch below
            if result == "new":
                report.new += 1
                if project.auto_accept \
                        and paper.quality_tier == "vertrauenswürdig" \
                        and paper.relevance >= project.auto_accept_relevance \
                        and paper.corroboration >= project.auto_accept_corroboration:
                    added, _ = append_papers(project.library, [paper], project.tags)
                    if added:
                        self.store.set_state(paper.identity, "accepted",
                                             project=project.name)
                        report.auto_accepted.extend(added)
            elif result == "merged":
                report.merged += 1
        return report

    def poll_all(self) -> list[PollReport]:
        return [self.poll_project(p) for p in self.config.projects]

    def accept(self, project: Project, identities: list[str]) -> tuple[list[str], list[str]]:
        """Write accepted papers into the project's GitRef library."""
        papers = [p for i in identities
                  if (p := self.store.get(i, project.name)) is not None]
        added, skipped = append_papers(project.library, papers, project.tags)
        for paper in papers:
            state = "duplicate" if paper.title in skipped else "accepted"
            self.store.set_state(paper.identity, state, project=project.name)
        return added, skipped


def autostart_cooldown(config: Config, store: Store, project_name: str,
                       now: datetime | None = None) -> tuple[bool, str]:
    """(blocked, message): opening the program must not mean a poll storm.
    If the last poll is fresher than the cooldown, autostart skips and
    says so honestly; a manual poll always runs."""
    minutes = config.autostart_cooldown_minutes
    if minutes <= 0:
        return False, ""
    last = store.last_run_at(project_name)
    if last is None:
        return False, ""
    now = now or datetime.now(timezone.utc)
    age_minutes = (now - last).total_seconds() / 60.0
    if age_minutes >= minutes:
        return False, ""
    return True, (f"Zuletzt geprüft vor {age_minutes:.0f} Min — "
                  f"Autostart-Poll übersprungen (Cooldown {minutes} Min, "
                  "schont die API-Rate-Limits). "
                  "„Jetzt erneut pollen“ startet trotzdem sofort.")

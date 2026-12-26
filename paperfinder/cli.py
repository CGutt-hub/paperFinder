"""paperFinder CLI: poll, review, accept/reject/snooze, status, doctor, serve.

Honest by design: errors and empty results are shown as what they are.
There is no demo/fallback mode.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta

from .config import Config, Project, load_config
from .engine import Engine
from .http_client import HttpClient, SourceError
from .library import scan_library, search_entries
from .models import Paper
from .scoring import quadrant
from .sources import make_adapters
from .store import Store


def _project(cfg: Config, name: str | None) -> Project:
    if name:
        for p in cfg.projects:
            if p.name == name:
                return p
        raise SystemExit(f"unknown project {name!r}; known: {[p.name for p in cfg.projects]}")
    return cfg.projects[0]


def _card(identity: str, paper: Paper) -> str:
    authors = ", ".join(paper.authors[:3]) + (" et al." if len(paper.authors) > 3 else "")
    lines = [
        f"{paper.title}",
        f"  {authors} ({paper.year or 'n.d.'}) {paper.venue}",
        f"  relevance={paper.relevance:.2f} corroboration={paper.corroboration:.1f} "
        f"psi={paper.psi:.2f} [{quadrant(paper)}] topic={paper.topic}",
        f"  quality={paper.quality_tier or 'unscreened'} "
        f"({paper.quality_score:.2f}): "
        f"{'; '.join(paper.quality_reasons[:4])}",
        f"  sources={','.join(paper.sources)} doi={paper.doi or '-'} "
        f"arxiv={paper.arxiv_id or '-'}",
        f"  id={identity}",
    ]
    if paper.abstract:
        lines.append(f"  {paper.abstract[:240]}…")
    return "\n".join(lines)


def _warn(cfg: Config) -> None:
    for warning in cfg.warnings():
        print(f"WARNUNG: {warning}", file=sys.stderr)


def cmd_poll(cfg: Config, args) -> int:
    _warn(cfg)
    engine = Engine(cfg)
    projects = [_project(cfg, args.project)] if args.project else cfg.projects
    exit_code = 0
    for project in projects:
        report = engine.poll_project(project)
        print(report.summary())
        if report.total_failure:
            exit_code = 1
    return exit_code


def cmd_inbox(cfg: Config, args) -> int:
    store = Store(cfg.db_path)
    project = _project(cfg, args.project)
    items = store.inbox(project.name, state=args.state, limit=args.limit)
    if not items:
        print(f"Inbox empty for project {project.name!r} (state={args.state}). "
              "Run `paperfinder poll` to fetch real papers.")
        return 0
    for identity, paper in items:
        print(_card(identity, paper))
        print()
    print(f"{len(items)} paper(s). Accept: paperfinder accept <id>…  "
          "Reject: paperfinder reject <id>…")
    return 0


def cmd_review(cfg: Config, args) -> int:
    store = Store(cfg.db_path)
    engine = Engine(cfg, store)
    project = _project(cfg, args.project)
    items = store.inbox(project.name, limit=args.limit)
    if not items:
        print("Nothing to review. Run `paperfinder poll` first.")
        return 0
    for identity, paper in items:
        print(_card(identity, paper))
        try:
            choice = input("[a]ccept [r]eject [s]nooze [q]uit > ").strip().lower()
        except EOFError:
            print("\n(no input — stopping review, rest stays pending)")
            break
        if choice == "q":
            break
        if choice == "a":
            added, skipped = engine.accept(project, [identity])
            print(f"  -> GitRef: {added or 'duplicate, skipped'}")
        elif choice == "r":
            store.set_state(identity, "rejected")
            print("  -> rejected (will not resurface)")
        elif choice == "s":
            store.set_state(identity, "snoozed")
            print("  -> snoozed 14 days")
        else:
            print("  -> skipped, stays pending")
    return 0


def cmd_decide(cfg: Config, args, state: str) -> int:
    store = Store(cfg.db_path)
    project = _project(cfg, args.project)
    if state == "accepted":
        engine = Engine(cfg, store)
        added, skipped = engine.accept(project, args.ids)
        print(f"Added to {project.library}: {added}")
        if skipped:
            print(f"Skipped as duplicates: {skipped}")
        return 0
    missing = [i for i in args.ids
               if not store.set_state(i, state, project=project.name)]
    print(f"{state}: {len(args.ids) - len(missing)} paper(s)")
    if missing:
        print(f"unknown ids: {missing}", file=sys.stderr)
        return 1
    return 0



def cmd_library(cfg: Config, args) -> int:
    """Browse a project's existing GitRef resources stock."""
    project = _project(cfg, args.project)
    view = scan_library(project.library)
    if not view.bib_exists:
        print(f"Keine GitRef-Library unter {view.library}/resources/"
              ".resources.bib — Pfad in paperfinder.toml prüfen oder per "
              "Accept das erste Paper anlegen.")
        return 1
    entries = search_entries(view.entries, args.query or "",
                             args.year or "", args.tag or "")
    if getattr(args, "screen", False):
        from .screening import screen_library_entry
        for e in entries:
            p = screen_library_entry(
                {"title": e.title, "author": e.author, "year": e.year,
                 "doi": e.doi, "journal": e.journal,
                 "abstract": e.abstract, "eprint": e.eprint})
            warn = " ⚠ RETRACTION" if p.quality_score == 0 else ""
            print(f"[{e.key}] {p.quality_tier} ({p.quality_score:.2f})"
                  f"{warn}: {'; '.join(p.quality_reasons[:3])}")
        print("Screening ist eine Heuristik, kein Wahrheitsurteil.")
        return 0
    for e in entries:
        files = f" files={','.join(e.files)}" if e.files else ""
        print(f"[{e.key}] {e.title} ({e.year or 'n.d.'}) "
              f"doi={e.doi or '-'}{files}")
    print(f"{len(entries)} von {len(view.entries)} Einträgen in "
          f"{view.library}/resources/")
    if view.orphan_files:
        print(f"Dateien ohne BibTeX-Eintrag: {', '.join(view.orphan_files)}")
    return 0


def cmd_digest(cfg: Config, args) -> int:
    """Inbox digest with quality tiers (Markdown or CSV)."""
    store = Store(cfg.db_path)
    project = _project(cfg, args.project)
    items = (store.inbox(project.name, limit=200)
             + store.inbox(project.name, state="quarantine", limit=200))
    if args.format == "csv":
        print("tier,quality,psi,relevance,corroboration,year,title,doi,sources,reasons")
        for _, p in items:
            row = [p.quality_tier, f"{p.quality_score:.2f}", f"{p.psi:.2f}",
                   f"{p.relevance:.2f}", f"{p.corroboration:.1f}",
                   str(p.year or ""), '"' + p.title.replace('"', "'") + '"',
                   p.doi, "+".join(p.sources),
                   '"' + "; ".join(p.quality_reasons).replace('"', "'") + '"']
            print(",".join(row))
    else:
        print(f"# paperFinder Digest — {project.name}")
        print("Screening ist eine erklärbare Heuristik, kein Wahrheitsurteil. "
              "Quarantäne = gekennzeichnet, nicht gelöscht.")
        for tier in ("vertrauenswürdig", "prüfen", "wahrscheinlich Slop"):
            group = [p for _, p in items if p.quality_tier == tier]
            print(f"\n## {tier} ({len(group)})")
            for p in group:
                print(f"- **{p.title}** ({p.year or 'n.d.'}) "
                      f"Q={p.quality_score:.2f} Psi={p.psi:.2f} "
                      f"DOI={p.doi or '-'} — "
                      f"{'; '.join(p.quality_reasons[:3])}")
    return 0


def cmd_status(cfg: Config, args) -> int:
    store = Store(cfg.db_path)
    for project in cfg.projects:
        counts = store.counts(project.name)
        print(f"project {project.name!r} library={project.library} "
              f"topics={[t.name for t in project.topics]}")
        print(f"  inbox: {counts or 'empty'}")
    print("recent runs:")
    for run in store.recent_runs(12):
        print(f"  {run['started_at']} {run['project']}/{run['topic']} "
              f"{run['source']}: {run['status']} hits={run['hits']}"
              + (f" error={run['error']}" if run["error"] else ""))
    return 0


def cmd_doctor(cfg: Config, args) -> int:
    """Live-check every configured source with a tiny real query."""
    _warn(cfg)
    print(f"Polite Pool (contact_email): {'ja' if cfg.contact_email else 'NEIN'}; "
          f"API-Keys hinterlegt: {sorted(cfg.api_keys) or 'keine'}")
    http = HttpClient(contact_email=cfg.contact_email, api_keys=cfg.api_keys)
    adapters = make_adapters(cfg.sources, http)
    since = date.today() - timedelta(days=365)
    failures = 0
    for name, adapter in adapters.items():
        try:
            hits = adapter.search("embodied emotion", since, 1)
            print(f"{name}: OK ({len(hits)} hit(s) for probe query)")
        except SourceError as e:
            failures += 1
            print(f"{name}: ERROR {e.message}")
    return 1 if failures == len(adapters) else 0


def cmd_search(cfg: Config, args) -> int:
    """One-off live search across sources; prints real hits, stores nothing."""
    _warn(cfg)
    http = HttpClient(contact_email=cfg.contact_email, api_keys=cfg.api_keys)
    adapters = make_adapters(cfg.sources, http)
    since = date.today() - timedelta(days=args.days)
    from .engine import dedupe
    from .scoring import score_paper
    collected: list[Paper] = []
    for name, adapter in adapters.items():
        try:
            hits = adapter.search(args.query, since, args.limit)
            print(f"{name}: {len(hits)} hit(s)", file=sys.stderr)
            collected.extend(hits)
        except SourceError as e:
            print(f"{name}: ERROR {e.message}", file=sys.stderr)
    deduped = dedupe(collected)  # echoes merged before ranking/showing
    for paper in deduped:
        score_paper(paper, args.query)
    for paper in sorted(deduped, key=lambda p: -p.psi)[:args.limit]:
        print(_card(paper.identity, paper))
        print()
    if not deduped:
        print("No hits from any source (or all sources failed — see above).")
        return 1
    return 0


def cmd_serve(cfg: Config, args) -> int:
    from .webui import serve
    serve(cfg, _project(cfg, args.project), port=args.port,
          open_browser=not args.no_open, autostart=not args.no_autostart)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="paperfinder",
        description="Continuously find topic-relevant papers and feed GitRef. "
                    "Real API data only — no fallback, no demo data.")
    parser.add_argument("--config", help="path to paperfinder.toml")
    sub = parser.add_subparsers(dest="command")  # no command = autostart UI

    p = sub.add_parser("poll", help="poll all sources for new papers into the inbox")
    p.add_argument("--project")
    p.set_defaults(fn=cmd_poll)

    p = sub.add_parser("inbox", help="list inbox papers by Psi")
    p.add_argument("--project")
    p.add_argument("--state", default="pending")
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(fn=cmd_inbox)

    p = sub.add_parser("review", help="interactive accept/reject/snooze")
    p.add_argument("--project")
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(fn=cmd_review)

    for name, state in [("accept", "accepted"), ("reject", "rejected"), ("snooze", "snoozed")]:
        p = sub.add_parser(name, help=f"mark papers {state}")
        p.add_argument("--project")
        p.add_argument("ids", nargs="+")
        p.set_defaults(fn=lambda cfg, args, s=state: cmd_decide(cfg, args, s))

    p = sub.add_parser("library", help="browse the project's existing "
                       "GitRef resources stock")
    p.add_argument("--project")
    p.add_argument("query", nargs="?", help="free-text filter")
    p.add_argument("--year")
    p.add_argument("--tag")
    p.add_argument("--screen", action="store_true",
                   help="existing stock through trust/slop screening "
                        "(incl. retraction warnings)")
    p.set_defaults(fn=cmd_library)

    p = sub.add_parser("digest", help="inbox digest with quality tiers")
    p.add_argument("--project")
    p.add_argument("--format", choices=["md", "csv"], default="md")
    p.set_defaults(fn=cmd_digest)

    p = sub.add_parser("status", help="inbox counts and recent poll runs")
    p.set_defaults(fn=cmd_status)

    p = sub.add_parser("doctor", help="live-check all configured sources")
    p.set_defaults(fn=cmd_doctor)

    p = sub.add_parser("search", help="one-off live search, stores nothing")
    p.add_argument("query")
    p.add_argument("--days", type=int, default=365)
    p.add_argument("--limit", type=int, default=10)
    p.set_defaults(fn=cmd_search)

    p = sub.add_parser("serve", help="autostart: live poll + local web UI "
                       "(yellow-grey), opens in browser")
    p.add_argument("--project")
    p.add_argument("--port", type=int, default=7343)
    p.add_argument("--no-open", action="store_true",
                   help="do not open the browser automatically")
    p.add_argument("--no-autostart", action="store_true",
                   help="do not start a live poll on launch")
    p.set_defaults(fn=cmd_serve)

    args = parser.parse_args(argv)
    if not getattr(args, "fn", None):
        # Double-click / bare `paperfinder`: autostart poll + UI.
        args = parser.parse_args((["--config", args.config] if args.config
                                  else []) + ["serve"])
    cfg = load_config(args.config)
    return args.fn(cfg, args)


if __name__ == "__main__":
    raise SystemExit(main())

"""Shared paperFinder + GitRef surface: inbox and library browser.

One UI, two tabs per project: the paperFinder review inbox and the
project's GitRef resources stock (existing entries + files, searchable).
Accepting a paper makes it appear in the library tab immediately;
inbox papers already in the library are labelled, not hidden.

Local inbox UI in matte-black gothic tokens (bg #0a0a0c, surface #16161a,
border #2b2b31, text #e9e3d3, muted #a39c8c, gold #c9a227, copper #b87333,
silver #c7c9d1; Georgia serif display, radius 2-6px, pointed-arch motif).

Autostart by design: opening the program starts a live poll immediately
and opens this UI in the browser — no button press needed to get going.
Localhost only. Shows real inbox papers from SQLite; an empty inbox is
shown as empty, degraded sources are shown with their real error.
Accept writes into the project's GitRef library (desktop program).
No seed/fallback/demo data anywhere in this surface.
"""
from __future__ import annotations

import html
import json
import threading
import urllib.parse
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .config import Config, Project
from .engine import Engine, PollReport, autostart_cooldown
from .library import LibraryView, annotate_inbox, pdf_text, \
    entry_fingerprint, safe_resource_path, scan_library, \
    search_entries, update_entry
from .scoring import quadrant
from .store import Store


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class PollRunner:
    """Runs one live poll at a time in a background thread.

    start() returns False when a poll is already running, so autostart
    plus a manual click can never double-poll. Status is honest: a
    failed poll reports its error, it never swaps in invented data.
    """

    def __init__(self, poll_fn, cooldown_check=None):
        self._poll_fn = poll_fn
        self._cooldown_check = cooldown_check  # () -> (blocked, message)
        self._lock = threading.Lock()
        self._thread = None
        self.status = {"state": "idle", "started_at": None,
                       "finished_at": None, "summary": "",
                       "source_errors": {}, "error": ""}

    @property
    def running(self) -> bool:
        with self._lock:
            return self.status["state"] == "running"

    def start(self, force: bool = False) -> bool:
        if not force and self._cooldown_check is not None:
            blocked, message = self._cooldown_check()
            if blocked:
                with self._lock:
                    if self.status["state"] != "running":
                        self.status = {"state": "cooldown",
                                       "started_at": None, "finished_at": _now(),
                                       "summary": message,
                                       "source_errors": {}, "error": ""}
                return False
        with self._lock:
            if self.status["state"] == "running":
                return False
            self.status = {"state": "running", "started_at": _now(),
                           "finished_at": None, "summary": "",
                           "source_errors": {}, "error": ""}
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="paperfinder-poll")
        self._thread.start()
        return True

    def _run(self) -> None:
        try:
            report = self._poll_fn()
            with self._lock:
                self.status.update(
                    state="done", finished_at=_now(),
                    summary=report.summary(),
                    source_errors=dict(report.source_errors),
                    error="all sources failed" if report.total_failure else "")
        except Exception as exc:  # honest failure, shown as-is
            with self._lock:
                self.status.update(state="error", finished_at=_now(),
                                   error=f"{type(exc).__name__}: {exc}")

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self.status)


CSS = """
*{box-sizing:border-box}
body{background:#0a0a0c;color:#e9e3d3;font-family:system-ui,sans-serif;margin:0}
header{padding:.8rem 1rem;border-bottom:2px solid #c9a227;box-shadow:0 1px 0 #b87333;display:flex;
gap:1rem;align-items:center;flex-wrap:wrap}
h1{color:#c9a227;font-size:1.35rem;margin:0;font-family:Georgia,'Times New Roman',serif;letter-spacing:.02em}
.meta{color:#a39c8c;font-size:.88em}
.layout{display:grid;grid-template-columns:15rem 1fr 24rem;gap:0;
height:calc(100vh - 8.5rem)}
.col{overflow-y:auto;padding:.8rem;border-right:1px solid #2b2b31}
.col:last-child{border-right:none}
.col h2{font-size:1rem;font-family:Georgia,'Times New Roman',serif;color:#c9a227;margin:.6rem 0 .4rem}
.nav a{display:block;padding:.45rem .6rem;border-radius:4px;color:#e9e3d3;
text-decoration:none}
.nav a:hover{background:#16161a}
.nav a.active{background:#2b2b31;color:#c9a227}
.item{padding:.6rem;border-bottom:1px solid #2b2b31;cursor:pointer}
.item:hover{background:#16161a}
.item.active{background:#2b2b31;border-left:3px solid #c9a227}
.badge{color:#0a0a0c;background:#c9a227;border-radius:3px;
padding:.05rem .4rem;font-size:.75em}
.badge.grey{background:#a39c8c;color:#0a0a0c}
.badge.new{background:#7a9a2e;color:#0a0a0c}
.badge.trusted{background:#7a9a2e;color:#0a0a0c}
.badge.check{background:#c9a227;color:#0a0a0c}
.badge.slop{background:#a33;color:#fff}
button{background:#2b2b31;color:#e9e3d3;border:1px solid #b87333;border-radius:4px;
padding:.5rem 1rem;cursor:pointer;min-height:2.6rem}
button:hover{border-color:#c9a227;color:#c9a227}
a{color:#c9a227}
#status{background:#16161a;border-bottom:1px solid #2b2b31;
padding:.5rem 1rem;white-space:pre-wrap;font-size:.9em}
input,select,textarea{background:#16161a;color:#e9e3d3;border:1px solid #b87333;
border-radius:4px;padding:.45rem;width:100%}
label{display:block;margin:.6rem 0 .2rem;color:#a39c8c;font-size:.88em}
iframe.pdf{width:100%;height:55vh;border:1px solid #2b2b31;background:#16161a}
form.filters{display:flex;gap:.5rem;margin-bottom:.6rem}
form.filters input{flex:1}
@media (max-width:60rem){
 .layout{grid-template-columns:1fr;height:auto}
 .col{border-right:none;border-bottom:1px solid #2b2b31;overflow:visible}
}
"""

SCRIPT = """
let wasRunning = false;
async function tick() {
  try {
    const r = await fetch('/api/status?project=__PROJECT__');
    const s = await r.json();
    const el = document.getElementById('status');
    if (s.state === 'running') {
      wasRunning = true;
      el.textContent = 'Live-Poll läuft seit ' + s.started_at + ' …';
    } else if (s.state === 'cooldown') {
      el.textContent = s.summary || 'Autostart-Poll im Cooldown.';
    } else if (s.state === 'done' || s.state === 'error') {
      el.textContent = ((s.summary || '') +
        (s.error ? '\\nFehler: ' + s.error : '') +
        '\\nAbruf: ' + (s.finished_at || '')).trim();
      if (wasRunning) { wasRunning = false; location.reload(); return; }
    } else {
      el.textContent = 'Bereit. Letzter Poll: ' + (s.finished_at || 'noch keiner');
    }
  } catch (e) {}
  setTimeout(tick, 2000);
}
tick();
"""


def _esc(value) -> str:
    return html.escape(str(value or ""))


def _url(**params) -> str:
    return "/?" + urllib.parse.urlencode(
        {k: v for k, v in params.items() if v not in ("", None)})


def _left(cfg, project, view_name, inbox_count, library, query):
    def nav(label, **params):
        active = ' class="active"' if params.get("view") == view_name and \
            params.get("project", project.name) == project.name else ""
        return f'<a{active} href="{_url(q=query, **params)}">{label}</a>'
    parts = ["<h2>Projekte</h2><div class=\"nav\">"]
    for p in cfg.projects:
        parts.append(nav(_esc(p.name), project=p.name, view=view_name))
    parts.append("</div><h2>Sammlungen</h2><div class=\"nav\">")
    parts.append(nav(f"✨ Neu (Inbox) ({inbox_count})",
                     project=project.name, view="inbox"))
    parts.append(nav(f"📚 Library ({len(library.entries)})",
                     project=project.name, view="library"))
    parts.append("</div>")
    if library.tags:
        parts.append("<h2>Tags</h2><div class=\"nav\">")
        for t in library.tags:
            parts.append(nav(_esc(t), project=project.name,
                             view=f"tag:{t}"))
        parts.append("</div>")
    if library.years:
        parts.append("<h2>Jahre</h2><div class=\"nav\">")
        for y in library.years:
            parts.append(nav(_esc(y), project=project.name,
                             view=f"year:{y}"))
        parts.append("</div>")
    parts.append(f'<p class="meta">Library: {_esc(project.library)}<br>'
                 "Bestand wird bei jedem Aufruf frisch gelesen. "
                 "Sync bleibt <code>gitref sync</code> — nie Auto-Push.<br>"
                 "Diese UI ist nur ein Add-on: GitRef funktioniert "
                 "vollständig per Terminal und Ordner-Navigieren; "
                 "alles hier landet als plain BibTeX/Dateien im "
                 "resources/-Ordner.</p>")
    return "".join(parts)


def _center(project, view_name, query, annotated, library, selected):
    search = f"""<form class="filters" method="get" action="/">
<input type="hidden" name="project" value="{_esc(project.name)}">
<input type="hidden" name="view" value="{_esc(view_name)}">
<input type="search" name="q" value="{_esc(query)}"
 placeholder="Suche: Titel, Autor, Tag, PDF-Text …">
<button type="submit">Suchen</button></form>"""
    items = []
    if view_name == "inbox":
        shown = [(i, p, k) for i, p, k in annotated
                 if not query or query.lower() in
                 (p.title + " " + " ".join(p.authors)).lower()
                 or query.lower() in p.quality_tier.lower()]
        if not shown:
            items.append("<p>Inbox leer — keine Ersatzdaten. "
                         "Autostart-Poll siehe Status oben.</p>")
        for identity, p, library_key in shown:
            badge = (f'<span class="badge grey">bereits in Library: '
                     f'{_esc(library_key)}</span>' if library_key
                     else '<span class="badge new">neu</span>')
            tier_cls = {"vertrauenswürdig": "trusted", "prüfen": "check",
                        "wahrscheinlich Slop": "slop"}.get(p.quality_tier, "grey")
            if p.quality_tier:
                badge += (f' <span class="badge {tier_cls}">'
                          f'{_esc(p.quality_tier)} {p.quality_score:.2f}</span>')
            cls = "item active" if selected == identity else "item"
            items.append(f"""<div class="{cls}" onclick="location.href='{_url(project=project.name, view='inbox', q=query, sel=identity)}'">
<strong>{_esc(p.title)}</strong> {badge}
<div class="meta">{_esc(', '.join(p.authors[:2]))} ({p.year or 'n.d.'})
· Psi {p.psi:.2f} · {_esc(p.topic)}</div></div>""")
    else:
        year = view_name[5:] if view_name.startswith("year:") else ""
        tag = view_name[4:] if view_name.startswith("tag:") else ""
        entries = search_entries(library.entries, "", year, tag)
        if query:
            q = query.lower()
            matched, pdf_hits = [], {}
            for e in entries:
                hay = " ".join([e.key, e.title, e.author, e.journal,
                                e.abstract, e.doi,
                                ", ".join(e.keywords)]).lower()
                if all(w in hay for w in q.split()):
                    matched.append(e)
                    continue
                # PDF full-text (stdlib extraction, best effort)
                for name in e.files:
                    if name.lower().endswith(".pdf"):
                        path = safe_resource_path(project.library, name)
                        if path and q in pdf_text(path).lower():
                            matched.append(e)
                            pdf_hits[e.key] = name
                            break
            entries = matched
        else:
            pdf_hits = {}
        if not library.bib_exists:
            items.append(f"<p>Keine GitRef-Library unter "
                         f"<code>{_esc(library.library)}/resources/"
                         ".resources.bib</code>. Pfad in paperfinder.toml "
                         "prüfen oder per Accept das erste Paper anlegen. "
                         "Keine Ersatzdaten.</p>")
        elif not entries:
            items.append("<p>Keine Einträge für diese Ansicht/Suche.</p>")
        for e in entries:
            cls = "item active" if selected == e.key else "item"
            pdf = " 📄" if any(f.lower().endswith(".pdf")
                               for f in e.files) else ""
            hit = (' <span class="badge">PDF-Treffer</span>'
                   if e.key in pdf_hits else "")
            items.append(f"""<div class="{cls}" onclick="location.href='{_url(project=project.name, view=view_name, q=query, sel=e.key)}'">
<strong>{_esc(e.title or e.key)}</strong>{pdf}{hit}
<div class="meta">{_esc(', '.join(e.authors[:2]))} ({_esc(e.year or 'n.d.')})
· {_esc(e.key)}</div></div>""")
        if library.orphan_files and view_name == "library" and not query:
            orphans = "".join(f"<li>{_esc(n)}</li>"
                              for n in library.orphan_files)
            items.append(f"<div class=\"item\"><strong>Dateien ohne "
                         f"BibTeX-Eintrag</strong><ul>{orphans}</ul></div>")
    return search + "".join(items)


def _right(project, view_name, selected, annotated, library, message=""):
    if message:
        head = f'<div id="status">{_esc(message)}</div>'
    else:
        head = ""
    if view_name == "inbox":
        found = next((a for a in annotated if a[0] == selected), None)
        if not found:
            return head + ("<h2>Details</h2><p class=\"meta\">Links ein "
                           "Paper auswählen. Neue Treffer sind als "
                           "„neu“ gekennzeichnet, Duplikate als "
                           "„bereits in Library“.</p>")
        identity, p, library_key = found
        doi = (f'<a href="https://doi.org/{_esc(p.doi)}">DOI {_esc(p.doi)}</a>'
               if p.doi else "kein DOI")
        pdf = (f'<p><a href="{_esc(p.pdf_url)}">PDF (Quelle)</a></p>'
               if p.pdf_url else "")
        if library_key:
            actions = (f"<p><span class=\"badge grey\">bereits in Library: "
                       f"{_esc(library_key)}</span></p>")
        else:
            actions = f"""<form method="post" action="/decide">
<input type="hidden" name="id" value="{_esc(identity)}">
<input type="hidden" name="project" value="{_esc(project.name)}">
<button name="action" value="accept">Accept → GitRef</button>
<button name="action" value="reject">Reject</button>
<button name="action" value="snooze">Snooze</button></form>"""
        return head + f"""<h2>Neues Paper</h2>
<p><strong>{_esc(p.title)}</strong></p>
<p class="meta">{_esc(', '.join(p.authors))} ({p.year or 'n.d.'}) ·
{_esc(p.venue)}<br>{doi}<br>
Relevanz {p.relevance:.2f} · Corroboration {p.corroboration:.1f} ·
Psi {p.psi:.2f} · Thema {_esc(p.topic)} ·
Quellen {_esc(', '.join(p.sources))}<br>
Qualität: <strong>{_esc(p.quality_tier or 'unscreened')}</strong>
({p.quality_score:.2f}) — Screening-Heuristik, kein Wahrheitsurteil</p>
<ul class="meta">{''.join(f'<li>{_esc(r)}</li>' for r in p.quality_reasons)}</ul>
<p>{_esc(p.abstract or 'Kein Abstract von den Quellen geliefert.')}</p>
{pdf}{actions}"""
    entry = next((e for e in library.entries if e.key == selected), None)
    if not entry:
        return head + ("<h2>Metadaten</h2><p class=\"meta\">In der Mitte "
                       "einen Eintrag auswählen — hier erscheinen PDF "
                       "und editierbare Metadaten.</p>")
    pdfs = [f for f in entry.files if f.lower().endswith(".pdf")]
    viewer = ""
    if pdfs:
        src = (f"/file?project={urllib.parse.quote(project.name)}"
               f"&name={urllib.parse.quote(pdfs[0])}")
        viewer = (f'<h2>PDF</h2><iframe class="pdf" src="{src}"></iframe>'
                  f'<p class="meta"><a href="{src}">{_esc(pdfs[0])} '
                  "in neuem Tab öffnen</a></p>")
        path = safe_resource_path(project.library, pdfs[0])
        text_len = len(pdf_text(path)) if path else 0
        viewer += (f'<p class="meta">PDF-Text extrahierbar: '
                   f'{text_len} Zeichen'
                   + (" (Volltextsuche greift)" if text_len > 200 else
                      " — vermutlich Scan/Bild-PDF, Volltextsuche "
                      "greift hier ehrlich nicht") + "</p>")
    other_files = [f for f in entry.files if f not in pdfs]
    files = "".join(
        f'<p><a href="/file?project={urllib.parse.quote(project.name)}'
        f'&name={urllib.parse.quote(f)}">📄 {_esc(f)}</a></p>'
        for f in other_files)
    doi = (f'<a href="{_esc(entry.doi_url)}">DOI öffnen</a>'
           if entry.doi else "")
    return head + f"""{viewer}{files}
<h2>Metadaten — {_esc(entry.key)}</h2>
<form method="post" action="/edit">
<input type="hidden" name="project" value="{_esc(project.name)}">
<input type="hidden" name="key" value="{_esc(entry.key)}">
<input type="hidden" name="expected" value="{entry_fingerprint({'key': entry.key, 'type': entry.type, 'title': entry.title, 'author': entry.author, 'year': entry.year, 'journal': entry.journal, 'doi': entry.doi, 'url': entry.url, 'abstract': entry.abstract, 'keywords': ', '.join(entry.keywords), 'note': entry.note, 'eprint': entry.eprint})}">
<label>Titel</label><textarea name="title" rows="2">{_esc(entry.title)}</textarea>
<label>Autoren (mit „and“ getrennt)</label>
<input name="author" value="{_esc(entry.author)}">
<label>Jahr</label><input name="year" value="{_esc(entry.year)}">
<label>Journal/Venue</label><input name="journal" value="{_esc(entry.journal)}">
<label>DOI</label><input name="doi" value="{_esc(entry.doi)}"> {doi}
<label>URL</label><input name="url" value="{_esc(entry.url)}">
<label>Tags/Keywords (Komma-getrennt)</label>
<input name="keywords" value="{_esc(', '.join(entry.keywords))}">
<label>Abstract</label>
<textarea name="abstract" rows="5">{_esc(entry.abstract)}</textarea>
<label>Notizen</label>
<textarea name="note" rows="3">{_esc(entry.note)}</textarea>
<p><button type="submit">In .resources.bib speichern</button></p>
<p class="meta">Backup + atomarer Write + Re-Parse-Validierung.
GitRef-Format bleibt, nie Auto-Push.</p></form>"""


def _page(cfg, project, view_name, query, selected, message=""):
    store = Store(cfg.db_path)
    try:
        items = store.inbox(project.name, limit=100)
        items += store.inbox(project.name, state="quarantine", limit=100)
        dup_items = store.inbox(project.name, state="duplicate", limit=100)
    finally:
        store.close()
    library = scan_library(project.library)  # fresh on every request
    annotated = annotate_inbox(items + dup_items, library)
    inbox_count = sum(1 for a in annotated if not a[2])
    warning = "".join(f'<div id="status">⚠ {_esc(w)}</div>'
                      for w in cfg.warnings())
    script = SCRIPT.replace("__PROJECT__",
                            urllib.parse.quote(project.name))
    return f"""<!DOCTYPE html><html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>paperFinder + GitRef — {_esc(project.name)}</title>
<style>{CSS}</style></head><body>
<header><h1>paperFinder + GitRef</h1>
<span class="meta">{_esc(project.name)} · {inbox_count} neu ·
{len(library.entries)} in Library · nur echte Daten</span>
<form method="post" action="/poll">
<input type="hidden" name="project" value="{_esc(project.name)}">
<button type="submit">Jetzt erneut pollen</button></form></header>
{warning}<div id="status">Autostart: Live-Poll wird vorbereitet …</div>
<div class="layout">
<div class="col">{_left(cfg, project, view_name, inbox_count, library, query)}</div>
<div class="col">{_center(project, view_name, query, annotated, library, selected)}</div>
<div class="col">{_right(project, view_name, selected, annotated, library, message)}</div>
</div>
<script>{script}</script></body></html>"""


def make_runner(cfg: Config, project: Project) -> PollRunner:
    def poll() -> PollReport:
        engine = Engine(cfg, Store(cfg.db_path))  # own store per thread
        return engine.poll_project(project)

    def cooldown():
        store = Store(cfg.db_path)
        try:
            return autostart_cooldown(cfg, store, project.name)
        finally:
            store.close()

    return PollRunner(poll, cooldown_check=cooldown)


def serve(cfg: Config, project: Project, port: int = 7343,
          open_browser: bool = True, autostart: bool = True) -> None:
    runners = {p.name: make_runner(cfg, p) for p in cfg.projects}
    by_name = {p.name: p for p in cfg.projects}

    def pick(name: str) -> Project:
        return by_name.get(name, project)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            params = urllib.parse.parse_qs(parsed.query)
            current = pick(params.get("project", [""])[0])
            if parsed.path == "/api/status":
                self._send(200, json.dumps(
                    runners[current.name].snapshot()).encode(),
                    "application/json")
                return
            if parsed.path == "/file":
                path = safe_resource_path(
                    current.library, params.get("name", [""])[0])
                if path is None:
                    self._send(404, b"Datei nicht gefunden.",
                               "text/plain; charset=utf-8")
                    return
                ctype = ("application/pdf" if path.suffix.lower() == ".pdf"
                         else "application/octet-stream")
                self._send(200, path.read_bytes(), ctype)
                return
            view = params.get("view", params.get("tab", ["inbox"]))[0]
            body = _page(cfg, current, view,
                         params.get("q", [""])[0],
                         params.get("sel", [""])[0],
                         params.get("msg", [""])[0]).encode()
            self._send(200, body, "text/html; charset=utf-8")

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            form = urllib.parse.parse_qs(self.rfile.read(length).decode())
            current = pick(form.get("project", [""])[0])
            tab, sel, msg = "inbox", "", ""
            if self.path == "/edit":
                key = form.get("key", [""])[0]
                updates = {f: form.get(f, [""])[0] for f in
                           ("title", "author", "year", "journal", "doi",
                            "url", "keywords", "abstract", "note")}
                try:
                    update_entry(current.library, key, updates,
                                 expected=form.get("expected", [""])[0])
                    msg = f"Gespeichert: {key} in .resources.bib aktualisiert."
                except Exception as exc:
                    msg = f"Fehler beim Speichern: {exc}"
                tab, sel = "library", key
            elif self.path == "/poll":
                runners[current.name].start(force=True)
            elif self.path == "/decide":
                identity = form.get("id", [""])[0]
                action = form.get("action", [""])[0]
                store = Store(cfg.db_path)
                try:
                    if action == "accept":
                        Engine(cfg, store).accept(current, [identity])
                        tab = "library"  # accepted paper visible at once
                    elif action in ("reject", "snooze"):
                        store.set_state(
                            identity,
                            "rejected" if action == "reject" else "snoozed")
                finally:
                    store.close()
            self.send_response(303)
            self.send_header("Location", _url(project=current.name, view=tab, sel=sel, msg=msg))
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/"
    print(f"paperFinder + GitRef läuft: {url} (Projekt {project.name!r}, "
          f"{len(cfg.projects)} Projekt(e))")
    for warning in cfg.warnings():
        print(f"WARNUNG: {warning}")
    if autostart:
        runner = runners[project.name]
        if runner.start():
            print("Autostart: Live-Poll gestartet — Inbox aktualisiert sich in der UI.")
        else:
            print("Autostart: " + (runner.snapshot()["summary"]
                                   or "Poll läuft bereits."))
    if open_browser:
        threading.Timer(0.4, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\npaperFinder gestoppt.")
    finally:
        server.server_close()

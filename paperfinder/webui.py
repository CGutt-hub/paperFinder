"""Local inbox UI in Cagatay's yellow-grey (#0f0f0f / #c9a227).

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


PAGE = """<!DOCTYPE html><html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>paperFinder — {project}</title><style>
body{{background:#0f0f0f;color:#d8d8d8;font-family:system-ui,sans-serif;
margin:2rem auto;max-width:56rem;padding:0 1rem}}
h1{{color:#c9a227}} .card{{background:#1a1a1a;border:1px solid #333;
border-left:3px solid #c9a227;border-radius:6px;padding:1rem;margin:1rem 0}}
.meta{{color:#999;font-size:.9em}} .badge{{color:#0f0f0f;background:#c9a227;
border-radius:3px;padding:.05rem .4rem;font-size:.8em}}
button{{background:#2a2a2a;color:#d8d8d8;border:1px solid #555;border-radius:4px;
padding:.5rem 1rem;cursor:pointer;min-height:2.6rem}}
button:hover{{border-color:#c9a227;color:#c9a227}}
a{{color:#c9a227}} #status{{background:#1a1a1a;border:1px solid #333;
border-radius:6px;padding:.8rem 1rem;margin:1rem 0;white-space:pre-wrap}}
</style></head><body>
<h1>paperFinder Inbox — {project}</h1>
<p class="meta">{count} pending · Library {library} ·
nur echte API-Treffer, keine Demo-Daten</p>
{warning}<div id="status">Autostart: Live-Poll wird vorbereitet …</div>
<form method="post" action="/poll"><button type="submit">Jetzt erneut pollen</button></form>
{cards}
<script>
let wasRunning = false;
async function tick() {{
  try {{
    const r = await fetch('/api/status'); const s = await r.json();
    const el = document.getElementById('status');
    if (s.state === 'running') {{
      wasRunning = true;
      el.textContent = 'Live-Poll läuft seit ' + s.started_at + ' …';
    }} else if (s.state === 'cooldown') {{
      el.textContent = s.summary || 'Autostart-Poll im Cooldown.';
    }} else if (s.state === 'done' || s.state === 'error') {{
      el.textContent = ((s.summary || '') +
        (s.error ? '\\nFehler: ' + s.error : '') +
        '\\nAbruf: ' + (s.finished_at || '')).trim();
      if (wasRunning) {{ wasRunning = false; location.reload(); return; }}
    }} else {{
      el.textContent = 'Bereit. Letzter Poll: ' + (s.finished_at || 'noch keiner');
    }}
  }} catch (e) {{}}
  setTimeout(tick, 2000);
}}
tick();
</script></body></html>"""


def _cards(items) -> str:
    if not items:
        return ("<p>Inbox leer. Der Autostart-Poll läuft bzw. ist gelaufen — "
                "siehe Status oben. Es werden keine Ersatzdaten gezeigt.</p>")
    out = []
    for identity, p in items:
        authors = html.escape(", ".join(p.authors[:3]))
        link = f'<a href="{html.escape(p.url)}">link</a>' if p.url else ""
        out.append(f"""<div class="card"><strong>{html.escape(p.title)}</strong>
<span class="badge">{quadrant(p)}</span>
<div class="meta">{authors} ({p.year or 'n.d.'}) · {html.escape(p.venue)}<br>
Relevanz {p.relevance:.2f} · Corroboration {p.corroboration:.1f} · Psi {p.psi:.2f}
· Thema {html.escape(p.topic)} · Quellen {html.escape(','.join(p.sources))}
· DOI {html.escape(p.doi or '-')} {link}</div>
<p>{html.escape(p.abstract[:400])}</p>
<form method="post" action="/decide">
<input type="hidden" name="id" value="{html.escape(identity)}">
<button name="action" value="accept">Accept → GitRef</button>
<button name="action" value="reject">Reject</button>
<button name="action" value="snooze">Snooze</button></form></div>""")
    return "\n".join(out)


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
    runner = make_runner(cfg, project)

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
            if self.path == "/api/status":
                self._send(200, json.dumps(runner.snapshot()).encode(),
                           "application/json")
                return
            store = Store(cfg.db_path)
            try:
                items = store.inbox(project.name, limit=50)
            finally:
                store.close()
            warning = "".join(
                f'<div id="status">⚠ {html.escape(w)}</div>'
                for w in cfg.warnings())
            body = PAGE.format(project=html.escape(project.name),
                               count=len(items),
                               library=html.escape(project.library),
                               warning=warning,
                               cards=_cards(items)).encode()
            self._send(200, body, "text/html; charset=utf-8")

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            form = urllib.parse.parse_qs(self.rfile.read(length).decode())
            if self.path == "/poll":
                runner.start(force=True)  # manual click always polls
            elif self.path == "/decide":
                identity = form.get("id", [""])[0]
                action = form.get("action", [""])[0]
                store = Store(cfg.db_path)
                try:
                    if action == "accept":
                        Engine(cfg, store).accept(project, [identity])
                    elif action in ("reject", "snooze"):
                        store.set_state(
                            identity,
                            "rejected" if action == "reject" else "snoozed")
                finally:
                    store.close()
            self.send_response(303)
            self.send_header("Location", "/")
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/"
    print(f"paperFinder läuft: {url} (Projekt {project.name!r})")
    for warning in cfg.warnings():
        print(f"WARNUNG: {warning}")
    if autostart:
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

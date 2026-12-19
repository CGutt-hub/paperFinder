"""Minimal local inbox UI in Cagatay's yellow-grey (#0f0f0f / #c9a227).

Localhost only. Shows real inbox papers from SQLite; an empty inbox is
shown as empty. Accept writes into the project's GitRef library.
"""
from __future__ import annotations

import html
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer

from .config import Config, Project
from .engine import Engine
from .scoring import quadrant
from .store import Store

PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<title>paperFinder — {project}</title><style>
body{{background:#0f0f0f;color:#d8d8d8;font-family:system-ui,sans-serif;
margin:2rem auto;max-width:56rem;padding:0 1rem}}
h1{{color:#c9a227}} .card{{background:#1a1a1a;border:1px solid #333;
border-left:3px solid #c9a227;border-radius:6px;padding:1rem;margin:1rem 0}}
.meta{{color:#999;font-size:.9em}} .badge{{color:#0f0f0f;background:#c9a227;
border-radius:3px;padding:.05rem .4rem;font-size:.8em}}
button{{background:#2a2a2a;color:#d8d8d8;border:1px solid #555;border-radius:4px;
padding:.35rem .9rem;cursor:pointer}} button:hover{{border-color:#c9a227;color:#c9a227}}
a{{color:#c9a227}}</style></head><body>
<h1>paperFinder inbox — {project}</h1><p class="meta">{count} pending ·
library {library} · real API hits only, no demo data</p>{cards}</body></html>"""


def _cards(items) -> str:
    if not items:
        return ("<p>Inbox empty. Run <code>paperfinder poll</code> to fetch "
                "real papers from the configured sources.</p>")
    out = []
    for identity, p in items:
        authors = html.escape(", ".join(p.authors[:3]))
        link = f'<a href="{html.escape(p.url)}">link</a>' if p.url else ""
        out.append(f"""<div class="card"><strong>{html.escape(p.title)}</strong>
<span class="badge">{quadrant(p)}</span>
<div class="meta">{authors} ({p.year or 'n.d.'}) · {html.escape(p.venue)}<br>
relevance {p.relevance:.2f} · corroboration {p.corroboration:.1f} · psi {p.psi:.2f}
· topic {html.escape(p.topic)} · sources {html.escape(','.join(p.sources))}
· doi {html.escape(p.doi or '-')} {link}</div>
<p>{html.escape(p.abstract[:400])}</p>
<form method="post" action="/decide">
<input type="hidden" name="id" value="{html.escape(identity)}">
<button name="action" value="accept">Accept → GitRef</button>
<button name="action" value="reject">Reject</button>
<button name="action" value="snooze">Snooze</button></form></div>""")
    return "\n".join(out)


def serve(cfg: Config, project: Project, port: int = 7343) -> None:
    store = Store(cfg.db_path)
    engine = Engine(cfg, store)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # quiet
            pass

        def do_GET(self):
            items = store.inbox(project.name, limit=50)
            body = PAGE.format(project=html.escape(project.name),
                               count=len(items), library=html.escape(project.library),
                               cards=_cards(items)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            form = urllib.parse.parse_qs(self.rfile.read(length).decode())
            identity = form.get("id", [""])[0]
            action = form.get("action", [""])[0]
            if action == "accept":
                engine.accept(project, [identity])
            elif action in ("reject", "snooze"):
                store.set_state(identity, "rejected" if action == "reject" else "snoozed")
            self.send_response(303)
            self.send_header("Location", "/")
            self.end_headers()

    print(f"paperFinder UI for project {project.name!r}: http://127.0.0.1:{port}/")
    HTTPServer(("127.0.0.1", port), Handler).serve_forever()

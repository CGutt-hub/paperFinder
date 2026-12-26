"""SQLite working memory: papers, inbox decisions, watermarks, run audit.

This is paperFinder's memory, NOT the library. The library stays GitRef.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .models import Paper

SCHEMA = """
CREATE TABLE IF NOT EXISTS papers (
    identity TEXT NOT NULL,
    project TEXT NOT NULL,
    topic TEXT NOT NULL,
    data TEXT NOT NULL,
    relevance REAL NOT NULL,
    corroboration REAL NOT NULL,
    psi REAL NOT NULL,
    state TEXT NOT NULL DEFAULT 'pending',
    first_seen TEXT NOT NULL,
    decided_at TEXT,
    snooze_until TEXT,
    PRIMARY KEY (identity, project)
);
CREATE TABLE IF NOT EXISTS watermarks (
    source TEXT NOT NULL, project TEXT NOT NULL, topic TEXT NOT NULL,
    last_success TEXT NOT NULL,
    PRIMARY KEY (source, project, topic)
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL, project TEXT NOT NULL,
    source TEXT NOT NULL, topic TEXT NOT NULL,
    status TEXT NOT NULL, hits INTEGER NOT NULL DEFAULT 0, error TEXT
);
"""

STATES = ("pending", "accepted", "rejected", "snoozed", "duplicate", "archived", "quarantine")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, db_path: Path):
        db_path.parent.mkdir(parents=True, exist_ok=True)
        # Autostart polls run in a background thread while the UI reads
        # from another; callers serialize access with their own lock.
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._migrate(db_path)
        self.conn.executescript(SCHEMA)

    def _migrate(self, db_path: Path) -> None:
        """Old schema keyed papers by identity alone, so the same paper
        in a second project merged into the first project's row and
        never appeared in the second inbox. Rebuild with the composite
        key, preserving every row."""
        cols = self.conn.execute("PRAGMA table_info(papers)").fetchall()
        if not cols:
            return
        pk = [c[1] for c in cols if c[5]]
        if pk == ["identity", "project"]:
            return
        self.conn.executescript("""
            ALTER TABLE papers RENAME TO papers_old;
            CREATE TABLE papers (
                identity TEXT NOT NULL, project TEXT NOT NULL,
                topic TEXT NOT NULL, data TEXT NOT NULL,
                relevance REAL NOT NULL, corroboration REAL NOT NULL,
                psi REAL NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
                first_seen TEXT NOT NULL, decided_at TEXT, snooze_until TEXT,
                PRIMARY KEY (identity, project));
            INSERT OR IGNORE INTO papers SELECT * FROM papers_old;
            DROP TABLE papers_old;
        """)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    # -- papers / inbox -------------------------------------------------
    def upsert(self, paper: Paper) -> str:
        """Insert or merge. Returns 'new', 'merged', or existing state if
        the paper was already decided (rejected stays rejected)."""
        row = self.conn.execute(
            "SELECT data, state FROM papers WHERE identity=? AND project=?",
            (paper.identity, paper.project)).fetchone()
        if row is None:
            self.conn.execute(
                "INSERT INTO papers VALUES (?,?,?,?,?,?,?,'pending',?,NULL,NULL)",
                (paper.identity, paper.project, paper.topic, json.dumps(paper.to_dict()),
                 paper.relevance, paper.corroboration, paper.psi, _now()))
            self.conn.commit()
            return "new"
        existing = Paper.from_dict(json.loads(row["data"]))
        existing.merge(paper)
        # keep the better relevance/topic assignment
        if paper.relevance > existing.relevance:
            existing.relevance, existing.topic = paper.relevance, paper.topic
        from .scoring import corroboration, psi
        from .screening import screen
        existing.corroboration = corroboration(existing)
        screen(existing)
        existing.psi = psi(existing.relevance, existing.corroboration,
                           existing.quality_score)
        self.conn.execute(
            "UPDATE papers SET data=?, relevance=?, corroboration=?, psi=? "
            "WHERE identity=? AND project=?",
            (json.dumps(existing.to_dict()), existing.relevance,
             existing.corroboration, existing.psi, paper.identity,
             paper.project))
        self.conn.commit()
        return row["state"] if row["state"] != "pending" else "merged"

    def inbox(self, project: str | None = None, state: str = "pending",
              limit: int = 50) -> list[tuple[str, Paper]]:
        q = "SELECT identity, data FROM papers WHERE state=?"
        args: list = [state]
        if state == "snoozed":
            q += " AND (snooze_until IS NULL OR snooze_until <= ?)"
            args.append(_now())
        if project:
            q += " AND project=?"
            args.append(project)
        q += " ORDER BY psi DESC LIMIT ?"
        args.append(limit)
        return [(r["identity"], Paper.from_dict(json.loads(r["data"])))
                for r in self.conn.execute(q, args)]

    def get(self, identity: str, project: str | None = None) -> Paper | None:
        if project is None:
            row = self.conn.execute(
                "SELECT data FROM papers WHERE identity=? LIMIT 1",
                (identity,)).fetchone()
        else:
            row = self.conn.execute(
                "SELECT data FROM papers WHERE identity=? AND project=?",
                (identity, project)).fetchone()
        return Paper.from_dict(json.loads(row["data"])) if row else None

    def set_state(self, identity: str, state: str, snooze_days: int = 14,
                  project: str | None = None) -> bool:
        if state not in STATES:
            raise ValueError(f"unknown state {state}")
        snooze_until = None
        if state == "snoozed":
            from datetime import timedelta
            snooze_until = (datetime.now(timezone.utc) + timedelta(days=snooze_days)) \
                .isoformat(timespec="seconds")
        if project is None:
            cur = self.conn.execute(
                "UPDATE papers SET state=?, decided_at=?, snooze_until=? "
                "WHERE identity=?", (state, _now(), snooze_until, identity))
        else:
            cur = self.conn.execute(
                "UPDATE papers SET state=?, decided_at=?, snooze_until=? "
                "WHERE identity=? AND project=?",
                (state, _now(), snooze_until, identity, project))
        self.conn.commit()
        return cur.rowcount > 0

    def counts(self, project: str | None = None) -> dict[str, int]:
        q = "SELECT state, COUNT(*) n FROM papers"
        args: list = []
        if project:
            q += " WHERE project=?"
            args.append(project)
        q += " GROUP BY state"
        return {r["state"]: r["n"] for r in self.conn.execute(q, args)}

    # -- watermarks / runs ----------------------------------------------
    def watermark(self, source: str, project: str, topic: str) -> str | None:
        row = self.conn.execute(
            "SELECT last_success FROM watermarks WHERE source=? AND project=? AND topic=?",
            (source, project, topic)).fetchone()
        return row["last_success"] if row else None

    def set_watermark(self, source: str, project: str, topic: str, when: str) -> None:
        self.conn.execute(
            "INSERT INTO watermarks VALUES (?,?,?,?) "
            "ON CONFLICT(source,project,topic) DO UPDATE SET last_success=excluded.last_success",
            (source, project, topic, when))
        self.conn.commit()

    def log_run(self, project: str, source: str, topic: str,
                status: str, hits: int = 0, error: str | None = None) -> None:
        self.conn.execute(
            "INSERT INTO runs (started_at, project, source, topic, status, hits, error) "
            "VALUES (?,?,?,?,?,?,?)",
            (_now(), project, source, topic, status, hits, error))
        self.conn.commit()

    def last_run_at(self, project: str) -> datetime | None:
        row = self.conn.execute(
            "SELECT MAX(started_at) AS ts FROM runs WHERE project=?",
            (project,)).fetchone()
        if not row or not row["ts"]:
            return None
        try:
            ts = datetime.fromisoformat(row["ts"])
        except ValueError:
            return None
        return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)

    def recent_runs(self, limit: int = 20) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,))]

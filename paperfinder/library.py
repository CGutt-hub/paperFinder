"""GitRef library browser logic: what is already in a project folder?

paperFinder does not just dedupe against the library — it shows the
existing stock. A project's GitRef library is a folder with
resources/.resources.bib (source of truth, GitRef format) plus the
actual resource files next to it. This module reads both, matches
files to entries, and annotates inbox papers that are already in the
library so duplicates are labelled, not hidden.

Read-only: writing stays in gitref.append_papers (atomic, backup,
re-parse validation, never auto-push). No seed/demo data: a missing
or empty library is reported as exactly that.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .gitref import bib_path, find_duplicate, parse_bib
from .models import Paper, normalize_doi

# Files in resources/ that are bookkeeping, not resources themselves.
_SKIP_NAMES = {".resources.bib", ".resources.bib.bak", ".resources.bib.tmp",
               "resources.md", ".gitkeep", ".DS_Store"}


@dataclass
class LibraryEntry:
    key: str
    type: str = "misc"
    title: str = ""
    author: str = ""
    year: str = ""
    journal: str = ""
    doi: str = ""
    url: str = ""
    abstract: str = ""
    keywords: list[str] = field(default_factory=list)
    note: str = ""
    eprint: str = ""
    files: list[str] = field(default_factory=list)  # names inside resources/

    @property
    def authors(self) -> list[str]:
        return [a.strip() for a in self.author.split(" and ") if a.strip()]

    @property
    def doi_url(self) -> str:
        return f"https://doi.org/{self.doi}" if self.doi else ""


@dataclass
class LibraryView:
    library: str
    bib_exists: bool
    entries: list[LibraryEntry] = field(default_factory=list)
    orphan_files: list[str] = field(default_factory=list)  # files w/o entry

    @property
    def years(self) -> list[str]:
        return sorted({e.year for e in self.entries if e.year}, reverse=True)

    @property
    def tags(self) -> list[str]:
        return sorted({t for e in self.entries for t in e.keywords})


def _entry_from_bib(raw: dict) -> LibraryEntry:
    return LibraryEntry(
        key=raw.get("key", ""), type=raw.get("type", "misc"),
        title=raw.get("title", ""), author=raw.get("author", ""),
        year=str(raw.get("year", "")), journal=raw.get("journal", ""),
        doi=normalize_doi(raw.get("doi", "")), url=raw.get("url", ""),
        abstract=raw.get("abstract", ""),
        keywords=[k.strip() for k in raw.get("keywords", "").split(",")
                  if k.strip()],
        note=raw.get("note", ""), eprint=raw.get("eprint", "").strip(),
    )


def _resource_files(resources_dir: Path) -> list[str]:
    if not resources_dir.is_dir():
        return []
    return sorted(p.name for p in resources_dir.iterdir()
                  if p.is_file() and p.name not in _SKIP_NAMES
                  and not p.name.startswith("."))


def _match_files(entries: list[LibraryEntry], files: list[str]) -> list[str]:
    """Attach files to entries by key-stem or DOI-in-filename.

    GitRef stores resource files in resources/; naming varies, so match
    conservatively: exact key as filename stem, key as prefix, or the
    DOI's suffix appearing in the filename. Unmatched files are
    returned as orphans — shown honestly, never silently dropped.
    """
    orphans = []
    for name in files:
        stem = Path(name).stem.lower()
        matched = None
        for entry in entries:
            key = entry.key.lower()
            doi_suffix = entry.doi.split("/")[-1].lower() if entry.doi else ""
            if stem == key or stem.startswith(key + "-") \
                    or stem.startswith(key + "_") \
                    or (doi_suffix and doi_suffix in name.lower()):
                matched = entry
                break
        if matched is not None:
            matched.files.append(name)
        else:
            orphans.append(name)
    return orphans


def scan_library(library: str | Path) -> LibraryView:
    """Fresh read of a project's GitRef library: entries + files."""
    root = Path(library).expanduser()
    path = bib_path(root)
    view = LibraryView(library=str(root), bib_exists=path.exists())
    if path.exists():
        view.entries = [_entry_from_bib(e)
                        for e in parse_bib(path.read_text(encoding="utf-8"))]
    view.orphan_files = _match_files(
        view.entries, _resource_files(root / "resources"))
    view.entries.sort(key=lambda e: (e.year, e.key), reverse=True)
    return view


def search_entries(entries: list[LibraryEntry], query: str = "",
                   year: str = "", tag: str = "") -> list[LibraryEntry]:
    """Filter by free text (title/author/journal/abstract/key), year, tag."""
    q = query.strip().lower()
    out = []
    for e in entries:
        if year and e.year != year:
            continue
        if tag and tag not in e.keywords:
            continue
        if q:
            haystack = " ".join([e.key, e.title, e.author, e.journal,
                                 e.abstract, e.doi,
                                 ", ".join(e.keywords)]).lower()
            if not all(word in haystack for word in q.split()):
                continue
        out.append(e)
    return out


def annotate_inbox(items: list[tuple[str, Paper]],
                   view: LibraryView) -> list[tuple[str, Paper, str]]:
    """(identity, paper, library_key) — library_key '' if not present.

    Inbox papers already in the library are labelled with the existing
    GitRef key instead of being hidden, so Cagatay sees *why* a paper
    needs no decision.
    """
    raw = [{"key": e.key, "title": e.title, "doi": e.doi,
            "eprint": e.eprint, "author": e.author} for e in view.entries]
    out = []
    for identity, paper in items:
        dup = find_duplicate(raw, paper)
        out.append((identity, paper, dup["key"] if dup else ""))
    return out


def safe_resource_path(library: str | Path, name: str) -> Path | None:
    """Resolve a resources/ file for opening; None on traversal/missing."""
    if not name or "/" in name or "\\" in name or name.startswith("."):
        return None
    path = Path(library).expanduser() / "resources" / name
    return path if path.is_file() else None


# -- metadata editor writeback -------------------------------------------
EDITABLE_FIELDS = ("title", "author", "year", "journal", "doi", "url",
                   "keywords", "abstract", "note")


def _render_entry(entry_type: str, key: str, fields: dict) -> str:
    lines = [f"@{entry_type}{{{key},"]
    for name, value in fields.items():
        if value not in ("", None):
            clean = str(value).replace("{", "(").replace("}", ")").strip()
            lines.append(f"  {name} = {{{clean}}},")
    lines.append("}")
    return "\n".join(lines)


def entry_fingerprint(raw: dict) -> str:
    """Hash of an entry's current fields; the editor form carries it so
    a save can detect external changes (terminal/editor/git pull)
    instead of silently overwriting them."""
    import hashlib
    import json
    keys = ("key", "type") + EDITABLE_FIELDS + ("eprint",)
    payload = json.dumps({k: raw.get(k, "") for k in keys},
                         sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def update_entry(library: str | Path, key: str,
                 updates: dict, expected: str = "") -> LibraryEntry:
    """Edit one entry's metadata and write it back safely.

    Only EDITABLE_FIELDS may change; unknown fields of the entry are
    preserved. Backup + atomic write + re-parse validation (same
    contract as gitref.append_papers); never pushes anywhere.
    Raises KeyError for an unknown key, ValueError for bad input.
    """
    import shutil
    from .gitref import GitRefError
    path = bib_path(library)
    if not path.exists():
        raise KeyError(f"no library at {path}")
    text = path.read_text(encoding="utf-8")
    entries = parse_bib(text)
    target = next((e for e in entries if e["key"] == key), None)
    if target is None:
        raise KeyError(f"unknown entry {key!r}")
    if expected and entry_fingerprint(target) != expected:
        raise ValueError(
            "Eintrag wurde extern geändert (Terminal/Editor/git pull) — "
            "bitte neu laden, damit nichts überschrieben wird.")
    for name, value in updates.items():
        if name not in EDITABLE_FIELDS:
            raise ValueError(f"field {name!r} is not editable")
        if name == "doi":
            value = normalize_doi(str(value))
        if name == "year" and str(value).strip() \
                and not str(value).strip().isdigit():
            raise ValueError("year must be a number")
        target[name] = str(value).strip()
    blocks = []
    for e in entries:
        fields = {k: v for k, v in e.items() if k not in ("key", "type")}
        blocks.append(_render_entry(e.get("type", "misc"), e["key"], fields))
    new_text = "\n\n".join(blocks) + "\n"
    reparsed = parse_bib(new_text)
    if len(reparsed) != len(entries) or \
            not any(e["key"] == key for e in reparsed):
        raise GitRefError("re-parse validation failed; library untouched")
    shutil.copy2(path, path.with_suffix(".bib.bak"))
    tmp = path.with_suffix(".bib.tmp")
    tmp.write_text(new_text, encoding="utf-8")
    tmp.replace(path)
    return _entry_from_bib(next(e for e in reparsed if e["key"] == key))


# -- PDF investigator: stdlib text extraction -----------------------------
def pdf_text(path: str | Path, max_chars: int = 200_000) -> str:
    """Best-effort PDF text with the standard library only.

    Decompresses FlateDecode streams and collects Tj/TJ text-showing
    strings. Works for many born-digital PDFs; scanned/image PDFs and
    exotic encodings yield little or nothing — callers must say so
    honestly instead of pretending full-text coverage.
    """
    import re
    import zlib
    data = Path(path).read_bytes()
    chunks: list[str] = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        raw = m.group(1).strip(b"\r\n")
        try:
            content = zlib.decompress(raw)
        except zlib.error:
            continue
        for tm in re.finditer(rb"\((?:\\.|[^\\()])*\)\s*Tj", content):
            chunks.append(_pdf_unescape(tm.group(0)))
        for tm in re.finditer(rb"\[(.*?)\]\s*TJ", content, re.S):
            parts = re.findall(rb"\((?:\\.|[^\\()])*\)", tm.group(1))
            chunks.append("".join(_pdf_unescape(p) for p in parts))
        if sum(len(c) for c in chunks) > max_chars:
            break
    return " ".join(c for c in chunks if c).strip()[:max_chars]


def _pdf_unescape(token: bytes) -> str:
    inner = token[token.index(b"(") + 1:token.rindex(b")")]
    inner = inner.replace(b"\\(", b"(").replace(b"\\)", b")") \
                 .replace(b"\\\\", b"\\").replace(b"\\n", b" ") \
                 .replace(b"\\r", b" ")
    return inner.decode("latin-1", errors="ignore")

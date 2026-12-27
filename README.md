# paperFinder

<img src="assets/icon.svg" alt="icon" width="96" height="96">

Version 1.1.0 (2026-12-26 optimization round: screening false-positive fixes, echo-safe signal merge, PubMed identity fix, per-project inbox, APK quality/quarantine parity — see `docs/evolution-log.md`).

Continuously finds topic-relevant papers across public academic APIs and
feeds them — through a review inbox, never unfiltered — into
[GitRef](https://github.com/CGutt-hub/GitRef) libraries.
BibTeX keys are lastname+year with the surname taken correctly from
comma-form authors (`Barrett, Lisa` → `barrett2024`) and transliterated
(`Müller` → `mueller2024`); GitRef's own key maker is naive here, the
scheme is the same, the lastname is the actual one.

The engine is distillwire's sibling: polling with watermarks, provenance
for every hit, and **Salience ≠ Corroboration**. Relevance (topic fit)
and corroboration (independent registry confirmation) are separate
axes; index echoes — the same work listed by OpenAlex, Crossref and
Semantic Scholar — are merged and never counted as independent
evidence. Psi (Power Level) gates relevance by corroboration, so a
loud but unconfirmed hit stays visible but damped.

**Real data only.** There is no fallback, seed, or demo mode. If a
source is down or rate-limited, the run reports it as degraded and its
watermark stays put; an empty inbox is shown as empty; if every source
fails, the run fails loudly instead of inventing papers.

## Surfaces: one program, three doors

paperFinder is a downloadable program; everything else mirrors it.

| Surface | What it is | GitRef write |
|---|---|---|
| **Desktop program** (this repo) | Nuitka onefile executable (Linux built, Windows via `build_windows.bat`) or `pip install .`; double-click = autostart | writes accepted papers directly into the project's GitRef library |
| **Android APK** (`android/`) | same engine on the phone (Chaquopy + WebView), autostart poll on open, review inbox | no local GitRef folder on the phone — BibTeX export is the bridge |
| **Space mirror** | quick test surface on the phone, same logic, daily poll | export only, like the APK |

The Space exists so the program can be tried in seconds; the repo
program is the product. All surfaces share the same rule: real live
data or an honest error — never seed/fallback/demo papers.

## Autostart

Opening means running. Starting the program without arguments (or
`paperfinder serve`) immediately starts a live poll in the background
and opens the local web UI in your browser; the inbox and the source
status update visibly when the poll lands, degraded sources (e.g.
HTTP 429) are shown with their real error and fetch time. A second
click never double-polls, and the autostart cooldown (default 6 h)
prevents a poll storm when reopening the program repeatedly.
`--no-open` / `--no-autostart` opt out.

## Install

Python ≥ 3.11, standard library only — no dependencies, no API keys
required. Or build the executable:

```bash
./build_linux.sh      # -> dist/paperfinder (Nuitka onefile, with icon)
build_windows.bat     # -> dist\paperfinder.exe (run on Windows;
                      #    Nuitka does not cross-compile from Linux)
```

Android APK: built from `android/` (Chaquopy packages the exact
`paperfinder/` engine — no mobile fork), debug-signed for sideloading,
arm64-v8a, minSdk 26. Opening the app autostarts a live poll; the
review inbox (accept/reject/snooze, quality tier + reasons and the
quarantine list visible and decidable) works on-device and accepted
papers collect in an on-device export library in GitRef's BibTeX
format — the BibTeX export is the bridge, because the phone has no
local GitRef folder. Status, honestly: APK built and manifest-checked
(2026-12-19), device test on a real phone still pending.

```bash
cd android && ./build_apk.sh   # needs JDK 17, Android SDK 35, Gradle 8.9, Python 3.12
# -> app/build/outputs/apk/debug/app-debug.apk
```

```bash
pip install .            # or: pip install git+https://github.com/CGutt-hub/paperFinder.git
cp paperfinder.toml.example paperfinder.toml   # then edit
```

**Set `contact_email` in the config** (or `PAPERFINDER_CONTACT_EMAIL`):
it puts OpenAlex/Crossref/PubMed/Europe PMC requests into their polite
pools. Without it, requests count against the shared per-IP budget of
everyone on your network — that is exactly how HTTP 429
("Insufficient budget … no API key") happens at OpenAlex. paperFinder
warns visibly when `contact_email` is missing, and a placeholder like
`you@example.org` is treated as unset, never sent as a fake mailto.
The email is only sent as `mailto` parameter / User-Agent contact to
the APIs themselves.

Optional free API keys raise the limits further — via environment
(recommended) or an `[api_keys]` config table, never commit keys to a
repo: `OPENALEX_API_KEY`, `SEMANTIC_SCHOLAR_API_KEY`, `NCBI_API_KEY`.
Keys are never logged or shown in error messages.

## Configure

One **project** = one GitRef library folder + its own topics, tags and
thresholds (see `paperfinder.toml.example`). Defaults cover embodied /
constructed emotions, consciousness, physiological synchrony, BCI/HMI
and open science — edit freely, nothing is hard-wired.

Accepted papers are appended to `<library>/resources/.resources.bib`
in GitRef's exact BibTeX format (tags as `keywords`, arXiv id as
`eprint`, provenance in the `note` field), with backup, atomic write
and re-parse validation. paperFinder never commits or pushes; syncing
stays `gitref sync`, your decision.

## Use

```bash
paperfinder doctor     # live-check all sources with a real probe query
paperfinder poll       # fetch new papers into the inbox (cron-friendly)
paperfinder inbox      # pending papers, sorted by Psi
paperfinder review     # accept / reject / snooze, one card per paper
paperfinder accept doi:10.xxxx/yyyy   # straight into the GitRef library
paperfinder reject doi:10.xxxx/yyyy   # never resurfaces
paperfinder library [query] [--year Y] [--tag T]  # browse existing GitRef stock
paperfinder status     # inbox counts, recent runs, source errors
paperfinder search "neural-autonomic synchrony"   # one-off live search
paperfinder            # autostart: live poll + web UI opens in browser
paperfinder serve      # same, explicit (yellow-grey, 127.0.0.1:7343)
```

Continuous operation is a cron/systemd timer calling `paperfinder
poll` (daily is plenty; papers are not news). Each source × topic has
a watermark in SQLite (`~/.local/share/paperfinder/`), with a 7-day
overlap re-scan that dedupe absorbs. Rejected papers stay rejected;
papers already in the GitRef library are closed as duplicates. If a
source × topic hits `limit_per_query`, the poll report says TRUNCATED
instead of implying the window was fully fetched.

Auto-accept is opt-in per project (`auto_accept = true`): only papers
with relevance ≥ 0.85, corroboration ≥ 2 **and** quality tier
*vertrauenswürdig* go straight into GitRef, and they are always listed
in the poll report. Likely slop is never auto-accepted.

## Architecture principle: UI is an add-on, the folder is the core

GitRef works fully from the terminal and by simply navigating folders —
that stays true with paperFinder. The Zotero-style interface is an
optional simplification/add-on layer on top, never the new core:

- Files stay plain and human-readable in `resources/`;
  `resources/.resources.bib` remains the single source of truth.
- No hidden database is required for the library (SQLite is only
  paperFinder's inbox/watermark working memory, deletable anytime).
- No lock-in, no UI-only metadata: everything the UI writes lands as
  normal BibTeX/files in the folder and stays usable without the UI.
- External changes (terminal, editor, `git pull`) are picked up on
  reload — the stock is re-read fresh on every view — and the metadata
  editor refuses to overwrite an entry that changed externally since
  the form was loaded, instead of silently clobbering it.

## Shared GitRef surface (Zotero-style)

`paperfinder` (autostart) opens one shared interface for paperFinder
and GitRef, three columns like Zotero/Mendeley:

- **Left:** projects (one per GitRef library folder), collections
  (✨ Neu/Inbox, 📚 Library), tags and years from the existing stock.
- **Middle:** paper list. New inbox hits are labelled `neu`, papers
  already in the library are labelled `bereits in Library: <key>`
  instead of being hidden. Search covers metadata and — best effort
  with the standard library — extracted PDF text (born-digital PDFs;
  scanned/image PDFs honestly yield no full text and say so).
- **Right:** PDF investigator (embedded viewer for PDFs in
  `resources/`) plus a metadata editor (title, authors, year, DOI,
  tags/keywords, notes). Saving writes back into
  `resources/.resources.bib` with backup, atomic write and re-parse
  validation, preserving unknown fields and GitRef format. Never
  auto-push; sync stays `gitref sync`.

The stock is re-read fresh on every view, so accepting a paper makes
it appear in the Library immediately. Files in `resources/` without a
BibTeX entry are shown as orphans, not dropped. On narrow screens the
layout collapses to one column. The Space mirror offers the same
library view via `.resources.bib` import (upload/paste) with
BibTeX export as the bridge — it cannot see your local folder, and
says so. An empty library is an honest empty state, never demo data.


## Sources

| Source | Role | Key |
|---|---|---|
| OpenAlex | broadest coverage, concepts, OA status | none (mailto = polite pool) |
| Crossref | DOI registry, publisher metadata | none (mailto = polite pool) |
| Semantic Scholar | abstracts, TLDR, citation counts | optional |
| arXiv | preprints, early warning | none |
| PubMed | biomedical/neuro, MeSH keywords | optional |
| Europe PMC | biomedical + bioRxiv/medRxiv preprints | none |
| DOAJ | curated OA journals, peer-review criteria checked | none |
| CORE | broad OA full-text aggregator (echo-prone) | none |
| Zenodo | repository records, self-archiving possible | none |
| PsyArXiv (OSF) | psychology preprints, no peer review | none |
| bioRxiv / medRxiv | biology/medicine preprints, no peer review | none |

Each source carries a documented trust profile (curated / peer-reviewed /
preprint / aggregator) in `paperfinder/screening.py`; aggregators count
less for corroboration because their echoes are not independent evidence.

All requests are polite: identifying User-Agent, size limits, timeouts,
per-source error isolation, and rate-limit hygiene so HTTP 429 should
not occur in normal operation:

- per-source request pacing (arXiv 3 s, Semantic Scholar ~1.1 s,
  PubMed 0.4 s, others well under their polite-pool rates),
- exponential backoff with jitter honoring `Retry-After`; a 429 is
  only reported as degraded after retries are exhausted — a successful
  retry is just a slow success, and the message is plain language with
  a fix hint, not raw API JSON,
- circuit breaker: a source that still 429s is skipped for the
  remaining topics of that poll instead of being hammered per topic,
- autostart cooldown (`autostart_cooldown_minutes`, default 360):
  reopening the program shortly after a poll does not poll again; the
  UI says "zuletzt geprüft vor X Min" and a manual click always runs,
- ETag/Last-Modified revalidation within a run.

If a source is degraded anyway, its watermark stays put and the next
run retries — no data is invented to fill the gap.

## Scoring, honestly

- **Relevance** — BM25-flavoured term match against the topic profile,
  field-weighted (title ×3, keywords ×2, abstract ×1). No abstract
  means a lower score: thin evidence is shown as thin.
- **Corroboration** — weighted count of independent registries
  confirming the record (Crossref/PubMed 1.0, arXiv/Europe PMC 0.8,
  OpenAlex/Semantic Scholar 0.5 because they ingest overlapping
  feeds), with pairwise echo discounts where one index ingests another
  (Europe PMC after PubMed/bioRxiv/medRxiv counts 0.3, Semantic
  Scholar/OpenAlex after arXiv 0.25). This confirms existence and
  metadata, **not** the paper's claims. Two papers on a topic are
  thematic convergence, not replication.
- **Psi** — relevance gated by corroboration *and* quality; the inbox
  sorts by it and labels quadrants (`read-first`, `fresh-unconfirmed`, …).

## Trust / slop screening

Every paper is pre-screened by an explainable heuristic — no black box.
Criteria include peer-review/venue status, DOAJ/PubMed indexing,
Crossref registration, retraction/correction signals (Crossref
`updated-by`/`update-to`, OpenAlex `is_retracted`, retraction-notice
title patterns — a paper *about* retractions or socially withdrawn
children is legitimate research and never hard-quarantined by
substring), citations, author/institution
plausibility, abstract substance, methods/transparency signals
(preregistration, data/code links), hype language and predatory-venue
signals. The result is a tier — **vertrauenswürdig** (trusted),
**prüfen** (check) or **wahrscheinlich Slop** (likely slop) — with the
reason for every criterion visible in the inbox, the GitRef surface,
`paperfinder digest` and the BibTeX `note`/`keywords` of accepted
papers. Likely slop is **quarantined and labelled, never silently
deleted and never auto-accepted**; the human decides. Quarantine
follows the current screening in both directions on re-poll (a
retraction signal arriving via a later echo quarantines a pending
paper; a paper that now screens clean returns to pending; decided
papers never move). Preprints are labelled as preprints, not
punished as slop, and enter GitRef as `@misc` + `howpublished`, never
as `@article` with a preprint server as journal. Existing GitRef stock can
be screened with `paperfinder library --screen`, including retraction
warnings. Screening is a heuristic for triage, **not a truth verdict**:
it cannot see methods quality, data integrity or field-internal
reputation, and a trusted tier still needs reading.

## Limits

This does not find "all papers in the world". Coverage is what the twelve
APIs index: humanities/social-science and non-English literature are
underrepresented, abstracts are often missing, indexing lags by days,
and quality/retraction status is only partly visible to APIs. Relevance
means "title/abstract fits the topic", not "the paper is good" — the
review inbox exists precisely for that judgment.

## Legacy modules

`paper_finder.py`, `paper_sources.py`, `ai_search.py`,
`zotero_client.py`, `configure.py` are the original one-off search CLI
(Semantic Scholar + arXiv, optional OpenAI embeddings, Zotero export).
They still work with their `requirements.txt`; the `paperfinder/`
package is the continuous, GitRef-feeding engine and needs none of
those dependencies.

## Design

Matte-black gothic theme (Dark Souls-inspired, modernised yellow-grey):
pointed-arch motif, serif display headings (Georgia, with serif fallback),
small corner radii (2-6 px). Shared design tokens:

| Token | Value | Role |
| --- | --- | --- |
| `--bg` | `#0a0a0c` | page / app background |
| `--surface` | `#16161a` | panels, cards, inputs inset on surface |
| `--border` | `#2b2b31` | borders, raised / hover surfaces |
| `--text` | `#e9e3d3` | primary text |
| `--muted` | `#a39c8c` | secondary text |
| `--gold` | `#c9a227` | primary accent |
| `--copper` | `#b87333` | secondary accent / hover |
| `--silver` | `#c7c9d1` | tertiary accent / highlighted values |

Functional status colours (verdict red/yellow/green, trust badges) are
kept distinct from the decorative palette so their meaning stays intact.
The icon source is `assets/icon.svg` (matte black / gold, pointed arch);
binary icons (PNG/ICO, APK launcher mipmaps) are regenerated from it at
build time and are not committed via snapshot push, so a desktop/APK
icon rebuild is still required to ship the new icon in binaries.

## License

MIT License — see [LICENSE](LICENSE).

## Development

```bash
python -m unittest discover tests   # fixtures live only in tests/
```

Design history: `docs/evolution-log.md` (three variants, rubric,
crossover) with full variant documents in `docs/variants/`.

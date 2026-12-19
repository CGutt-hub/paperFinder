# paperFinder

Continuously finds topic-relevant papers across public academic APIs and
feeds them — through a review inbox, never unfiltered — into
[GitRef](https://github.com/CGutt-hub/GitRef) libraries.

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
| **Android APK** | planned: same engine on the phone, autostart poll on open | no local GitRef folder on the phone — BibTeX export is the bridge |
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

Android APK: not yet in this repo — the Space mirror covers phone
testing until the APK lands; nothing here claims a phone run that did
not happen.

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
paperfinder status     # inbox counts, recent runs, source errors
paperfinder search "neural-autonomic synchrony"   # one-off live search
paperfinder            # autostart: live poll + web UI opens in browser
paperfinder serve      # same, explicit (yellow-grey, 127.0.0.1:7343)
```

Continuous operation is a cron/systemd timer calling `paperfinder
poll` (daily is plenty; papers are not news). Each source × topic has
a watermark in SQLite (`~/.local/share/paperfinder/`), with a 7-day
overlap re-scan that dedupe absorbs. Rejected papers stay rejected;
papers already in the GitRef library are closed as duplicates.

Auto-accept is opt-in per project (`auto_accept = true`): only papers
with relevance ≥ 0.85 **and** corroboration ≥ 2 go straight into
GitRef, and they are always listed in the poll report.

## Sources

| Source | Role | Key |
|---|---|---|
| OpenAlex | broadest coverage, concepts, OA status | none (mailto = polite pool) |
| Crossref | DOI registry, publisher metadata | none (mailto = polite pool) |
| Semantic Scholar | abstracts, TLDR, citation counts | optional |
| arXiv | preprints, early warning | none |
| PubMed | biomedical/neuro, MeSH keywords | optional |
| Europe PMC | biomedical + bioRxiv/medRxiv preprints | none |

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
  feeds). This confirms existence and metadata, **not** the paper's
  claims. Two papers on a topic are thematic convergence, not
  replication.
- **Psi** — relevance gated by corroboration; the inbox sorts by it
  and labels quadrants (`read-first`, `fresh-unconfirmed`, …).

## Limits

This does not find "all papers in the world". Coverage is what the six
APIs index: humanities/social-science and non-English literature are
underrepresented, abstracts are often missing, indexing lags by days,
and quality/retraction status is mostly invisible to APIs. Relevance
means "title/abstract fits the topic", not "the paper is good" — the
review inbox exists precisely for that judgment.

## Legacy modules

`paper_finder.py`, `paper_sources.py`, `ai_search.py`,
`zotero_client.py`, `configure.py` are the original one-off search CLI
(Semantic Scholar + arXiv, optional OpenAI embeddings, Zotero export).
They still work with their `requirements.txt`; the `paperfinder/`
package is the continuous, GitRef-feeding engine and needs none of
those dependencies.

## Development

```bash
python -m unittest discover tests   # fixtures live only in tests/
```

Design history: `docs/evolution-log.md` (three variants, rubric,
crossover) with full variant documents in `docs/variants/`.

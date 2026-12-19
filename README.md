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

## Install

Python ≥ 3.11, standard library only — no dependencies, no API keys
required.

```bash
pip install .            # or: pip install git+https://github.com/CGutt-hub/paperFinder.git
cp paperfinder.toml.example paperfinder.toml   # then edit
```

Set `contact_email` in the config: it puts OpenAlex/Crossref/PubMed
requests into their polite pools. Optional keys via environment
(`SEMANTIC_SCHOLAR_API_KEY`, `NCBI_API_KEY`) raise rate limits but are
never required.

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
paperfinder serve      # local web UI (yellow-grey) on 127.0.0.1:7343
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
backoff honoring `Retry-After`, per-source error isolation.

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

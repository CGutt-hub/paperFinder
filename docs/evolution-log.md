# Evolution log — paperFinder redesign (2026-12-19)

Three design variants were generated in parallel with different
strategies, scored against an explicit rubric, and crossed over.
Full variant documents are archived in `docs/variants/`.

## Variants

- **A — distillwire engine, directly adapted**
  (`variants/A-distillwire-engine.md`): source registry, polling,
  clustering, Salience ≠ Corroboration, Psi, ≥2-origins gating,
  SQLite shadow log. Key insight: paper "echo" splits into index echo
  (dedupe, corroboration contribution exactly 0), version echo
  (preprint → published, weight 0.25), derivative echo (review/comment).
  Honest break points: paper tempo makes real-time Psi theatre;
  corroboration measures thematic convergence, not truth.
- **B — API-first** (`variants/B-api-first.md`): six public APIs with
  distinct roles, per-(source × query) watermarks with 7-day overlap,
  BM25 relevance in stdlib (no OpenAI/numpy/sklearn), dedupe cascade,
  degraded-run reporting, honest coverage limits.
- **C — GitRef-centric inbox** (`variants/C-gitref-inbox.md`):
  "supplier with a lock gate" — project = GitRef library + topics,
  review queue with pending/accepted/rejected/snoozed/duplicate,
  auto-accept only at corroboration ≥ 2 AND relevance ≥ 0.85,
  anti-pileup rules, BibTeX writer in exact GitRef format with
  provenance in the `note` field, commit locally, never push unasked.

## Rubric scores (1–5, higher better)

| Criterion | A distillwire | B API-first | C GitRef-inbox |
|---|---|---|---|
| Relevance quality | 3 | 5 | 3 |
| Source coverage / legality | 4 | 5 | 3 |
| Dedupe / echo handling | 5 | 4 | 4 |
| GitRef integration | 3 | 3 | 5 |
| Production readiness | 4 | 5 | 4 |
| Token / complexity cost | 3 | 4 | 4 |

## Crossover (what shipped)

B's engine (adapters, watermarks, BM25, stdlib-only) +
A's semantics (echo taxonomy, index echoes never count as independent
evidence, Psi gating, provenance/shadow logging, degraded reporting) +
C's lock gate (project model, inbox states, anti-pileup via thresholds,
exact GitRef BibTeX writer with atomic write/backup/re-parse,
provenance note, never auto-push).

Deliberately not shipped: topic clustering of papers into "waves"
(A) — token cosine separates "constructed" vs "basic emotion" poorly,
exactly the core debate; citation expansion (B) — Matthew effect,
deferred; PDF auto-download (C) — bloats GitRef sync, GitRef's own
`add` already does it; OpenAI embeddings / Zotero from the legacy code
remain available in the old modules but are not the core path.

## Hard rule

No fallback/seed/demo data in the product path. A failed source is
reported as degraded with its watermark unchanged; an empty inbox is
shown as empty; if all sources fail, the run fails loudly. Fixtures
exist only inside `tests/`.

## Optimization round 2026-12-26 (v1.1.0)

Curriculum first: rubric + failure patterns (data-faking, fake-done,
mobile=zoom, substring heuristics, signal loss on merge, author-format
assumptions, version drift), then a reduced verifiable warm-up probe
(15 labelled screening/dedupe/key/relevance/corroboration cases).
Ist-Code scored 4/15; after the crossed production round the probe
scores 15/15 and the test suite grew 38 → 50 tests, all green.
Fixtures stayed internal; no product data was faked.

Four strategies scored against the rubric and crossed:
A correctness/screening sharpness (retraction-notice patterns instead
of substrings — "withdrawn children" no longer hard-quarantines;
hype word boundaries — "secretion" is not "secret"; boolean signal
OR-merge so retracted=True survives echoes; dedupe never fuzzy-merges
conflicting DOIs; pairwise echo discounts in corroboration;
hyphen/plural/unicode relevance tokenization; quarantine follows
re-screening in both directions).
B data path (PubMed parsing scoped — DOI was a cited reference's DOI;
Crossref `updated-by`; OpenAlex best_oa_location PDF; Semantic Scholar
tldr/isOpenAccess; PsyArXiv authors via OSF embed; Zenodo/DOAJ/CORE
date filters; CLI search ranks the deduped list; TRUNCATED honesty).
C GitRef/identity (surname+year keys from comma/umlaut authors,
preprint @misc+howpublished, store key (identity, project) with
migration so a paper can live in two project inboxes).
D instrument parity (APK shows quality tier/reasons + quarantine;
version 1.1.0 consistent across pyproject/__init__/User-Agent/build/
APK; README claims re-audited against the live state).

Non-winners archived with reasons: LaTeX escaping (GitRef does not
escape; entries would display \& in GitRef), watermark freeze on
truncation (repeats the same head forever), Porter stemming
(collision risk), new sources (sharpness before breadth).
Open, honestly: contact email for polite pools (never invented),
device test, Space (TypeScript port) parity for the screening fixes,
Windows EXE (Windows only), license choice, GitHub release upload
(connector cannot upload binary assets).

# paperFinder — Variante B: API-first

## Leitidee
Kein eigenes Crawling, keine Fake-Daten: sechs offene, stabile APIs als
Origin-Channels, normalisiert auf ein Paper-Schema, in SQLite persistiert.
Salience (Relevanz für Cagatay) und Corroboration (unabhängige Bestätigung
von Existenz/Metadaten) bleiben getrennte Achsen — wie bei distillwire.
Nur Stdlib im Kern (urllib, sqlite3, tomllib); numpy/sklearn/OpenAI raus,
Embeddings und Zotero nur als optionale Extras.

## Quellen: welche API wofür
| Quelle | Rolle / Abdeckung | Frische | Limits & Zugang |
|---|---|---|---|
| OpenAlex | Breiteste Abdeckung, Concepts/Topics, Zitationsgraph, OA-Status | tagesaktuell | kein Key; `mailto` → Polite Pool, ~10 req/s |
| Semantic Scholar | TLDR, Embeddings (SPECTER), Citation-Intent, Venue-Daten | Tage Verzug möglich | Key optional, aber empfohlen (sonst stark gedrosselt, geteiltes Kontingent) |
| Crossref | DOI-Registry, Publisher-Metadaten, Funding/Lizenzen | nahezu Echtzeit (Index-Date) | kein Key; `mailto` → Polite Pool, höfliches Rate-Limit aus Headern lesen |
| arXiv | Preprints CS/Neuro/Physik, Volltext-Links | täglich (Ankündigungszyklus) | kein Key; max. 1 Verbindung, ≥3 s Pause, aussagekräftiger User-Agent |
| PubMed (E-Utilities) | Biomedizin/Neuro, MeSH-Terme, PMID | täglich | 3 req/s ohne, 10 req/s mit kostenlosem Key; `tool`+`email` angeben |
| Europe PMC | Biomedizin + Preprints (bioRxiv/medRxiv), Volltexte OA | täglich | kein Key; faire Nutzung, Cursor-Pagination |

Alle Requests: `User-Agent: paperFinder/<ver> (mailto:...)`, Timeouts,
exponentielles Backoff mit Jitter, `Retry-After` respektieren. Limits sind
Config-Werte, keine Konstanten im Code (Anbieter ändern sie).

## Themen & Query-Strategie
Editierbare `topics.toml`; Defaults: embodied/constructed emotions,
consciousness, physiological synchrony, BCI/HMI, open science.
Pro Thema vier Query-Arten, jede als eigener Origin-Channel registriert:
1. **Keyword-Queries** mit Synonymen/Ausschlüssen (z. B. `"constructed emotion" OR "embodied emotion" -robotics`), je Quelle in deren Syntax übersetzt (PubMed: MeSH + `[tiab]`, arXiv: `cat:q-bio.NC AND abs:...`, OpenAlex: `search` + Filter).
2. **Concept-/Topic-IDs** (OpenAlex Topics, MeSH-Bäume) — fängt Paper ohne die exakten Keywords, aber mit Drift-Risiko; daher niedrigeres Startgewicht.
3. **Watchlists**: Venues (ISSN/OpenAlex Source-ID), Autor:innen (ORCID/OpenAlex Author-ID), arXiv-Kategorien (`q-bio.NC`, `cs.HC`, `cs.AI` gefiltert).
4. **Zitations-Expansion**: von kuratierten Seed-Papern (GitRef-Bestand) 1 Hop vorwärts/rückwärts via OpenAlex/S2, gedeckelt (Top-N nach Zitationsgeschwindigkeit), sonst explodiert der Graph.

## Inkrementelles Polling
Pro (Quelle × Query) ein Watermark `last_success_at` in SQLite; Polling
per Cron/systemd-Timer oder `paperfinder poll`. Datumsfilter je API:
OpenAlex `from_updated_date`, Crossref `from-index-date`, arXiv
`submittedDate:[... TO ...]`, PubMed `edat`, Europe PMC `CREATION_DATE`,
S2 `publicationDateOrYear` + lokale Filterung. Immer 7 Tage Overlap
(Indexierungsverzug), Dedupe fängt Wiederholungen. Watermark rückt nur
bei vollständigem Erfolg der Query vor — nie bei Teilfehlern.

## Normalisierung & Dedupe
Gemeinsames Schema: `id, doi, arxiv_id, pmid, title, authors[], year,
venue, type (preprint/article/review/...), abstract, keywords[], oa_url,
cited_by_count, first_seen, sources[] (Provenienz je Feld)`.
Dedupe-Kaskade: DOI (normalisiert, lowercase) → arXiv-ID → PMID →
Fuzzy-Titel (normalisierte Token-Menge, Jaccard ≥ 0,92) nur mit Guard
(gleiches Jahr ±1 und gleicher Erstautor-Nachname). Preprint und
publizierte Version werden als ein Work-Cluster verknüpft, nicht
doppelt gezählt. Feld-Merge nach Quellenpriorität (Crossref für
Bibliografie, PubMed für MeSH, S2 für TLDR), Konflikte bleiben sichtbar.

## Relevanz-Scoring ohne OpenAI-Zwang
BM25 in reiner Stdlib (~80 Zeilen): Themenprofil = Pseudo-Dokument aus
Keywords/Synonymen/Seed-Titeln; IDF aus dem lokalen Korpus (wächst mit).
Feldgewichte: Titel ×3, Keywords/MeSH ×2, Abstract ×1. Boosts: Watchlist-
Venue/Autor, Zitationsnähe zu Seeds. Recency-Decay ist ein separater
Sortierfaktor, kein Relevanzbestandteil. Schwellen pro Thema:
`notify ≥ T1`, `review ≥ T2`, darunter still archiviert (nicht gelöscht).
Optionales Extra `[embeddings]`: S2-SPECTER-Vektoren der API nutzen
(kostenlos, kein OpenAI) oder lokales Modell; Score wird dann als
zweite, getrennt ausgewiesene Komponente gemischt, nie ersetzt.

## Corroboration (distillwire-Transfer, ehrlich begrenzt)
Corroboration = Zahl unabhängiger Registries, die das Paper bestätigen
(DOI bei Crossref + Indexierung in OpenAlex/PubMed + Preprint auf arXiv),
gewichtet nach Unabhängigkeit: OpenAlex und S2 teilen Datenquellen →
Echo-Abwertung statt Doppelzählung; Publisher-DOI + PubMed-MeSH zählt
mehr. Wichtig: Das bestätigt Existenz und Metadaten, **nicht** die
wissenschaftliche Aussage. Echte Evidenz-Signale (Replikation,
Zitationskontext, Retraction-Flags via Crossref/OpenAlex) sind eine
spätere, dritte Achse. Anzeige als Quadrant: hohe Salience + niedrige
Corroboration = „frisch/ungeprüft, ansehen"; beides hoch = „sofort lesen".

## Fehler- & Rate-Limit-Verhalten
Kein Fallback, keine Testdaten in der gezeigten Version. Quelle down →
Lauf wird als `degraded` markiert, übrige Quellen laufen weiter, CLI
zeigt explizit „Europe PMC: Fehler 503, Watermark unverändert", Exit-Code
≠ 0 bei Totalausfall. 429 → Backoff bis `Retry-After`, danach Query
abbrechen und beim nächsten Lauf wiederholen. Leeres Ergebnis ist ein
gültiges Ergebnis und wird als solches angezeigt.

## Persistenz & GitRef-Export
SQLite (`paperfinder.db`): `papers`, `paper_sources` (Provenienz),
`queries` (Watermarks), `decisions` (accept/reject/snooze), `runs`
(Audit-Log). Rohantworten optional komprimiert für Debugging, mit TTL.
GitRef-Export nur für akzeptierte Paper (oder Score ≥ T1, konfigurierbar):
BibTeX-Eintrag an `resources/.resources.bib` **anhängen** (Source of
Truth nie überschreiben), Tags als `keywords`, Duplikat-Check gegen
bestehende DOI/Titel, atomarer Write (Temp + Rename), `--dry-run` zeigt
Diff. `resources.md` wird aus der .bib regeneriert, nicht umgekehrt.

## CLI / UI
Bestehende click/rich-CLI behalten, Befehle: `poll`, `review`
(interaktiv: accept/reject/snooze, Quadrant-Anzeige), `export-gitref`,
`sources doctor` (Keys, Limits, letzter Erfolg je Quelle), `topics edit`.
Kein Web-UI in v1; später optional statischer HTML-Report aus SQLite.
Zotero-Client bleibt als optionales Extra neben GitRef, nicht Default.

## Risiken & ehrliche Abdeckungsgrenzen
- Abstracts fehlen oft (Crossref, Paywalls) → BM25 nur auf Titel, Score wird als „dünne Datenlage" markiert statt geschönt.
- S2/OpenAlex haben Indexierungsverzug und geteilte Herkunft; „sechs Quellen" ≠ sechs unabhängige Bestätigungen.
- arXiv ist CS-lastig, PubMed/Europe PMC biomedizinisch; Geistes-/Sozialwissenschaften und deutschsprachige Literatur sind unterrepräsentiert.
- Concept-Queries driften; Zitations-Expansion verstärkt Mainstream (Matthäus-Effekt) — beides durch Schwellen und Caps begrenzt, nicht gelöst.
- Keine Volltext-Analyse in v1: Relevanz heißt „Titel/Abstract passt", nicht „Paper ist gut".
- API-Bedingungen können sich ändern; Quellen-Registry kapselt jede API hinter einem Adapter, damit ein Ausfall oder Wechsel lokal bleibt.

## Migration vom Ist-Zustand
S2- und arXiv-Adapter übernehmen, OpenAI-Embeddings durch BM25 +
optionale S2-Vektoren ersetzen, numpy/sklearn streichen, README mit
Setup/Keys/Limits füllen, Polling + Watermarks + GitRef-Export ergänzen.

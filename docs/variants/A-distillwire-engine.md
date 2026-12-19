# paperFinder — Variante A: distillwire-Engine, direkt adaptiert

## 1. These
paperFinder = distillwire mit Paper-Quellen statt News-Feeds. Polling → Normalisieren → Dedupe/Echo → Topic-Clustering → Salience S ≠ Corroboration C → Psi → Inbox-Gating → GitRef-Promotion. Keine neue Architektur; `ai_search.py`/`paper_sources.py` werden ein Source-Adapter unter mehreren, `paper_finder.py` (click/rich) bleibt CLI. Regel (hart): kein Fallback-/Test-Datenpfad in gezeigter Version — ehrlicher Fehler/Leerzustand statt Fake-Paper.

## 2. Quellen-Registry (analog distillwire)
Deklarative Registry (`sources.yaml`), je Quelle: `id, adapter, base_url, query_template, weight, probation, poll_interval, rate_limit, requires_key:false`. Nur öffentliche APIs ohne Key, nur http(s), Größenlimit, conditional GET (ETag/If-Modified-Since) wo unterstützt, Timeout + Backoff, Fehler → Shadow-Log + Quelle `degraded`, nie still leer als „keine Treffer“ verkaufen.

| Quelle | Rolle | Poll-Strategie |
|---|---|---|
| OpenAlex | Primär-Index, Konzepte/Topics, OA-Status | `from_publication_date`, Cursor |
| Crossref | DOI-Wahrheit, Typ/Container | `filter=from-index-date`, Cursor |
| Semantic Scholar | Abstracts, TLDR, Citation-Graph | Bulk/Search, `publicationDateOrYear` |
| arXiv | Preprints (Frühwarnung) | Kategorie+Keyword, `submittedDate` |
| PubMed E-utilities | Biomed/Psychophysio | `datetype=edat`, ESearch+EFetch |
| Europe PMC | OA-Volltext-Signal, Preprints | `FIRST_PDATE`, cursorMark |

Gewicht = Vertrauens-/Relevanzprior, nicht Wahrheit. Probation: neue Quelle startet mit halbem Gewicht, steigt erst nach N fehlerfreien Polls mit plausibler Trefferquote. Query pro Thema aus Config (§7), nicht hartkodiert.

## 3. Normalisierung & Identität
Kanonisches `Paper`-Record: `doi, arxiv_id, pmid, openalex_id, s2_id, title_norm, authors[], year, venue, type (preprint|article|review|…), abstract, oa_url, source_hits[]`. Identitätskette strikt: DOI > arXiv-ID > PMID > OpenAlex-ID > Titel-Fuzzy. Jeder Source-Hit bleibt Provenienz (`source, fetched_at, raw_id, url`) — Voraussetzung für Corroboration, nie wegwerfen.

## 4. Echo bei Papern (Kern-Analogie, neu definiert)
Bei News: Echo = dieselbe Meldung kopiert. Bei Papern drei verschiedene Phänomene:
1. **Index-Echo:** dieselbe Arbeit in OpenAlex+Crossref+S2+PubMed. Kein Signal,
   nur Dedupe — zählt NICHT als Corroboration. Erkennung: gleiche DOI/IDs, sonst
   SequenceMatcher ≥0.78 auf `title_norm` bzw. Token-Cosine ≥0.84 + Autor-Overlap.
2. **Versions-Echo:** arXiv-Preprint → publizierte Version (ggf. neuer Titel/DOI).
   Verknüpfen als `version_of`, nicht doppelt alerten; Status-Upgrade ist selbst
   ein (schwaches) Signal. Echo-Gewicht 0.25 wie distillwire.
3. **Derivat-Echo:** Review/Kommentar/Presse über dieselbe Studie. Echtes, aber
   abgeleitetes Signal — Gewicht 0.25, zählt nicht als unabhängige Origin.
Unabhängige Origin = eigenständige empirische/theoretische Arbeit (andere Autoren-
gruppe, andere Daten), die dasselbe Thema stützt.

## 5. Clustering, Salience, Corroboration, Psi
- **Clustering:** Token-Cosine über Titel+Abstract+Keywords (wie distillwire, kein
  Embedding-Zwang; OpenAI-Embeddings optional als Reranker, Default aus — kein Key nötig).
  Cluster = Thema/Ereignis („neue Welle zu interozeptiver Synchrony“), nicht Paper.
- **Salience S:** Themen-Fit (Config-Keyword-/Konzept-Match), Recency, Venue-/Typ-Prior,
  OA-Verfügbarkeit, Zitations-Velocity (altersnormiert, nur S2/OpenAlex). Lautstärke.
- **Corroboration C:** Anzahl unabhängiger Origins im Cluster (§4), Autoren-Diversität,
  Methoden-Diversität (falls aus Abstract erkennbar), Preprint→Publikation-Übergänge.
  Index-Echos erhöhen C um exakt 0.
- **Psi (Power Level):** `Psi = S * f(C)` mit hartem Gate: hohes S bei C=1 bleibt
  „laut, aber unbestätigt“ — sichtbar, aber gedämpft markiert, nie als Trend verkauft.

## 6. Alert-/Inbox-Gating
Drei Stufen statt Push-Spam: `shadow` (nur SQLite-Log) → `inbox` (Digest) → `alert`.
- Alert erst ab ≥2 unabhängigen Origins im Cluster ODER explizitem Watchlist-Treffer
  (Autor/DOI/Zitation eines GitRef-Eintrags) — distillwire-Regel 1:1 übernommen.
- Einzelnes starkes Paper: Inbox, kein Alert. Preprint allein: Inbox mit `preprint`-Badge.
- Digest (täglich/wöchentlich, konfigurierbar): nach Psi sortiert, pro Cluster ein Eintrag
  mit Origins, Echos eingeklappt, Provenienz aufklappbar.
- Feedback (`keep/dismiss/mute-topic`) senkt/hebt Quellen- und Themen-Gewichte (langsam,
  gedeckelt) — Lernen ohne Blackbox.

## 7. Config & Themen-Defaults
`paperfinder.yaml`, editierbar, versioniert im Projekt-Repo:
```yaml
topics:
  - {name: embodied-emotions, query: "constructed emotion OR embodied emotion", weight: 1.0}
  - {name: consciousness, query: "consciousness neural correlates", weight: 0.9}
  - {name: physio-synchrony, query: "physiological synchrony autonomic", weight: 1.0}
  - {name: bci-hmi, query: "brain-computer interface human-machine", weight: 0.7}
  - {name: open-science, query: "open science reproducibility", weight: 0.6}
gitref: {library: ~/GitRef, collection_tag: paperfinder-inbox}
alerts: {min_origins: 2, digest: daily}
```
Secrets nur via `.env` (bestehende `config.py`), Default-Betrieb key-frei.

## 8. Persistenz
SQLite (Shadow-Logging wie distillwire): `papers, source_hits, clusters, cluster_members,
poll_runs, decisions`. Jeder Poll: Quelle, Query, HTTP-Status, Treffer, Fehler — auditierbar.
Idempotente Upserts über Identitätskette (§3); Re-Run erzeugt keine Duplikate/Alerts.
SQLite ist Arbeitsgedächtnis, NICHT Bibliothek — Bibliothek bleibt GitRef.

## 9. GitRef-Anbindung (Promotion, kein Auto-Import)
- Inbox-`keep` → GitRef-`add` per DOI (Fallback arXiv/URL) in projektspezifischen
  GitRef-Ordner (Config: `gitref.library`, Default `~/GitRef`), Tag = Thema +
  `paperfinder-inbox`, danach manuell kuratierbar (Tags = `keywords`-Feld).
- Vor jedem Add: GitRef-`find_duplicates` (Titel/DOI) — bereits vorhanden = nur Tag/
  Provenienz ergänzen, kein Doppeleintrag in `resources/.resources.bib`.
- Dynamisches Erweitern heißt: neue Themen/Collections entstehen als Tags, nie als
  Schema-Migration; `.resources.bib` bleibt source of truth, paperFinder schreibt
  nie direkt hinein, nur über GitRef-CLI/API.
- Watchlist-Rückkanal: GitRef-Einträge (Autoren, zitierte DOIs) speisen §6-Gating.
- Zotero-Client bleibt optionaler Export, nicht Kernpfad.

## 10. UI/CLI & Betrieb
CLI zuerst (production ready = unbeaufsichtigt lauffähig): `poll`, `digest`, `inbox`,
`keep/dismiss <id>`, `sources --health`, `clusters`. Scheduler: cron/systemd-Timer,
kein Daemon-Zwang. Exit-Codes + strukturiertes Log; Teilausfall einer Quelle = Warnung
im Digest-Kopf („Europe PMC seit 2 Polls degraded“), kein Abbruch, kein Fake.
Später optional: statische Digest-HTML aus SQLite — erst wenn CLI im Alltag trägt.

## 11. Wo die Analogie bricht (ehrlich)
- **Tempo:** News = Minuten, Paper = Wochen. Polling im Stundentakt ist Verschwendung;
  täglich reicht, arXiv ggf. 2×/Tag. „Echtzeit“-Psi wäre Theater.
- **Corroboration ist schwächer:** Zwei Paper zum Thema ≠ Bestätigung; Replikation ist
  selten explizit. C misst thematische Konvergenz, nicht Wahrheit — Label entsprechend.
- **Echo ist hier Identität, nicht Propaganda:** Index-Echo ist Normalzustand, kein
  Manipulationssignal; Gewichte aus distillwire sind Startwerte, keine Naturkonstanten.
- **Qualität unsichtbar:** Peer-Review-Status, Retractions, p-Hacking stehen in keiner
  API zuverlässig; Venue-Prior ist ein Proxy mit Bias gegen neue/interdisziplinäre Orte.
- **Clustering-Grenze:** Token-Cosine trennt „constructed emotion“ vs. „basic emotion“
  schlecht — genau Cagatays Kerndebatte. Embedding-Reranker oder Konzept-IDs (OpenAlex)
  werden nötig, sobald Cluster als Argument dienen sollen.
- **Alert-Logik:** Bei News schützt ≥2 Origins vor Gerüchten; bei Papern verzögert sie
  legitime Einzelbefunde. Watchlist-Ausnahme (§6) ist deshalb Pflicht, nicht Kür.

## 12. Risiken & nächste Schritte
API-Rate-Limits/ToS (S2 ohne Key eng), Titel-Fuzzy-Fehlmerges (Schwellen an echten
Daten kalibrieren, Merge-Log + Undo), Themen-Drift durch Keyword-Ambiguität.
MVP-Reihenfolge: Registry+3 Quellen (OpenAlex, arXiv, Crossref) → Dedupe/Echo →
SQLite+Digest-CLI → GitRef-Promotion → restliche Quellen + Psi-Feintuning.

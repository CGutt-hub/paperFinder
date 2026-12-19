# paperFinder — Variante C: GitRef-zentriert mit Inbox / Review-Queue

**Kernidee:** Kein zweiter Referenzmanager, sondern ein *Zulieferer mit Schleuse* für GitRef:
finden → bewerten → Inbox → Review → erst nach Freigabe (oder Auto-Accept) landet ein
Eintrag in der kuratierten `.resources.bib`. Nichts kippt ungeprüft in die Sammlung,
aber die Queue darf keine Halde werden — Review-Reibung ist das eigentliche Risiko.

## 1. Projekt-Modell
Ein Projekt = eine GitRef-Library + eigene Themen. Config in
`~/.config/paperfinder/projects.toml` (außerhalb der Library, Sync bleibt sauber):
```toml
[projects.emotion]
library = "~/GitRef"
topics  = ["embodied emotion", "constructed emotion", "physiological synchrony"]
queries = ["interoception AND affect", "neural-autonomic synchrony"]
tags    = ["emotion", "thesis"]            # → keywords in BibTeX
thresholds = { review = 0.55, auto_accept = 0.85 }
[projects.bci]
library = "~/GitRef-BCI"; topics = ["brain-computer interface", "human-machine interaction"]
tags = ["bci", "hmi"]
```
Ohne Config: ein Default-Projekt auf `~/GitRef` (embodied/constructed emotions,
consciousness, physiological synchrony, BCI/HMI, open science). Mehrere Projekte dürfen
dieselbe Library teilen (Dedup dann global), Queries/Tags bleiben projektlokal.

## 2. Engine (distillwire-Verwandtschaft)
Quellen ohne API-Key: OpenAlex, Crossref, Semantic Scholar, arXiv, PubMed, Europe PMC.
Polling per Cron/systemd-Timer (z. B. 2×/Tag), kein Daemon. **Salience ≠ Corroboration:**
- *Relevanz* (0–1): Embedding-/Keyword-Match gegen Topics+Queries, Zitations-/Venue-Gewicht, Recency mit Halbwertszeit.
- *Corroboration*: Zahl **unabhängiger** Quellen mit gleicher DOI/arXiv-ID. Echo-Abwertung: Preprint + Journal-Version desselben Werks = 1, nicht 2; gleiches Lab/Cluster zählt nicht doppelt.
- *Thresholds*: < `review` verworfen (nur Log), dazwischen Inbox, ≥ `auto_accept` **und** Corroboration ≥ 2 → Auto-Accept.
- Ehrliche Fehler: API down → Lauf meldet die Quelle als fehlgeschlagen, Teilmenge als solche markiert. Keine Fallback-/Testdaten, nie.

## 3. Inbox / Review-Queue
State in `~/.local/share/paperfinder/inbox.json` — abgelehnte Kandidaten berühren GitRef nie.
| Zustand | Bedeutung |
|---|---|
| `pending` | wartet auf Review |
| `accepted` | in `.resources.bib` geschrieben |
| `rejected` | verworfen, DOI/arXiv auf Blocklist (taucht nie wieder auf) |
| `snoozed` | zurückgestellt, wieder da nach 14 Tagen oder Corroboration +1 |
| `duplicate` | bereits in Library, automatisch geschlossen |
**Auto-Accept nur bei Corroboration ≥ 2 UND Relevanz ≥ 0.85** (pro Projekt einstellbar/abschaltbar):
zwei unabhängige Indizes + hoher Match ist faktisch kuratiert, alles darunter braucht Cagatays Auge.
Auto-Acceptierte erscheinen im nächsten Review als eigene, revertierbare Gruppe.
**Anti-Halde:** Pending > 30 → Polling drosselt (nur noch Relevanz ≥ 0.8), Queue zeigt Top 10 zuerst;
Pending > 60 Tage mit Relevanz < 0.7 verfällt still ins Log. Abbrechen jederzeit möglich, Rest bleibt pending.
Bulk: `a` alle sichtbaren akzeptieren, `x` alle ablehnen, Filter `--min-score`, Tag, Quelle, „nur Corroboration ≥ 2".

## 4. BibTeX-Writer (exakt GitRef-Format)
Ziel `<library>/resources/.resources.bib`, Felder wie GitRef: `title, author, year, journal, doi,
url, abstract, keywords` (= Tags), `eprint` (arXiv), `file` (nur wenn PDF vorhanden).
`resources.md` generiert weiterhin GitRef selbst — paperFinder fasst nur die `.bib` an.
Key wie GitRef `_make_key`: Nachname + Jahr + Suffix bei Kollision (`Müller2024a`), Umlaute transliteriert.
Sicherheit: Backup `.resources.bib.bak`, atomarer Write (tmp+rename), Re-Parse-Validierung, sonst Rollback.
Herkunft im `note`-Feld (GitRef ignoriert Unbekanntes), Eintrag bleibt auditierbar:
`note = {paperFinder: project=emotion, found=2026-12-19, score=0.91, corroboration=3, sources=openalex,semanticscholar,arxiv}`

## 5. Duplikat-Abgleich
Vor Inbox-Aufnahme gegen `.resources.bib`: DOI/arXiv exakt → `duplicate`; Titel-Fuzzy wie GitRefs
`find_duplicates` (0.85) → nur als „mögliches Duplikat von `Key2023`" in der Queue markiert, nie Auto-Reject.
Auch gegen `rejected` (Blocklist) und `pending` (Merge: Corroboration erhöhen statt doppelt listen).

## 6. PDF-Download
**Nein per Default** — nur Metadaten + `url`/`doi`; PDFs blähen `.resources.zip`/Sync auf, vieles ist paywalled.
Optional pro Projekt `download_pdf = true` nur für Open Access (OpenAlex `is_oa`/arXiv), dann wie GitRef-`add`
nach `resources/` mit `file`-Feld. Fehlgeschlagener Download blockiert den Eintrag nie.

## 7. Git-Verhalten
**Lokal committen, nie ungefragt pushen.** Nach Accept-Batch ein Commit
`paperFinder: +N papers (project=emotion)` nur auf `.resources.bib` (+ PDFs falls aktiv), nur bei
Git-Repo und sonst sauberem Working Tree. Push bleibt `gitref sync` — Cagatays Entscheidung.
`--no-commit` für reines Schreiben. Lockfile in der Library gegen gleichzeitiges Schreiben mit GitRef.

## 8. CLI-Flow (< 1 Minute Review)
```
paperfinder run              # pollen, bewerten, Inbox füllen
paperfinder review           # interaktiv, eine Karte pro Paper
paperfinder review --bulk    # Liste mit Bulk-Aktionen
paperfinder status           # pending/auto/rejected, letzte Läufe, API-Fehler
paperfinder projects         # Projekte + Libraries
```
Karte: Titel, Autoren, Jahr, Venue, Score, Corroboration, Quellen, 2 Zeilen Abstract, Duplikat-Warnung.
Tasten: `a`ccept · `r`eject · `s`nooze · `o`pen DOI · `e`dit Tags · `q`uit. Ziel: 10 Paper in < 60 s.

## 9. Kleine Web-UI (optional, Phase 2)
Nur localhost, eigener Port (wie GitRefs Extension-Server), Gelb-Grau: Hintergrund `#0f0f0f`,
Akzent `#c9a227`. Kartenliste mit Accept/Reject/Snooze, Bulk-Checkboxen, Score/Corroboration-Badges,
Projekt-Tabs; ein statisches HTML + JSON-API auf derselben `inbox.json`. CLI bleibt Referenz.

## 10. Risiken
- **Review-Halde** → Anti-Halde-Regeln (§3) sind Pflicht; Auto-Accept-Schwelle nach 2 Wochen Nutzung nachjustieren.
- **`.bib`-Korruption** → Backup + atomarer Write + Re-Parse + Lockfile (§4/§7).
- **Duplikat-Fehler** → Fuzzy nur Markierung, DOI/arXiv sind die harten Schlüssel.
- **Rate-Limits/Schema-Drift** → höfliches Polling, Kontakt-User-Agent, Fehler pro Quelle isoliert und sichtbar.
- **Score-Overfitting** → Relevanz erklärbar (Treffer-Queries anzeigen), Corroboration als unabhängiges Korrektiv.
- **Scope-Creep** (Zotero, Volltext, Empfehlungen) → bewusst draußen: GitRef ist die Sammlung, paperFinder die Schleuse.

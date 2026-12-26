"""Internal tests. Fixtures live ONLY here — the product has no
seed/demo/fallback data path. Run: python -m unittest discover tests
"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from paperfinder.engine import dedupe
from paperfinder.gitref import append_papers, find_duplicate, load_library, make_key, parse_bib
from paperfinder.http_client import HttpClient
from paperfinder.models import Paper, normalize_doi
from paperfinder.scoring import corroboration, psi, relevance, score_paper
from paperfinder.sources import Arxiv, PubMed
from paperfinder.store import Store


def paper(**kw) -> Paper:
    base = dict(title="Embodied emotion and interoception",
                authors=["Lisa Feldman Barrett"], year=2024,
                abstract="Constructed emotion arises from interoception and embodied prediction.")
    return Paper(**{**base, **kw})


class TestIdentityDedupe(unittest.TestCase):
    def test_doi_normalization(self):
        self.assertEqual(normalize_doi("https://doi.org/10.1000/XYZ "), "10.1000/xyz")

    def test_index_echo_merges_and_keeps_provenance(self):
        a = paper(doi="10.1/a", sources=["openalex"])
        b = paper(doi="10.1/a", sources=["crossref"], venue="Emotion Review")
        merged = dedupe([a, b])
        self.assertEqual(len(merged), 1)
        self.assertEqual(set(merged[0].sources), {"openalex", "crossref"})
        self.assertEqual(merged[0].venue, "Emotion Review")

    def test_fuzzy_title_needs_author_or_near_identity(self):
        a = paper(sources=["arxiv"])
        b = paper(title="Embodied emotion and interoception!", sources=["europepmc"])
        self.assertEqual(len(dedupe([a, b])), 1)
        c = paper(title="Quantum chromodynamics lattice results", authors=["Someone Else"])
        self.assertEqual(len(dedupe([a, c])), 2)


class TestScoring(unittest.TestCase):
    def test_relevance_rewards_topic_match(self):
        on = relevance(paper(), "constructed emotion embodied interoception")
        off = relevance(paper(title="Lattice gauge theory", abstract="quarks gluons"),
                        "constructed emotion embodied interoception")
        self.assertGreater(on, off)
        self.assertGreater(on, 0.4)

    def test_corroboration_downweights_shared_origin_indexes(self):
        echo = paper(sources=["openalex", "semanticscholar"])
        indep = paper(sources=["crossref", "pubmed"])
        self.assertLess(corroboration(echo), corroboration(indep))
        self.assertEqual(corroboration(indep), 2.0)

    def test_psi_gates_unconfirmed_salience(self):
        self.assertLess(psi(0.9, 0.5), psi(0.9, 3.0))


class TestGitRefWriter(unittest.TestCase):
    def test_append_dedupe_and_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / "GitRef"
            p = score_paper(paper(doi="10.1/a", venue="Emotion Review",
                                  sources=["crossref", "pubmed"]),
                            "embodied emotion interoception")
            p.project, p.topic = "emotion", "embodied-emotions"
            added, skipped = append_papers(lib, [p], ["paperfinder"])
            self.assertEqual(len(added), 1)
            self.assertEqual(skipped, [])
            entries = load_library(lib)
            self.assertEqual(entries[0]["doi"], "10.1/a")
            self.assertIn("paperfinder", entries[0]["keywords"])
            self.assertIn("paperFinder:", entries[0]["note"])
            # second append of same DOI is skipped, file unchanged in count
            added2, skipped2 = append_papers(lib, [p], ["paperfinder"])
            self.assertEqual(added2, [])
            self.assertEqual(len(skipped2), 1)
            self.assertEqual(len(load_library(lib)), 1)

    def test_make_key_collision_suffix(self):
        p = paper()
        self.assertEqual(make_key(p, set()), "barrett2024")
        self.assertEqual(make_key(p, {"barrett2024"}), "barrett2024a")

    def test_find_duplicate_title(self):
        entries = parse_bib("@article{barrett2024,\n title = {Embodied emotion and interoception},\n"
                            " author = {Lisa Feldman Barrett},\n year = {2024},\n}\n")
        self.assertIsNotNone(find_duplicate(entries, paper()))


class TestStore(unittest.TestCase):
    def test_rejected_stays_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "db.sqlite")
            p = score_paper(paper(doi="10.1/a", sources=["crossref"]), "embodied emotion")
            self.assertEqual(store.upsert(p), "new")
            store.set_state(p.identity, "rejected")
            self.assertEqual(store.upsert(p), "rejected")
            self.assertEqual(store.inbox(), [])
            store.close()


ARXIV_FIXTURE = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
<entry><id>http://arxiv.org/abs/2401.01234v1</id>
<title>Neural-autonomic synchrony in emotion</title>
<summary>We measure physiological synchrony.</summary>
<published>2024-01-02T00:00:00Z</published>
<author><name>Jane Doe</name></author>
<category term="q-bio.NC"/></entry></feed>"""

PUBMED_FIXTURE = b"""<PubmedArticleSet><PubmedArticle><MedlineCitation>
<PMID>12345</PMID><Article><ArticleTitle>Interoception and affect</ArticleTitle>
<Abstract><AbstractText>Abstract text.</AbstractText></Abstract>
<AuthorList><Author><ForeName>John</ForeName><LastName>Smith</LastName></Author></AuthorList>
<Journal><Title>Biological Psychology</Title>
<JournalIssue><PubDate><Year>2024</Year></PubDate></JournalIssue></Journal>
</Article></MedlineCitation>
<PubmedData><ArticleIdList><ArticleId IdType="doi">10.2/b</ArticleId></ArticleIdList></PubmedData>
</PubmedArticle></PubmedArticleSet>"""


class TestParsers(unittest.TestCase):
    def test_arxiv_parse(self):
        papers = Arxiv(HttpClient()).parse(ARXIV_FIXTURE)
        self.assertEqual(papers[0].arxiv_id, "2401.01234")
        self.assertEqual(papers[0].authors, ["Jane Doe"])

    def test_pubmed_parse(self):
        papers = PubMed(HttpClient()).parse(PUBMED_FIXTURE)
        self.assertEqual(papers[0].doi, "10.2/b")
        self.assertEqual(papers[0].pmid, "12345")
        self.assertEqual(papers[0].venue, "Biological Psychology")


if __name__ == "__main__":
    unittest.main()


class TestAutostart(unittest.TestCase):
    def test_poll_runner_no_double_poll_and_honest_error(self):
        import threading, time
        from paperfinder.engine import PollReport
        from paperfinder.webui import PollRunner
        gate = threading.Event(); calls = []
        def slow_poll():
            calls.append(1); gate.wait(5)
            return PollReport(project="x", sources_ok=["crossref"])
        runner = PollRunner(slow_poll)
        self.assertTrue(runner.start())
        self.assertFalse(runner.start())  # already running: no double poll
        gate.set(); runner._thread.join(5)
        self.assertEqual(len(calls), 1)
        self.assertEqual(runner.snapshot()["state"], "done")
        def boom():
            raise RuntimeError("429 from source")
        runner2 = PollRunner(boom); runner2.start(); runner2._thread.join(5)
        snap = runner2.snapshot()
        self.assertEqual(snap["state"], "error")
        self.assertIn("429", snap["error"])  # shown, not papered over

    def test_bare_invocation_defaults_to_serve_autostart(self):
        from unittest import mock
        from paperfinder import cli
        seen = {}
        def fake_serve(cfg, args):
            seen.update(port=args.port, no_open=args.no_open,
                        no_autostart=args.no_autostart)
            return 0
        with mock.patch.object(cli, "cmd_serve", fake_serve):
            self.assertEqual(cli.main([]), 0)
        self.assertEqual(seen, {"port": 7343, "no_open": False,
                                "no_autostart": False})


class TestRateLimitHygiene(unittest.TestCase):
    def _http_error(self, code, headers=None):
        import io, urllib.error
        return urllib.error.HTTPError(
            "https://api.example.org/x?api_key=SECRET", code, "err",
            headers or {}, io.BytesIO(b"{}"))

    def test_429_retry_then_success_is_not_degraded(self):
        from unittest import mock
        import paperfinder.http_client as hc
        sleeps = []
        client = hc.HttpClient(min_interval=0, sleep=sleeps.append,
                               jitter=lambda: 0)
        ok = mock.MagicMock()
        ok.__enter__.return_value.read.return_value = b'{"ok": true}'
        ok.__enter__.return_value.headers = {}
        with mock.patch.object(hc.urllib.request, "urlopen",
                               side_effect=[self._http_error(429), ok]):
            self.assertEqual(client.get_json("openalex", "https://x/?api_key=SECRET"),
                             {"ok": True})
        self.assertEqual(len(sleeps), 1)  # one backoff, then success

    def test_retry_after_honored_and_long_pause_gives_up_german(self):
        from unittest import mock
        import paperfinder.http_client as hc
        sleeps = []
        client = hc.HttpClient(min_interval=0, sleep=sleeps.append,
                               jitter=lambda: 0)
        ok = mock.MagicMock()
        ok.__enter__.return_value.read.return_value = b"{}"
        ok.__enter__.return_value.headers = {}
        with mock.patch.object(hc.urllib.request, "urlopen",
                               side_effect=[self._http_error(429, {"Retry-After": "7"}), ok]):
            client.get("semanticscholar", "https://x/")
        self.assertIn(7.0, sleeps)
        # Retry-After far beyond the cap: no endless blocking, honest error
        with mock.patch.object(hc.urllib.request, "urlopen",
                               side_effect=self._http_error(429, {"Retry-After": "3600"})):
            with self.assertRaises(hc.SourceError) as ctx:
                client.get("openalex", "https://x/?api_key=SECRET")
        self.assertTrue(ctx.exception.rate_limited)
        self.assertIn("Rate-Limit", ctx.exception.message)
        self.assertIn("contact_email", ctx.exception.message)
        self.assertNotIn("SECRET", ctx.exception.message)

    def test_parse_retry_after_http_date(self):
        from datetime import datetime, timedelta, timezone
        from email.utils import format_datetime
        from paperfinder.http_client import parse_retry_after
        now = datetime(2026, 12, 19, 20, 0, tzinfo=timezone.utc)
        self.assertEqual(parse_retry_after("12", now), 12.0)
        self.assertAlmostEqual(
            parse_retry_after(format_datetime(now + timedelta(seconds=30)), now),
            30.0, delta=1.0)
        self.assertIsNone(parse_retry_after("soon", now))

    def test_placeholder_email_never_sent_and_warning_shown(self):
        from paperfinder.config import Config, sanitize_contact_email
        self.assertEqual(sanitize_contact_email("you@example.org"), "")
        self.assertEqual(sanitize_contact_email("real@uni.de"), "real@uni.de")
        self.assertTrue(Config().warnings())
        self.assertFalse(Config(contact_email="real@uni.de").warnings())

    def test_mailto_and_api_key_params(self):
        from unittest import mock
        from paperfinder.http_client import HttpClient
        from paperfinder.sources import OpenAlex, SemanticScholar
        from datetime import date
        http = HttpClient(contact_email="real@uni.de",
                          api_keys={"openalex": "K1", "semanticscholar": "K2"},
                          min_interval=0)
        seen = {}
        def fake_get_json(source, url, headers=None):
            seen[source] = (url, headers or {})
            return {"results": [], "data": []}
        http.get_json = fake_get_json
        OpenAlex(http).search("emotion", date(2026, 1, 1), 5)
        self.assertIn("mailto=real%40uni.de", seen["openalex"][0])
        self.assertIn("api_key=K1", seen["openalex"][0])
        SemanticScholar(http).search("emotion", date(2026, 1, 1), 5)
        self.assertEqual(seen["semanticscholar"][1].get("x-api-key"), "K2")

    def test_circuit_breaker_skips_rate_limited_source_topics(self):
        from paperfinder.config import Config, Project, Topic
        from paperfinder.engine import Engine
        from paperfinder.http_client import SourceError
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(sources=["openalex"], state_dir=tmp)
            project = Project(name="p", library=str(Path(tmp) / "lib"),
                              topics=[Topic("a", "emotion"), Topic("b", "affect"),
                                      Topic("c", "feeling")])
            cfg.projects = [project]
            engine = Engine(cfg)
            calls = []
            def boom(query, since, limit):
                calls.append(query)
                raise SourceError("openalex", "Rate-Limit erreicht (HTTP 429)",
                                  status_code=429)
            engine.adapters["openalex"].search = boom
            report = engine.poll_project(project)
            self.assertEqual(len(calls), 1)  # not once per topic
            self.assertIn("übersprungen", report.source_errors["openalex"])
            engine.store.close()

    def test_autostart_cooldown(self):
        from datetime import datetime, timedelta, timezone
        from paperfinder.config import Config
        from paperfinder.engine import autostart_cooldown
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "db.sqlite")
            cfg = Config(autostart_cooldown_minutes=360)
            blocked, _ = autostart_cooldown(cfg, store, "p")
            self.assertFalse(blocked)  # never polled: autostart runs
            store.log_run("p", "crossref", "t", "ok", 1)
            blocked, msg = autostart_cooldown(cfg, store, "p")
            self.assertTrue(blocked)
            self.assertIn("Zuletzt geprüft vor", msg)
            later = datetime.now(timezone.utc) + timedelta(hours=7)
            blocked, _ = autostart_cooldown(cfg, store, "p", now=later)
            self.assertFalse(blocked)
            store.close()


class TestLibraryBrowser(unittest.TestCase):
    """Shared GitRef surface: stock browsing, search, duplicate labels."""

    def _library(self, tmp):
        lib = Path(tmp) / "proj"
        (lib / "resources").mkdir(parents=True)
        append_papers(lib, [
            paper(doi="10.1000/abc", venue="Emotion Review"),
            paper(title="Physiological synchrony in dyads",
                  authors=["Jane Doe"], year=2023, doi="10.1000/def"),
        ], tags=["paperfinder", "emotions"])
        # resource file matched by key stem + one orphan file
        (lib / "resources" / "barrett2024.pdf").write_bytes(b"%PDF-fake")
        (lib / "resources" / "unmatched-notes.txt").write_text("x")
        return lib

    def test_scan_matches_files_and_reports_orphans(self):
        from paperfinder.library import scan_library
        with tempfile.TemporaryDirectory() as tmp:
            view = scan_library(self._library(tmp))
            self.assertTrue(view.bib_exists)
            self.assertEqual(len(view.entries), 2)
            barrett = next(e for e in view.entries if e.key == "barrett2024")
            self.assertEqual(barrett.files, ["barrett2024.pdf"])
            self.assertEqual(barrett.doi_url, "https://doi.org/10.1000/abc")
            self.assertIn("emotions", view.tags)
            self.assertEqual(view.orphan_files, ["unmatched-notes.txt"])

    def test_search_filters_text_year_tag(self):
        from paperfinder.library import scan_library, search_entries
        with tempfile.TemporaryDirectory() as tmp:
            view = scan_library(self._library(tmp))
            self.assertEqual(len(search_entries(view.entries, "synchrony")), 1)
            self.assertEqual(len(search_entries(view.entries, "", year="2024")), 1)
            self.assertEqual(len(search_entries(view.entries, "", tag="emotions")), 2)
            self.assertEqual(search_entries(view.entries, "nonexistent"), [])

    def test_missing_library_is_honest_empty(self):
        from paperfinder.library import scan_library
        with tempfile.TemporaryDirectory() as tmp:
            view = scan_library(Path(tmp) / "nope")
            self.assertFalse(view.bib_exists)
            self.assertEqual(view.entries, [])

    def test_inbox_duplicate_labelled_not_hidden(self):
        from paperfinder.library import annotate_inbox, scan_library
        with tempfile.TemporaryDirectory() as tmp:
            view = scan_library(self._library(tmp))
            dup = paper(doi="10.1000/abc")
            fresh = paper(title="A brand new paper on affect",
                          authors=["Max Mustermann"], year=2026,
                          doi="10.1000/new")
            annotated = annotate_inbox(
                [(dup.identity, dup), (fresh.identity, fresh)], view)
            self.assertEqual(annotated[0][2], "barrett2024")
            self.assertEqual(annotated[1][2], "")

    def test_safe_resource_path_blocks_traversal(self):
        from paperfinder.library import safe_resource_path
        with tempfile.TemporaryDirectory() as tmp:
            lib = self._library(tmp)
            self.assertIsNotNone(safe_resource_path(lib, "barrett2024.pdf"))
            self.assertIsNone(safe_resource_path(lib, "../paperfinder.toml"))
            self.assertIsNone(safe_resource_path(lib, ".resources.bib"))
            self.assertIsNone(safe_resource_path(lib, "missing.pdf"))

    def test_accept_appears_in_fresh_scan(self):
        from paperfinder.library import scan_library
        with tempfile.TemporaryDirectory() as tmp:
            lib = self._library(tmp)
            append_papers(lib, [paper(title="Newly accepted work",
                                      authors=["Ada Lovelace"], year=2026,
                                      doi="10.1000/xyz")], tags=[])
            keys = [e.key for e in scan_library(lib).entries]
            self.assertIn("lovelace2026", keys)


class TestMetadataEditorAndPdf(unittest.TestCase):
    def _library(self, tmp):
        lib = Path(tmp) / "proj"
        (lib / "resources").mkdir(parents=True)
        append_papers(lib, [paper(doi="10.1000/abc", venue="Emotion Review")],
                      tags=["emotions"])
        return lib

    def test_update_entry_writeback_preserves_others(self):
        from paperfinder.library import scan_library, update_entry
        with tempfile.TemporaryDirectory() as tmp:
            lib = self._library(tmp)
            append_papers(lib, [paper(title="Second paper",
                                      authors=["Jane Doe"], year=2023,
                                      doi="10.1000/def")], tags=[])
            updated = update_entry(lib, "barrett2024", {
                "title": "Corrected title", "keywords": "emotions, interoception",
                "note": "my note", "year": "2025"})
            self.assertEqual(updated.title, "Corrected title")
            self.assertEqual(updated.keywords, ["emotions", "interoception"])
            view = scan_library(lib)
            self.assertEqual(len(view.entries), 2)  # other entry intact
            self.assertTrue((lib / "resources" / ".resources.bib.bak").exists())

    def test_update_entry_rejects_bad_input(self):
        from paperfinder.library import update_entry
        with tempfile.TemporaryDirectory() as tmp:
            lib = self._library(tmp)
            with self.assertRaises(KeyError):
                update_entry(lib, "nope2020", {"title": "x"})
            with self.assertRaises(ValueError):
                update_entry(lib, "barrett2024", {"year": "abc"})
            with self.assertRaises(ValueError):
                update_entry(lib, "barrett2024", {"key": "hack2024"})

    def test_pdf_text_extraction_stdlib(self):
        import zlib
        from paperfinder.library import pdf_text
        stream = zlib.compress(
            b"BT (Interoception and embodied emotion) Tj "
            b"[(physio) 10 (logical synchrony)] TJ ET")
        pdf = (b"%PDF-1.4\n1 0 obj<</Length " + str(len(stream)).encode() +
               b"/Filter/FlateDecode>>stream\n" + stream +
               b"\nendstream endobj\n%%EOF")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.pdf"
            path.write_bytes(pdf)
            text = pdf_text(path)
            self.assertIn("Interoception and embodied emotion", text)
            self.assertIn("physiological synchrony", text)
            empty = Path(tmp) / "scan.pdf"
            empty.write_bytes(b"%PDF-1.4 no text streams %%EOF")
            self.assertEqual(pdf_text(empty), "")


class TestExternalChangeGuard(unittest.TestCase):
    def test_stale_editor_cannot_overwrite_external_change(self):
        from paperfinder.library import (entry_fingerprint, scan_library,
                                         update_entry)
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / "proj"
            (lib / "resources").mkdir(parents=True)
            append_papers(lib, [paper(doi="10.1000/abc")], tags=[])
            raw = load_library(lib)[0]
            stale = entry_fingerprint(raw)
            # external change via terminal/editor: direct file edit
            bib = lib / "resources" / ".resources.bib"
            bib.write_text(bib.read_text().replace(
                "Embodied emotion and interoception", "Externally edited"))
            with self.assertRaises(ValueError):
                update_entry(lib, "barrett2024", {"title": "UI overwrite"},
                             expected=stale)
            self.assertIn("Externally edited",
                          scan_library(lib).entries[0].title)
            # fresh fingerprint saves fine
            fresh = entry_fingerprint(load_library(lib)[0])
            update_entry(lib, "barrett2024", {"note": "ok"}, expected=fresh)


class TestScreening(unittest.TestCase):
    def test_trusted_paper_scores_high_with_reasons(self):
        from paperfinder.screening import screen
        p = paper(doi="10.1000/abc", venue="Nature Human Behaviour",
                  authors=["A One", "B Two"], cited_by_count=80,
                  abstract=" ".join(["preregistered participants sample"] * 40),
                  sources=["crossref", "pubmed", "doaj"],
                  signals={"doaj_indexed": True, "institutions": True})
        screen(p)
        self.assertEqual(p.quality_tier, "vertrauenswürdig")
        self.assertTrue(any("DOAJ" in r for r in p.quality_reasons))

    def test_slop_signals_quarantine_tier(self):
        from paperfinder.screening import screen
        p = Paper(title="Revolutionary miracle cure guaranteed",
                  authors=[], abstract="Shocking secret.", sources=["zenodo"])
        screen(p)
        self.assertEqual(p.quality_tier, "wahrscheinlich Slop")
        self.assertTrue(p.quality_reasons)

    def test_retraction_is_hard_quarantine(self):
        from paperfinder.screening import screen
        p = paper(signals={"retracted": True}, sources=["crossref"])
        screen(p)
        self.assertEqual(p.quality_score, 0.0)
        self.assertIn("RETRACTION", p.quality_reasons[0])

    def test_preprint_labelled_not_punished_as_slop(self):
        from paperfinder.screening import screen
        p = paper(venue="PsyArXiv", type="preprint", sources=["psyarxiv"],
                  signals={"preprint": True},
                  abstract=" ".join(["embodied emotion interoception"] * 40))
        screen(p)
        self.assertNotEqual(p.quality_tier, "wahrscheinlich Slop")
        self.assertTrue(any("Preprint" in r for r in p.quality_reasons))

    def test_psi_quality_gate_damps_slop(self):
        self.assertLess(psi(0.9, 2.0, 0.1), psi(0.9, 2.0, 0.9))

    def test_new_sources_registered_with_profiles(self):
        from paperfinder.sources import ADAPTERS
        from paperfinder.screening import SOURCE_PROFILES
        for name in ("doaj", "core", "zenodo", "psyarxiv", "biorxiv", "medrxiv"):
            self.assertIn(name, ADAPTERS)
            self.assertIn(name, SOURCE_PROFILES)

    def test_bibtex_carries_tier_and_reasons(self):
        from paperfinder.gitref import to_bibtex
        from paperfinder.screening import screen
        p = paper(doi="10.1000/abc", venue="Journal", sources=["crossref"])
        screen(p)
        bib = to_bibtex(p, "barrett2024", ["paperfinder"])
        self.assertIn("quality:", bib)
        self.assertIn(p.quality_tier, bib)


class TestOptimization20261226(unittest.TestCase):
    """Regression tests for the 2026-12-26 curriculum/evolution round.
    Fixtures live only here; the product path has no fake data."""

    ABS = "participants sample method results " * 40

    def _trusted(self, **kw):
        base = dict(title="Embodied emotion and interoception",
                    authors=["Lisa Feldman Barrett", "W. Kyle Simmons"],
                    year=2024, venue="Emotion Review", doi="10.1000/abc",
                    abstract=self.ABS, sources=["crossref", "pubmed"])
        return Paper(**{**base, **kw})

    def test_retraction_is_notice_not_topic(self):
        from paperfinder.screening import screen
        for title in ("Socially withdrawn children and emotion regulation",
                      "Why scientific papers get retracted: a meta study"):
            self.assertGreater(screen(self._trusted(title=title)).quality_score, 0)
        for title in ("Retraction: Embodied emotion and interoception",
                      "[Retracted] Embodied emotion and interoception",
                      "Withdrawn: Embodied emotion and interoception"):
            self.assertEqual(screen(self._trusted(title=title)).quality_score, 0.0)

    def test_hype_word_boundaries(self):
        from paperfinder.screening import screen
        p = screen(self._trusted(title="Insulin secretion and interoception"))
        self.assertFalse(any("Übertriebene" in r for r in p.quality_reasons))
        p = screen(self._trusted(title="The secret miracle cure for emotion"))
        self.assertTrue(any("Übertriebene" in r for r in p.quality_reasons))

    def test_retraction_signal_survives_merge(self):
        from paperfinder.screening import screen
        a = self._trusted(sources=["openalex"], signals={"retracted": False})
        b = self._trusted(sources=["crossref"], signals={"retracted": True})
        a.merge(b)
        self.assertEqual(screen(a).quality_score, 0.0)

    def test_dedupe_never_merges_conflicting_dois(self):
        x = self._trusted(doi="10.1000/one", sources=["crossref"])
        y = self._trusted(doi="10.1000/two", sources=["openalex"])
        self.assertEqual(len(dedupe([x, y])), 2)

    def test_key_comma_and_umlaut_authors(self):
        self.assertEqual(make_key(self._trusted(
            authors=["Barrett, Lisa Feldman"]), set()), "barrett2024")
        self.assertEqual(make_key(self._trusted(
            authors=["Jürgen Müller"]), set()), "mueller2024")
        taken = {"barrett2024"} | {f"barrett2024{chr(c)}"
                                   for c in range(ord("a"), ord("z") + 1)}
        self.assertEqual(make_key(self._trusted(), taken), "barrett2024aa")

    def test_preprint_bibtex_is_misc_howpublished(self):
        from paperfinder.gitref import to_bibtex
        bib = to_bibtex(self._trusted(
            venue="bioRxiv", doi="10.1101/2024.01.01.1", type="preprint",
            sources=["biorxiv"]), "barrett2024", [])
        self.assertTrue(bib.startswith("@misc{"))
        self.assertIn("howpublished = {bioRxiv}", bib)
        self.assertNotIn("journal = {bioRxiv}", bib)

    def test_relevance_hyphen_and_plural(self):
        score = relevance(self._trusted(
            title="Brain computer interfaces for emotions",
            abstract="brain computer interface emotion"),
            "brain-computer interface human-machine interaction")
        self.assertGreater(score, 0.3)

    def test_corroboration_echo_discount(self):
        self.assertLessEqual(
            corroboration(self._trusted(sources=["pubmed", "europepmc"])), 1.4)
        self.assertEqual(
            corroboration(self._trusted(sources=["pubmed", "crossref"])), 2.0)

    def test_pubmed_doi_is_not_cited_reference_doi(self):
        from paperfinder.http_client import HttpClient
        xml = b"""<PubmedArticleSet><PubmedArticle><MedlineCitation>
        <PMID>123</PMID><Article><ArticleTitle>Embodied emotion study
        </ArticleTitle><AuthorList><Author><ForeName>Lisa</ForeName>
        <LastName>Barrett</LastName></Author></AuthorList>
        <Journal><Title>Emotion</Title><JournalIssue><PubDate>
        <MedlineDate>2024 Jan-Feb</MedlineDate></PubDate></JournalIssue>
        </Journal><Abstract><AbstractText>Text.</AbstractText></Abstract>
        </Article></MedlineCitation><PubmedData><ArticleIdList>
        <ArticleId IdType="doi">10.1000/real</ArticleId></ArticleIdList>
        <ReferenceList><Reference><ArticleIdList>
        <ArticleId IdType="doi">10.9999/cited-ref</ArticleId>
        </ArticleIdList></Reference></ReferenceList></PubmedData>
        </PubmedArticle></PubmedArticleSet>"""
        p = PubMed(HttpClient()).parse(xml)[0]
        self.assertEqual(p.doi, "10.1000/real")
        self.assertEqual(p.year, 2024)

    def test_store_same_paper_two_projects(self):
        with tempfile.TemporaryDirectory() as d:
            store = Store(Path(d) / "db.sqlite")
            for proj in ("projA", "projB"):
                store.upsert(Paper(title="Same", doi="10.1/a", project=proj,
                                   topic="t", relevance=0.9,
                                   sources=["crossref"]))
            self.assertEqual(len(store.inbox("projA")), 1)
            self.assertEqual(len(store.inbox("projB")), 1)
            store.set_state("doi:10.1/a", "rejected", project="projA")
            self.assertEqual(len(store.inbox("projA")), 0)
            self.assertEqual(len(store.inbox("projB")), 1)

    def test_store_migrates_old_identity_pk(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "db.sqlite"
            conn = sqlite3.connect(db)
            conn.executescript("""
                CREATE TABLE papers (identity TEXT PRIMARY KEY,
                    project TEXT NOT NULL, topic TEXT NOT NULL,
                    data TEXT NOT NULL, relevance REAL NOT NULL,
                    corroboration REAL NOT NULL, psi REAL NOT NULL,
                    state TEXT NOT NULL DEFAULT 'pending',
                    first_seen TEXT NOT NULL, decided_at TEXT,
                    snooze_until TEXT);""")
            import json
            p = Paper(title="Old", doi="10.1/old", project="projA", topic="t")
            conn.execute("INSERT INTO papers VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                         (p.identity, "projA", "t", json.dumps(p.to_dict()),
                          0.5, 1.0, 0.4, "pending", "2026-12-20", None, None))
            conn.commit(); conn.close()
            store = Store(db)
            self.assertEqual(len(store.inbox("projA")), 1)
            store.upsert(Paper(title="Old", doi="10.1/old", project="projB",
                               topic="t", relevance=0.5, sources=["pubmed"]))
            self.assertEqual(len(store.inbox("projB")), 1)

    def test_version_consistent(self):
        import paperfinder
        from paperfinder.http_client import VERSION
        self.assertEqual(paperfinder.__version__, VERSION)

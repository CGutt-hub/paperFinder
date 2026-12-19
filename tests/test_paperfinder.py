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

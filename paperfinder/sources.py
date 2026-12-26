"""Source adapters for public paper APIs (no key required).

Each adapter: search(query, since, limit) -> list[Paper], raising
SourceError on failure. `since` is an ISO date; adapters translate it to
their API's date filter. Results are real API hits only — there is no
seed/demo/fallback data path in this module.
"""
from __future__ import annotations

import os
import re
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import date

from .http_client import HttpClient, SourceError
from .models import Paper

Q = urllib.parse.quote


def _year(value) -> int | None:
    try:
        return int(str(value)[:4])
    except (TypeError, ValueError):
        return None


def _strip_jats(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text or "")).strip()


class OpenAlex:
    name = "openalex"

    def __init__(self, http: HttpClient):
        self.http = http

    def search(self, query: str, since: date, limit: int) -> list[Paper]:
        params = {
            "search": query, "per-page": min(limit, 50),
            "filter": f"from_publication_date:{since.isoformat()}",
            "select": "id,doi,title,authorships,publication_year,primary_location,"
                      "abstract_inverted_index,cited_by_count,type,keywords,open_access,is_retracted,best_oa_location",
        }
        if self.http.contact_email:
            params["mailto"] = self.http.contact_email
        if self.http.api_keys.get("openalex"):
            params["api_key"] = self.http.api_keys["openalex"]
        url = "https://api.openalex.org/works?" + urllib.parse.urlencode(params)
        data = self.http.get_json(self.name, url)
        papers = []
        for w in data.get("results", []):
            abstract = ""
            inv = w.get("abstract_inverted_index") or {}
            if inv:
                words = sorted(((pos, word) for word, poss in inv.items() for pos in poss))
                abstract = " ".join(word for _, word in words)
            loc = (w.get("primary_location") or {}).get("source") or {}
            papers.append(Paper(
                title=w.get("title") or "",
                authors=[a["author"]["display_name"] for a in w.get("authorships", [])
                         if a.get("author", {}).get("display_name")],
                year=w.get("publication_year"), doi=w.get("doi") or "",
                url=w.get("doi") or w.get("id") or "",
                pdf_url=(w.get("best_oa_location") or {}).get("pdf_url") or "",
                venue=loc.get("display_name") or "",
                abstract=abstract, type=w.get("type") or "",
                keywords=[k.get("display_name", "") for k in w.get("keywords", [])],
                cited_by_count=w.get("cited_by_count") or 0,
                signals={"retracted": bool(w.get("is_retracted")),
                         "has_fulltext": bool((w.get("best_oa_location") or {})
                                              .get("pdf_url")),
                         "oa_status": (w.get("open_access") or {}).get("oa_status", ""),
                         "institutions": any(a.get("institutions")
                                             for a in w.get("authorships", []))},
                sources=[self.name]))
        return [p for p in papers if p.title]


class Crossref:
    name = "crossref"

    def __init__(self, http: HttpClient):
        self.http = http

    def search(self, query: str, since: date, limit: int) -> list[Paper]:
        params = {
            "query.bibliographic": query, "rows": min(limit, 50),
            "filter": f"from-pub-date:{since.isoformat()},type:journal-article",
            "select": "DOI,title,author,published,container-title,abstract,type,URL,is-referenced-by-count,update-to,updated-by,relation,license",
            "sort": "relevance",
        }
        if self.http.contact_email:
            params["mailto"] = self.http.contact_email
        url = "https://api.crossref.org/works?" + urllib.parse.urlencode(params)
        data = self.http.get_json(self.name, url)
        papers = []
        for it in data.get("message", {}).get("items", []):
            authors = [" ".join(x for x in [a.get("given", ""), a.get("family", "")] if x)
                       for a in it.get("author", [])]
            published = (it.get("published") or {}).get("date-parts") or [[None]]
            papers.append(Paper(
                title=(it.get("title") or [""])[0], authors=authors,
                year=_year(published[0][0]) if published and published[0] else None,
                doi=it.get("DOI") or "", url=it.get("URL") or "",
                venue=(it.get("container-title") or [""])[0],
                abstract=_strip_jats(it.get("abstract") or ""),
                type=it.get("type") or "",
                cited_by_count=it.get("is-referenced-by-count") or 0,
                signals={"crossref_registered": True,
                         # updated-by: this paper WAS retracted/corrected.
                         # update-to: this record IS the notice.
                         "retracted": any("retract" in (u.get("type") or "")
                                          for u in (it.get("updated-by") or [])
                                          + (it.get("update-to") or [])),
                         "correction": any("correct" in (u.get("type") or "")
                                           for u in (it.get("updated-by") or [])
                                           + (it.get("update-to") or []))},
                sources=[self.name]))
        return [p for p in papers if p.title]


class SemanticScholar:
    name = "semanticscholar"

    def __init__(self, http: HttpClient):
        self.http = http

    def search(self, query: str, since: date, limit: int) -> list[Paper]:
        params = {
            "query": query, "limit": min(limit, 50),
            "fields": "title,authors,year,externalIds,abstract,venue,citationCount,publicationTypes,url,openAccessPdf,tldr,isOpenAccess,fieldsOfStudy",
            "publicationDateOrYear": f"{since.isoformat()}:",
        }
        url = "https://api.semanticscholar.org/graph/v1/paper/search?" + urllib.parse.urlencode(params)
        headers = {}
        key = self.http.api_keys.get("semanticscholar") or \
            os.environ.get("SEMANTIC_SCHOLAR_API_KEY", "")
        if key:
            headers["x-api-key"] = key
        data = self.http.get_json(self.name, url, headers)
        papers = []
        for it in data.get("data", []):
            ext = it.get("externalIds") or {}
            papers.append(Paper(
                title=it.get("title") or "",
                authors=[a.get("name", "") for a in it.get("authors", []) if a.get("name")],
                year=it.get("year"), doi=ext.get("DOI") or "",
                arxiv_id=ext.get("ArXiv") or "", pmid=str(ext.get("PubMed") or ""),
                url=it.get("url") or "",
                pdf_url=(it.get("openAccessPdf") or {}).get("url") or "",
                venue=it.get("venue") or "",
                # TLDR only fills a missing abstract, never replaces it.
                abstract=it.get("abstract") or
                         (it.get("tldr") or {}).get("text") or "",
                type=", ".join(it.get("publicationTypes") or []),
                keywords=it.get("fieldsOfStudy") or [],
                cited_by_count=it.get("citationCount") or 0,
                signals={"oa_status": "open" if it.get("isOpenAccess") else "",
                         "has_fulltext": bool((it.get("openAccessPdf") or {})
                                              .get("url"))},
                sources=[self.name]))
        return [p for p in papers if p.title]


class Arxiv:
    name = "arxiv"
    NS = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}

    def __init__(self, http: HttpClient):
        self.http = http

    def search(self, query: str, since: date, limit: int) -> list[Paper]:
        terms = " AND ".join(f'all:"{t}"' for t in query.split() if len(t) > 2)
        date_range = f"submittedDate:[{since.strftime('%Y%m%d')}0000 TO 999912312359]"
        params = {"search_query": f"({terms}) AND {date_range}",
                  "max_results": min(limit, 50), "sortBy": "submittedDate", "sortOrder": "descending"}
        url = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode(params)
        body = self.http.get(self.name, url)
        return self.parse(body)

    def parse(self, body: bytes) -> list[Paper]:
        try:
            root = ET.fromstring(body)
        except ET.ParseError as e:
            raise SourceError(self.name, f"invalid Atom XML: {e}") from e
        papers = []
        for entry in root.findall("atom:entry", self.NS):
            def text(tag: str) -> str:
                el = entry.find(tag, self.NS)
                return re.sub(r"\s+", " ", el.text or "").strip() if el is not None else ""
            entry_id = text("atom:id")
            arxiv_id = entry_id.rsplit("/abs/", 1)[-1] if "/abs/" in entry_id else ""
            doi_el = entry.find("arxiv:doi", self.NS)
            papers.append(Paper(
                title=text("atom:title"),
                authors=[re.sub(r"\s+", " ", (a.findtext("atom:name", "", self.NS))).strip()
                         for a in entry.findall("atom:author", self.NS)],
                year=_year(text("atom:published")), arxiv_id=arxiv_id,
                doi=(doi_el.text or "") if doi_el is not None else "",
                url=entry_id, pdf_url=f"https://arxiv.org/pdf/{arxiv_id}" if arxiv_id else "",
                venue="arXiv", abstract=text("atom:summary"), type="preprint",
                keywords=[c.get("term", "") for c in entry.findall("atom:category", self.NS)],
                signals={"preprint": True, "has_fulltext": True},
                sources=[self.name]))
        return [p for p in papers if p.title]


class PubMed:
    name = "pubmed"

    def __init__(self, http: HttpClient):
        self.http = http

    def _params(self, extra: dict) -> str:
        params = {"tool": "paperFinder", **extra}
        if self.http.contact_email:
            params["email"] = self.http.contact_email
        key = self.http.api_keys.get("pubmed") or os.environ.get("NCBI_API_KEY", "")
        if key:
            params["api_key"] = key
        return urllib.parse.urlencode(params)

    def search(self, query: str, since: date, limit: int) -> list[Paper]:
        url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?" + self._params({
            "db": "pubmed", "term": query, "retmax": min(limit, 50), "retmode": "json",
            "datetype": "pdat", "mindate": since.strftime("%Y/%m/%d"), "sort": "relevance"})
        data = self.http.get_json(self.name, url)
        ids = data.get("esearchresult", {}).get("idlist", [])
        if not ids:
            return []
        fetch_url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?" + self._params({
            "db": "pubmed", "id": ",".join(ids), "retmode": "xml"})
        return self.parse(self.http.get(self.name, fetch_url))

    def parse(self, body: bytes) -> list[Paper]:
        try:
            root = ET.fromstring(body)
        except ET.ParseError as e:
            raise SourceError(self.name, f"invalid XML: {e}") from e
        papers = []
        for art in root.iter("PubmedArticle"):
            # Scope every lookup: a PubmedArticle also contains the
            # reference list, whose ArticleId DOIs belong to CITED
            # papers. Unscoped iter() once returned a cited reference's
            # DOI as this paper's identity.
            citation = art.find("MedlineCitation")
            article = citation.find("Article") if citation is not None else None
            if article is None:
                continue

            def text(el, path: str) -> str:
                found = el.find(path) if el is not None else None
                return re.sub(r"\s+", " ", "".join(found.itertext())).strip() \
                    if found is not None else ""

            doi = ""
            id_list = art.find("PubmedData/ArticleIdList")
            if id_list is not None:
                for aid in id_list.findall("ArticleId"):
                    if aid.get("IdType") == "doi":
                        doi = aid.text or ""
            authors = []
            for a in article.findall("AuthorList/Author"):
                name = " ".join(x for x in [a.findtext("ForeName", ""),
                                            a.findtext("LastName", "")] if x) \
                    or a.findtext("CollectiveName", "")
                if name:
                    authors.append(name)
            abstract = " ".join(
                re.sub(r"\s+", " ", "".join(el.itertext())).strip()
                for el in article.findall("Abstract/AbstractText"))
            pmid = text(citation, "PMID")
            year = _year(text(article, "Journal/JournalIssue/PubDate/Year")
                         or text(article, "ArticleDate/Year"))
            if year is None:  # MedlineDate like "2024 Jan-Feb"
                m = re.search(r"(\d{4})", text(
                    article, "Journal/JournalIssue/PubDate/MedlineDate"))
                year = int(m.group(1)) if m else None
            papers.append(Paper(
                title=text(article, "ArticleTitle"), authors=authors,
                year=year, doi=doi, pmid=pmid,
                url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else "",
                venue=text(article, "Journal/Title"), abstract=abstract,
                type="article",
                keywords=[re.sub(r"\s+", " ", "".join(el.itertext())).strip()
                          for el in citation.findall(
                              "MeshHeadingList/MeshHeading/DescriptorName")],
                sources=[self.name]))
        return [p for p in papers if p.title]

class EuropePMC:
    name = "europepmc"

    def __init__(self, http: HttpClient):
        self.http = http

    def search(self, query: str, since: date, limit: int) -> list[Paper]:
        q = f"({query}) AND FIRST_PDATE:[{since.isoformat()} TO 9999-12-31]"
        params = {"query": q, "format": "json", "pageSize": min(limit, 50),
                  "resultType": "core", "sort": "P_PDATE_D desc"}
        if self.http.contact_email:
            params["email"] = self.http.contact_email
        url = "https://www.ebi.ac.uk/europepmc/webservices/rest/search?" + urllib.parse.urlencode(params)
        data = self.http.get_json(self.name, url)
        papers = []
        for it in data.get("resultList", {}).get("result", []):
            authors = [a.strip() for a in (it.get("authorString") or "").split(",") if a.strip()]
            papers.append(Paper(
                title=it.get("title") or "", authors=authors,
                year=_year(it.get("pubYear")), doi=it.get("doi") or "",
                pmid=str(it.get("pmid") or ""),
                url=f"https://europepmc.org/article/{it.get('source', 'MED')}/{it.get('id', '')}",
                venue=it.get("journalTitle") or "",
                abstract=_strip_jats(it.get("abstractText") or ""),
                type=it.get("pubType") or "",
                keywords=(it.get("keywordList") or {}).get("keyword", []),
                cited_by_count=it.get("citedByCount") or 0,
                signals={"oa_status": "open" if it.get("isOpenAccess") == "Y" else "",
                         "has_fulltext": it.get("inEPMC") == "Y" or it.get("inPMC") == "Y",
                         "preprint": "preprint" in (it.get("pubType") or "").lower()},
                sources=[self.name]))
        return [p for p in papers if p.title]


class DOAJ:
    """Directory of Open Access Journals — curated, peer-review checked."""
    name = "doaj"

    def __init__(self, http: HttpClient):
        self.http = http

    def search(self, query: str, since: date, limit: int) -> list[Paper]:
        url = ("https://doaj.org/api/search/articles/"
               + Q(query) + "?" + urllib.parse.urlencode(
                   {"pageSize": min(limit, 50), "sort": "created_date:desc"}))
        data = self.http.get_json(self.name, url)
        papers = []
        for it in data.get("results", []):
            b = it.get("bibjson") or {}
            year = _year(b.get("year"))
            try:
                month = int(b.get("month") or 1)
            except (TypeError, ValueError):
                month = 1
            if year and (year, month) < (since.year, since.month):
                continue
            doi = next((i.get("id", "") for i in b.get("identifier", [])
                        if i.get("type") == "doi"), "")
            papers.append(Paper(
                title=b.get("title") or "",
                authors=[a.get("name", "") for a in b.get("author", []) if a.get("name")],
                year=year, doi=doi,
                url=(b.get("link") or [{}])[0].get("url", "") if b.get("link") else "",
                venue=(b.get("journal") or {}).get("title", ""),
                abstract=b.get("abstract") or "", type="journal-article",
                keywords=b.get("keywords") or [],
                signals={"doaj_indexed": True, "oa_status": "open",
                         "institutions": any(a.get("affiliation")
                                             for a in b.get("author", []))},
                sources=[self.name]))
        return [p for p in papers if p.title]


class CORE:
    """CORE OA aggregator — broad full-text coverage, echo-prone."""
    name = "core"

    def __init__(self, http: HttpClient):
        self.http = http

    def search(self, query: str, since: date, limit: int) -> list[Paper]:
        params = {"q": f'({query}) AND yearPublished>={since.year}',
                  "limit": min(limit, 50)}
        url = "https://api.core.ac.uk/v3/search/works?" + urllib.parse.urlencode(params)
        data = self.http.get_json(self.name, url)
        papers = []
        for it in data.get("results", []):
            published = str(it.get("publishedDate") or "")[:10]
            if len(published) == 10 and published < since.isoformat():
                continue
            papers.append(Paper(
                title=it.get("title") or "",
                authors=[a.get("name", "") for a in it.get("authors", []) if a.get("name")],
                year=_year(it.get("yearPublished")), doi=it.get("doi") or "",
                arxiv_id=it.get("arxivId") or "",
                url=it.get("downloadUrl") or "",
                pdf_url=it.get("downloadUrl") or "",
                venue=(it.get("journals") or [{}])[0].get("title", "")
                      if it.get("journals") else (it.get("publisher") or ""),
                abstract=it.get("abstract") or "",
                type=it.get("documentType") or "",
                cited_by_count=it.get("citationCount") or 0,
                signals={"oa_status": "open", "has_fulltext": bool(it.get("fullText"))},
                sources=[self.name]))
        return [p for p in papers if p.title]


class Zenodo:
    """Zenodo repository — self-archiving possible, trust accordingly."""
    name = "zenodo"

    def __init__(self, http: HttpClient):
        self.http = http

    def search(self, query: str, since: date, limit: int) -> list[Paper]:
        params = {"q": query, "size": min(limit, 50), "type": "publication",
                  "sort": "mostrecent"}
        url = "https://zenodo.org/api/records?" + urllib.parse.urlencode(params)
        data = self.http.get_json(self.name, url)
        papers = []
        for hit in (data.get("hits") or {}).get("hits", []):
            m = hit.get("metadata") or {}
            year = _year(m.get("publication_date"))
            pub_date = str(m.get("publication_date") or "")[:10]
            if len(pub_date) == 10 and pub_date < since.isoformat():
                continue
            if year and year < since.year:
                continue
            papers.append(Paper(
                title=m.get("title") or "",
                authors=[c.get("name", "") for c in m.get("creators", []) if c.get("name")],
                year=year, doi=hit.get("doi") or "",
                url=f"https://zenodo.org/records/{hit.get('id', '')}",
                venue=(m.get("journal") or {}).get("title", ""),
                abstract=_strip_jats(m.get("description") or ""),
                type=(m.get("resource_type") or {}).get("subtype", "publication"),
                keywords=m.get("keywords") or [],
                signals={"oa_status": m.get("access_right", ""),
                         "repository": "Zenodo",
                         "institutions": any(c.get("affiliation")
                                             for c in m.get("creators", []))},
                sources=[self.name]))
        return [p for p in papers if p.title]


class PsyArXiv:
    """PsyArXiv preprints via OSF — psychology-relevant, no peer review."""
    name = "psyarxiv"

    def __init__(self, http: HttpClient):
        self.http = http

    def search(self, query: str, since: date, limit: int) -> list[Paper]:
        terms = [t for t in query.split() if len(t) > 3][:3]
        params = {"filter[provider]": "psyarxiv", "page[size]": min(limit, 50),
                  "sort": "-date_created", "embed": "contributors"}
        if terms:
            params["filter[title][icontains]"] = terms[0]
        url = "https://api.osf.io/v2/preprints/?" + urllib.parse.urlencode(params)
        data = self.http.get_json(self.name, url)
        papers = []
        for it in data.get("data", []):
            a = it.get("attributes") or {}
            created = a.get("date_created") or ""
            if created[:10] < since.isoformat():
                continue
            authors = []
            embeds = ((it.get("embeds") or {}).get("contributors") or {})
            for contrib in embeds.get("data") or []:
                user = ((contrib.get("embeds") or {}).get("users") or {})
                attrs = (user.get("data") or {}).get("attributes") or {}
                name = attrs.get("full_name") or \
                    (contrib.get("attributes") or {}).get(
                        "unregistered_contributor") or ""
                if name:
                    authors.append(name)
            papers.append(Paper(
                title=a.get("title") or "", authors=authors,
                year=_year(created), doi=a.get("doi") or "",
                url=f"https://osf.io/preprints/psyarxiv/{it.get('id', '')}",
                venue="PsyArXiv", abstract=a.get("description") or "",
                type="preprint", keywords=a.get("tags") or [],
                signals={"preprint": True, "oa_status": "open"},
                sources=[self.name]))
        return [p for p in papers if p.title]


class _BioMedRxiv:
    """bioRxiv/medRxiv details API: interval listing, local term filter."""
    server = "biorxiv"
    venue = "bioRxiv"

    def __init__(self, http: HttpClient):
        self.http = http

    def search(self, query: str, since: date, limit: int) -> list[Paper]:
        from datetime import date as _date
        terms = [t.lower() for t in query.split() if len(t) > 3]
        papers, cursor = [], 0
        for _ in range(4):  # bounded scan, honest about it
            url = (f"https://api.biorxiv.org/details/{self.server}/"
                   f"{since.isoformat()}/{_date.today().isoformat()}/{cursor}/json")
            data = self.http.get_json(self.name, url)
            batch = data.get("collection") or []
            if not batch:
                break
            for it in batch:
                hay = (it.get("title", "") + " " + it.get("abstract", "")).lower()
                if terms and not any(t in hay for t in terms):
                    continue
                papers.append(Paper(
                    title=it.get("title") or "",
                    authors=[a.strip() for a in (it.get("authors") or "").split(";")
                             if a.strip()],
                    year=_year(it.get("date")), doi=it.get("doi") or "",
                    url=f"https://doi.org/{it.get('doi', '')}" if it.get("doi") else "",
                    venue=self.venue, abstract=it.get("abstract") or "",
                    type="preprint",
                    signals={"preprint": True, "oa_status": "open",
                             "institutions": bool(it.get("author_corresponding_institution"))},
                    sources=[self.name]))
                if len(papers) >= limit:
                    return papers
            cursor += len(batch)
        return papers


class BioRxiv(_BioMedRxiv):
    name = "biorxiv"
    server = "biorxiv"
    venue = "bioRxiv"


class MedRxiv(_BioMedRxiv):
    name = "medrxiv"
    server = "medrxiv"
    venue = "medRxiv"


ADAPTERS = {cls.name: cls for cls in
            [OpenAlex, Crossref, SemanticScholar, Arxiv, PubMed, EuropePMC,
             DOAJ, CORE, Zenodo, PsyArXiv, BioRxiv, MedRxiv]}


def make_adapters(names: list[str], http: HttpClient) -> dict:
    unknown = [n for n in names if n not in ADAPTERS]
    if unknown:
        raise ValueError(f"unknown sources: {unknown}; known: {sorted(ADAPTERS)}")
    return {n: ADAPTERS[n](http) for n in names}

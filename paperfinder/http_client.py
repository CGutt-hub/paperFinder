"""Polite HTTP for public APIs: per-source throttling, backoff, honest errors.

Rate-limit hygiene (HTTP 429 should not happen in normal operation):
- identifying User-Agent with contact email (polite pools),
- per-source minimum request intervals (arXiv asks for 3 s, Semantic
  Scholar ~1 req/s without a key, PubMed 3 req/s without a key, ...),
- exponential backoff with jitter, honoring Retry-After (seconds or
  HTTP-date); a 429 is only reported as degraded after retries are
  exhausted — a successful retry is just a slow success,
- ETag/Last-Modified revalidation cache within the process.

No fallback data anywhere: a failed request raises SourceError with a
plain-language (German) message and the caller reports the source as
degraded. Empty results are valid results. API keys are never logged:
error messages never contain the query string.
"""
from __future__ import annotations

import json
import random
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

MAX_BYTES = 8 * 1024 * 1024
VERSION = "1.1.0"

# Minimum seconds between two requests to the same source. Deliberately
# at or below each API's documented polite rate.
SOURCE_INTERVALS = {
    "openalex": 0.25,         # polite pool allows ~10 req/s; stay well under
    "crossref": 0.25,         # polite pool; stay well under
    "semanticscholar": 1.1,   # ~1 req/s without a key
    "arxiv": 3.0,             # arXiv asks for one request every 3 seconds
    "pubmed": 0.4,            # NCBI: 3 req/s without key, 10 with
    "europepmc": 0.5,
    "doaj": 0.5,
    "core": 1.0,
    "zenodo": 0.5,
    "psyarxiv": 0.5,
    "biorxiv": 1.0,
    "medrxiv": 1.0,
}
DEFAULT_INTERVAL = 0.5
MAX_BACKOFF_WAIT = 30.0       # never block a poll longer than this per retry

_RATE_LIMIT_HINTS = {
    "openalex": "Tipp: contact_email in der Config setzen (Polite Pool) "
                "oder OPENALEX_API_KEY hinterlegen — ohne beides zählt "
                "jeder Request gegen das geteilte Tagesbudget der IP.",
    "semanticscholar": "Tipp: SEMANTIC_SCHOLAR_API_KEY hinterlegen "
                       "(kostenlos) für ein eigenes Rate-Limit statt des "
                       "geteilten IP-Budgets.",
    "crossref": "Tipp: contact_email in der Config setzen (Polite Pool).",
    "pubmed": "Tipp: contact_email setzen oder NCBI_API_KEY hinterlegen.",
}


class SourceError(Exception):
    def __init__(self, source: str, message: str, status_code: int | None = None):
        super().__init__(f"{source}: {message}")
        self.source = source
        self.message = message
        self.status_code = status_code

    @property
    def rate_limited(self) -> bool:
        return self.status_code == 429


def parse_retry_after(value: str | None, now: datetime | None = None) -> float | None:
    """Retry-After as seconds (delta or HTTP-date); None if unparsable."""
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when is None:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    now = now or datetime.now(timezone.utc)
    return max(0.0, (when - now).total_seconds())


class HttpClient:
    def __init__(self, contact_email: str = "", timeout: float = 30.0,
                 max_retries: int = 3, min_interval: float | None = None,
                 api_keys: dict | None = None, sleep=time.sleep,
                 jitter=lambda: random.uniform(0, 0.5)):
        ua = f"paperFinder/{VERSION}"
        if contact_email:
            ua += f" (mailto:{contact_email})"
        self.user_agent = ua
        self.contact_email = contact_email
        self.timeout = timeout
        self.max_retries = max_retries
        # min_interval overrides the per-source table (tests); None = table.
        self.min_interval = min_interval
        self.api_keys = dict(api_keys or {})
        self._sleep = sleep
        self._jitter = jitter
        self._last_request: dict[str, float] = {}
        self._cache: dict[str, tuple[dict, bytes]] = {}  # url -> (validators, body)

    def _interval(self, source: str) -> float:
        if self.min_interval is not None:
            return self.min_interval
        return SOURCE_INTERVALS.get(source, DEFAULT_INTERVAL)

    def _throttle(self, source: str) -> None:
        wait = self._interval(source) - (time.monotonic() - self._last_request.get(source, 0.0))
        if wait > 0:
            self._sleep(wait)

    def _backoff(self, attempt: int, retry_after: float | None) -> float | None:
        """Seconds to wait before the next attempt, or None to give up now
        (server asked for a longer pause than a poll should block)."""
        if retry_after is not None:
            if retry_after > MAX_BACKOFF_WAIT:
                return None
            return retry_after + self._jitter()
        return min(2 ** attempt * 2.0, MAX_BACKOFF_WAIT) + self._jitter()

    def get(self, source: str, url: str, headers: dict | None = None) -> bytes:
        validators, cached_body = self._cache.get(url, ({}, None))
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            self._throttle(source)
            req = urllib.request.Request(
                url, headers={"User-Agent": self.user_agent,
                              "Accept": "application/json, application/atom+xml, text/xml",
                              **validators, **(headers or {})})
            try:
                self._last_request[source] = time.monotonic()
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    body = resp.read(MAX_BYTES + 1)
                    new_validators = {}
                    if resp.headers.get("ETag"):
                        new_validators["If-None-Match"] = resp.headers["ETag"]
                    if resp.headers.get("Last-Modified"):
                        new_validators["If-Modified-Since"] = resp.headers["Last-Modified"]
                if len(body) > MAX_BYTES:
                    raise SourceError(source, f"Antwort größer als {MAX_BYTES} Bytes, abgelehnt")
                if new_validators:
                    self._cache[url] = (new_validators, body)
                return body
            except urllib.error.HTTPError as e:
                last_exc = e
                if e.code == 304 and cached_body is not None:
                    return cached_body
                if e.code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                    delay = self._backoff(
                        attempt, parse_retry_after(
                            e.headers.get("Retry-After") if e.headers else None))
                    if delay is not None:
                        self._sleep(delay)
                        continue
                raise SourceError(source, self._http_message(source, e.code),
                                  status_code=e.code) from e
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                last_exc = e
                if attempt < self.max_retries:
                    self._sleep(min(2 ** attempt * 2.0, MAX_BACKOFF_WAIT) + self._jitter())
                    continue
                raise SourceError(source, f"Netzwerkfehler: {e}") from e
        raise SourceError(source, f"nach {self.max_retries} Wiederholungen fehlgeschlagen: {last_exc}")

    @staticmethod
    def _http_message(source: str, code: int) -> str:
        if code == 429:
            hint = _RATE_LIMIT_HINTS.get(source, "")
            return ("Rate-Limit erreicht (HTTP 429) — die Quelle bremst gerade; "
                    "Watermark bleibt unverändert, der nächste Lauf versucht es "
                    f"erneut. {hint}").strip()
        if code in (500, 502, 503, 504):
            return (f"Quelle meldet Serverfehler (HTTP {code}) — Watermark bleibt "
                    "unverändert, der nächste Lauf versucht es erneut.")
        return f"HTTP {code} von der Quelle"

    def get_json(self, source: str, url: str, headers: dict | None = None) -> dict:
        body = self.get(source, url, headers)
        try:
            return json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as e:
            raise SourceError(source, f"ungültige JSON-Antwort: {e}") from e

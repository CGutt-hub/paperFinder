"""Polite HTTP for public APIs: size limit, timeout, backoff, honest errors.

No fallback data anywhere: a failed request raises SourceError and the
caller reports the source as degraded. Empty results are valid results.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

MAX_BYTES = 8 * 1024 * 1024
VERSION = "1.0.0"


class SourceError(Exception):
    def __init__(self, source: str, message: str):
        super().__init__(f"{source}: {message}")
        self.source = source
        self.message = message


class HttpClient:
    def __init__(self, contact_email: str = "", timeout: float = 30.0,
                 max_retries: int = 2, min_interval: float = 0.35):
        ua = f"paperFinder/{VERSION}"
        if contact_email:
            ua += f" (mailto:{contact_email})"
        self.user_agent = ua
        self.contact_email = contact_email
        self.timeout = timeout
        self.max_retries = max_retries
        self.min_interval = min_interval
        self._last_request = 0.0

    def get(self, source: str, url: str, headers: dict | None = None) -> bytes:
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            wait = self.min_interval - (time.monotonic() - self._last_request)
            if wait > 0:
                time.sleep(wait)
            req = urllib.request.Request(
                url, headers={"User-Agent": self.user_agent,
                              "Accept": "application/json, application/atom+xml, text/xml",
                              **(headers or {})})
            try:
                self._last_request = time.monotonic()
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    body = resp.read(MAX_BYTES + 1)
                if len(body) > MAX_BYTES:
                    raise SourceError(source, f"response exceeds {MAX_BYTES} bytes, refused")
                return body
            except urllib.error.HTTPError as e:
                last_exc = e
                if e.code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                    retry_after = e.headers.get("Retry-After") if e.headers else None
                    delay = min(float(retry_after), 12.0) if retry_after and retry_after.isdigit() \
                        else min(2 ** attempt * 2.0, 12.0)
                    time.sleep(delay)
                    continue
                raise SourceError(source, f"HTTP {e.code} for {url.split('?')[0]}") from e
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                last_exc = e
                if attempt < self.max_retries:
                    time.sleep(min(2 ** attempt * 2.0, 12.0))
                    continue
                raise SourceError(source, f"network error: {e}") from e
        raise SourceError(source, f"failed after retries: {last_exc}")

    def get_json(self, source: str, url: str, headers: dict | None = None) -> dict:
        body = self.get(source, url, headers)
        try:
            return json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as e:
            raise SourceError(source, f"invalid JSON response: {e}") from e

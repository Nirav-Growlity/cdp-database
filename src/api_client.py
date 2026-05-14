"""
src/api_client.py
Pure httpx-based API client.
After the interceptor discovers the endpoint + headers, this module
paginates through all pages and collects raw records.
No browser, no DOM – just direct HTTP calls.
"""
import csv
import io
import logging
import math
import time
from typing import Any
from urllib.parse import urlparse, parse_qs, urlencode, urlunparse

import httpx
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
    before_sleep_log,
)

from src.config import (
    MAX_RETRIES,
    RATE_LIMIT_DELAY,
    REQUEST_TIMEOUT,
    RETRY_WAIT_MIN,
    RETRY_WAIT_MAX,
)
from src.logger import logger

# ---------------------------------------------------------------------------
# Retry configuration
# ---------------------------------------------------------------------------
_RETRY_EXCEPTIONS = (
    httpx.TimeoutException,
    httpx.NetworkError,
    httpx.RemoteProtocolError,
)

_RETRY_DECORATOR = retry(
    reraise=True,
    stop=stop_after_attempt(MAX_RETRIES),
    wait=wait_exponential(multiplier=1, min=RETRY_WAIT_MIN, max=RETRY_WAIT_MAX),
    retry=retry_if_exception_type(_RETRY_EXCEPTIONS),
    before_sleep=before_sleep_log(logger, logging.WARNING),
)

# ---------------------------------------------------------------------------
# Pagination heuristics
# ---------------------------------------------------------------------------
_PAGE_PARAMS    = ["page", "p", "offset", "start"]
_PERPAGE_PARAMS = ["per_page", "page_size", "limit", "size", "pageSize"]
_TOTAL_KEYS     = [
    "total", "total_count", "count", "totalCount",
    "total_records", "meta", "pagination", "paging",
]


# ---------------------------------------------------------------------------
# Module-level helpers
# ---------------------------------------------------------------------------

def _build_client(headers: dict, cookies: list[dict]) -> httpx.Client:
    """Create a synchronous httpx client with captured headers/cookies."""
    cookie_jar = {c["name"]: c["value"] for c in cookies if c.get("name")}
    # Strip hop-by-hop headers that httpx cannot forward
    _drop = {"content-length", "transfer-encoding", "host", "connection"}
    clean_headers = {k: v for k, v in headers.items() if k.lower() not in _drop}
    return httpx.Client(
        headers=clean_headers,
        cookies=cookie_jar,
        timeout=REQUEST_TIMEOUT,
        follow_redirects=True,
    )


def _extract_total(data: Any) -> int | None:
    """Try to find the total record count from a JSON response."""
    if not isinstance(data, dict):
        return None
    for key in _TOTAL_KEYS:
        val = data.get(key)
        if isinstance(val, int) and val > 0:
            return val
        if isinstance(val, dict):
            # e.g. {"meta": {"total": 1234}}
            for sub in ("total", "count", "totalCount"):
                if isinstance(val.get(sub), int):
                    return val[sub]
    return None


def _extract_records(data: Any) -> list[dict]:
    """Unwrap the list of company records from a JSON response."""
    if isinstance(data, list):
        return [r for r in data if isinstance(r, dict)]
    if isinstance(data, dict):
        for key in ("data", "results", "companies", "organizations",
                    "records", "items", "scores"):
            inner = data.get(key)
            if isinstance(inner, list):
                return [r for r in inner if isinstance(r, dict)]
    return []


def _replace_url_param(url: str, key: str, value: Any) -> str:
    parsed = urlparse(url)
    params = parse_qs(parsed.query, keep_blank_values=True)
    params[key] = [str(value)]
    new_query = urlencode(params, doseq=True)
    return urlunparse(parsed._replace(query=new_query))


def _detect_pagination(
    url: str,
    data: Any,
) -> tuple[str | None, str | None, int | None]:
    """
    Detect pagination parameters from the intercepted URL.
    Returns (page_param, perpage_param, per_page_value).
    """
    parsed   = urlparse(url)
    qs       = parse_qs(parsed.query)

    page_param    = next((p for p in _PAGE_PARAMS    if p in qs), None)
    perpage_param = next((p for p in _PERPAGE_PARAMS if p in qs), None)

    perpage_val: int | None = None
    if perpage_param:
        try:
            perpage_val = int(qs[perpage_param][0])
        except (ValueError, IndexError):
            pass

    return page_param, perpage_param, perpage_val


# ---------------------------------------------------------------------------
# Main API client
# ---------------------------------------------------------------------------

class ApiClient:
    """
    Paginates through the CDP scores API discovered by the interceptor.
    All network calls go through httpx – no browser involved.
    """

    def __init__(
        self,
        api_url:         str,
        method:          str,
        request_headers: dict,
        request_body:    str | None,
        cookies:         list[dict],
        first_payload:   Any,
        year:            int,
        source_url:      str,
    ) -> None:
        self._url    = api_url
        self._method = method.upper()
        self._body   = request_body
        self._client = _build_client(request_headers, cookies)
        self._first  = first_payload
        self._year   = year
        self._source = source_url

    # ------------------------------------------------------------------
    # Public
    # ------------------------------------------------------------------

    def fetch_all_records(
        self,
        progress_tracker=None,
    ) -> tuple[list[dict], list[dict]]:
        """
        Returns (records, failed_entries).
        Fetches page 1 from the already-intercepted first_payload,
        then paginates via httpx for all subsequent pages.
        """
        records: list[dict] = []
        failed:  list[dict] = []

        first_records = _extract_records(self._first)
        if not first_records:
            logger.error("First payload contained no records – verify API response.")
            return records, failed

        records.extend(self._tag(first_records))

        page_param, _, perpage_val = _detect_pagination(self._url, self._first)
        total = _extract_total(self._first)

        logger.info(
            "Year %s | page 1: %d records | total reported: %s",
            self._year, len(first_records), total,
        )

        if not page_param or not total:
            logger.info("No pagination params detected – treating as single-page response.")
            return records, failed

        per_page    = perpage_val or len(first_records) or 1
        total_pages = math.ceil(total / per_page)
        logger.info("Year %s | pages to fetch: %d", self._year, total_pages)

        for page_num in range(2, total_pages + 1):
            if progress_tracker and progress_tracker.is_page_done(self._year, page_num):
                logger.debug("Skipping already-fetched page %d", page_num)
                continue

            time.sleep(RATE_LIMIT_DELAY)

            try:
                page_records = self._fetch_page(page_num, page_param)
                if not page_records:
                    logger.warning("Page %d returned 0 records – stopping early.", page_num)
                    break

                records.extend(self._tag(page_records))
                logger.info(
                    "Year %s | page %d/%d | +%d records | running total: %d",
                    self._year, page_num, total_pages,
                    len(page_records), len(records),
                )

                if progress_tracker:
                    progress_tracker.mark_page_done(self._year, page_num)

            except Exception as exc:
                logger.error("FAILED page %d: %s", page_num, exc)
                failed.append({
                    "year":  self._year,
                    "page":  page_num,
                    "url":   self._url,
                    "error": str(exc),
                })

        return records, failed

    def close(self) -> None:
        self._client.close()

    # ------------------------------------------------------------------
    # CSV download fallback (used when API endpoint is not JSON)
    # ------------------------------------------------------------------

    @staticmethod
    def download_csv(
        url:        str,
        headers:    dict,
        cookies:    list[dict],
        year:       int,
        source_url: str,
    ) -> list[dict]:
        """
        Download a CSV file directly and parse it into a list of dicts.
        Used when the interceptor found a direct download link instead of
        a JSON API endpoint.
        """
        logger.info("Downloading CSV from %s", url)
        client = _build_client(headers, cookies)
        try:
            resp = client.get(url)
            resp.raise_for_status()
            reader  = csv.DictReader(io.StringIO(resp.text))
            records = []
            for row in reader:
                row["reporting_year"] = year
                row["source_url"]     = source_url
                records.append(dict(row))
            logger.info("CSV downloaded: %d rows", len(records))
            return records
        finally:
            client.close()

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    @_RETRY_DECORATOR
    def _fetch_page(self, page_num: int, page_param: str) -> list[dict]:
        paged_url = _replace_url_param(self._url, page_param, page_num)
        resp = self._client.request(self._method, paged_url, content=self._body)
        resp.raise_for_status()
        return _extract_records(resp.json())

    def _tag(self, records: list[dict]) -> list[dict]:
        """Stamp each record with metadata before returning."""
        for rec in records:
            rec.setdefault("reporting_year", self._year)
            rec.setdefault("source_url",     self._source)
        return records

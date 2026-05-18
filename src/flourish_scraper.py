"""
src/flourish_scraper.py
Fetches all CDP score data directly from Flourish's public visualisation.json API.

Discovery process (documented):
  - CDP pages use Next.js App Router with RSC (React Server Components)
  - RSC payload contains Contentful CMS entries with embedCode fields
  - embedCode contains Flourish embed divs with `data-src="visualisation/ID"`
  - Each Flourish visualisation exposes all data at:
      https://public.flourish.studio/visualisation/{ID}/visualisation.json
  - The JSON `data.rows` array contains the full dataset
  - Score columns are SVG icon URLs; score letter is extracted by regex

No browser, no Playwright, no DOM automation.
Two HTTP calls per year: (1) RSC page fetch, (2) Flourish JSON fetch.
"""
import re
import json
import time
from typing import Any

import httpx
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
    before_sleep_log,
)
import logging

from src.config import YEAR_CONFIGS, RATE_LIMIT_DELAY, MAX_RETRIES, REQUEST_TIMEOUT
from src.logger import logger

# ---------------------------------------------------------------------------
# Flourish visualisation IDs per year and table type
# (extracted from RSC payload; update here if CDP refreshes their embeds)
# ---------------------------------------------------------------------------
FLOURISH_TABLES: dict[int, dict[str, str]] = {
    2024: {
        "corporate_a_list":   "24440300",
        "public_scores":      "24439805",
        "cities_a_list":      "23350795",
        "states_regions":     "23350983",
    },
    2025: {
        "corporate_a_list":   "28119907",
        "public_scores":      "28119771",
        "cities_a_list":      "26848103",
        "states_regions":     "26848239",
    },
}

# Score letter extracted from SVG filename pattern:
#   .../Climate-A-Icon-grey-text.svg   -> "A"
#   .../Water-B--Icon-grey-text.svg    -> "B-"
#   (empty string = not scored)
_SCORE_URL_RE = re.compile(
    r'(?:Climate|Water|Forest|Forests)-([A-F](?:-)?)-Icon',
    re.IGNORECASE,
)

_NON_DISCLOSURE_RE = re.compile(
    r"did\s*not\s*disclose|not\s*disclosed|non\s*disclosure|"
    r"undisclosed|not\s*available|no\s*response|not\s*reported",
    re.IGNORECASE,
)

_RETRY_DEC = retry(
    reraise=True,
    stop=stop_after_attempt(MAX_RETRIES),
    wait=wait_exponential(multiplier=1, min=2, max=30),
    retry=retry_if_exception_type((httpx.TimeoutException, httpx.NetworkError)),
    before_sleep=before_sleep_log(logger, logging.WARNING),
)

_RSC_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    # Triggers Next.js App Router to return RSC flight data (structured JSON)
    "RSC": "1",
    "Next-Router-State-Tree": (
        "%5B%22%22%2C%7B%22children%22%3A%5B%22__PAGE__%22%2C%7B%7D%5D%7D%2C"
        "null%2Cnull%2Ctrue%5D"
    ),
    "Accept": "*/*",
}

_FLOURISH_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Referer": "https://cdp.net/",
    "Accept":  "application/json, */*",
}


# ---------------------------------------------------------------------------
# Score parsing
# ---------------------------------------------------------------------------

def _parse_score(value: str) -> str:
    """
    Convert a Flourish cell value to a clean score string.
    - If it is a CDP SVG URL -> extract score letter (e.g. "A", "B-")
    - If it is already a letter -> return as-is
    - Empty / None -> return ""
    """
    if not value:
        return ""
    value = str(value).strip()

    # Non-disclosure text is not a scored grade.
    if _NON_DISCLOSURE_RE.search(value):
        return ""

    # Normalize common filename variants: convert '-minus-' to a double-hyphen
    # so it becomes 'Climate-B--Icon' which the regex will interpret as 'B-'
    value = re.sub(r'(?i)-minus-', '--', value)
    # Collapse long runs of hyphens to at most two so '---' -> '--'
    value = re.sub(r'-{3,}', '--', value)

    # 1) Flourish SVG filename pattern (preferred)
    m = _SCORE_URL_RE.search(value)
    if m:
        return m.group(1)   # e.g. "A" or "B-"

    # Normalize common Unicode hyphen/dash variants to ASCII hyphen
    norm = value.replace('\u2013', '-').replace('\u2014', '-')
    norm = norm.replace('\u2212', '-').replace('\u2010', '-')

    # Remove surrounding whitespace and collapse interior spaces
    compact = re.sub(r"\s+", "", norm)

    # 2) Exact matches like 'A', 'B-', 'C-' (possibly with unicode hyphen)
    m2 = re.fullmatch(r"([A-F])(-)?", compact, re.IGNORECASE)
    if m2:
        letter = m2.group(1).upper()
        return letter + ("-" if m2.group(2) else "")

    # 3) Looser search: find standalone letter tokens only (e.g. "Score: B-")
    # Avoid matching the "D" in words like "Did".
    m3 = re.search(r"\b([A-F])\s*([-\u2010-\u2015\u2212])?\b", value, re.IGNORECASE)
    if m3:
        letter = m3.group(1).upper()
        if m3.group(2):
            return letter + "-"
        return letter

    # 4) Fallback: accept plain-letter if it matches allowed set
    if re.fullmatch(r"[A-DF][-\u2212\u2013\u2014]?$", value.upper()):
        return value.upper().replace('−', '-').replace('–', '-').replace('—', '-')

    return ""


# ---------------------------------------------------------------------------
# RSC discovery (fallback: re-extract IDs from live page)
# ---------------------------------------------------------------------------

def discover_flourish_ids(page_url: str, client: httpx.Client) -> dict[str, str]:
    """
    Fetch the RSC payload and extract all Flourish visualisation IDs with titles.
    Returns {internal_title: viz_id}.
    """
    logger.info("[DISCOVER] Fetching RSC payload from %s", page_url)
    r = client.get(page_url, headers=_RSC_HEADERS, timeout=REQUEST_TIMEOUT)
    r.raise_for_status()

    text = r.text
    sections = re.findall(
        r'"internalTitle"\s*:\s*"([^"]+)"[^}]{0,2000}?"embedCode"\s*:\s*"((?:[^"\\]|\\.)*)"',
        text,
    )

    result: dict[str, str] = {}
    for title, raw_code in sections:
        code = (
            raw_code
            .replace("\\u003c", "<").replace("\\u003e", ">")
            .replace('\\"', '"').replace("\\n", "").replace("\\\\", "\\")
        )
        ids = re.findall(r'visualisation/(\d+)', code)
        if ids:
            result[title] = ids[0]
            logger.info("[DISCOVER]   '%s' -> %s", title, ids[0])

    return result


# ---------------------------------------------------------------------------
# Flourish data fetcher
# ---------------------------------------------------------------------------

@_RETRY_DEC
def _fetch_viz_json(viz_id: str, client: httpx.Client) -> dict:
    url = f"https://public.flourish.studio/visualisation/{viz_id}/visualisation.json"
    logger.info("[FLOURISH] Fetching viz %s ...", viz_id)
    r = client.get(url, headers=_FLOURISH_HEADERS, timeout=60)
    r.raise_for_status()
    return r.json()


def parse_flourish_rows(
    viz_json: dict,
    table_label: str,
    year: int,
    source_url: str,
) -> list[dict]:
    """
    Parse rows from a Flourish visualisation.json into flat dicts.
    Handles both SVG-URL score columns and plain-text score columns.
    """
    data = viz_json.get("data", {})
    rows = data.get("rows", [])

    if not rows:
        logger.warning("[PARSE] No rows in %s", table_label)
        return []

    # First row = headers
    headers = [str(h).strip() for h in rows[0]]
    logger.info("[PARSE] %s | headers: %s | data rows: %d", table_label, headers, len(rows) - 1)

    records = []
    for raw_row in rows[1:]:
        row = list(raw_row) + [""] * max(0, len(headers) - len(raw_row))
        record: dict[str, Any] = {
            "table":          table_label,
            "reporting_year": year,
            "source_url":     source_url,
        }
        for col_idx, header in enumerate(headers):
            cell = str(row[col_idx]).strip() if col_idx < len(row) else ""
            key  = header.lower().replace(" ", "_").replace("/", "_")
            record[key] = cell

        # Normalise company name
        name_key = next(
            (k for k in record if "company" in k or "name" in k or "account" in k),
            None,
        )
        record["company_name"] = record.get(name_key, "").strip()

        # Parse score columns (SVG URL -> letter)
        for header in headers:
            key = header.lower().replace(" ", "_").replace("/", "_")
            raw = record.get(key, "")
            if _SCORE_URL_RE.search(raw) or (
                header.lower() in ("climate", "water", "forests", "forest")
            ):
                score_key = f"{header.lower().replace(' ', '_')}_score"
                record[score_key] = _parse_score(raw)

        if record.get("company_name"):
            records.append(record)

    logger.info("[PARSE] %s | parsed %d records", table_label, len(records))
    return records


# ---------------------------------------------------------------------------
# Main public interface
# ---------------------------------------------------------------------------

def scrape_year(year: int) -> tuple[list[dict], list[dict]]:
    """
    Scrape all CDP score tables for a given year.
    Returns (records, failed_entries).
    """
    source_url = YEAR_CONFIGS[year]
    all_records: list[dict] = []
    failed:      list[dict] = []

    with httpx.Client(follow_redirects=True, timeout=60) as client:

        # Use hardcoded IDs first; fall back to live RSC discovery
        tables = FLOURISH_TABLES.get(year, {})
        if not tables:
            logger.info("[SCRAPE] No hardcoded IDs for %s, discovering from page...", year)
            try:
                discovered = discover_flourish_ids(source_url, client)
                # Map discovered titles to canonical table keys
                for title, viz_id in discovered.items():
                    slug = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")
                    tables[slug] = viz_id
            except Exception as exc:
                logger.error("[SCRAPE] Discovery failed for %s: %s", year, exc)

        if not tables:
            failed.append({"year": year, "page": 0, "url": source_url,
                           "error": "No Flourish visualisation IDs found"})
            return all_records, failed

        for table_label, viz_id in tables.items():
            time.sleep(RATE_LIMIT_DELAY)
            try:
                viz_json = _fetch_viz_json(viz_id, client)
                rows     = parse_flourish_rows(viz_json, table_label, year, source_url)
                all_records.extend(rows)
            except Exception as exc:
                logger.error("[SCRAPE] FAILED %s (viz %s): %s", table_label, viz_id, exc)
                failed.append({
                    "year":  year,
                    "page":  viz_id,
                    "url":   f"https://public.flourish.studio/visualisation/{viz_id}/visualisation.json",
                    "error": str(exc),
                })

    logger.info("[SCRAPE] Year %s | total records: %d | failed: %d",
                year, len(all_records), len(failed))
    return all_records, failed

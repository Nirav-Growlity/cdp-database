"""
src/interceptor.py
Uses Playwright purely as a network-traffic interceptor.
No DOM queries are performed – only request/response event listeners.

Strategy
--------
1. Launch a headless Chromium browser.
2. Navigate to the target CDP scores page.
3. Listen to every fetch/XHR response that returns JSON or a file download.
4. Capture the first response whose JSON payload looks like scores data.
5. Collect page cookies for authenticated httpx replay.
6. Close the browser – the DOM is never touched.
"""
import asyncio
import json
from typing import Any

from playwright.async_api import (
    async_playwright,
    Response,
    Page,
    Error as PlaywrightError,
)

from src.config import PAGE_LOAD_TIMEOUT, INTERCEPT_WAIT
from src.logger import logger


# ---------------------------------------------------------------------------
# Heuristics for identifying a scores payload
# ---------------------------------------------------------------------------
_SCORE_HINT_KEYS = {
    "name", "account_name", "company", "organization",
    "score", "climate", "water", "forest",
    "country", "sector", "industry",
}
_SCORE_HINT_THRESHOLD = 2   # min matching keys required


class InterceptResult:
    """Container for everything captured during the intercept pass."""

    def __init__(self) -> None:
        self.api_url:         str | None        = None
        self.method:          str               = "GET"
        self.request_headers: dict[str, str]    = {}
        self.request_body:    str | None        = None
        self.first_payload:   Any               = None
        self.download_urls:   list[str]         = []
        self.page_cookies:    list[dict]        = []


# ---------------------------------------------------------------------------
# Payload classifier
# ---------------------------------------------------------------------------

def _is_scores_json(data: Any) -> bool:
    """Return True if the decoded JSON looks like a scores payload."""
    if isinstance(data, list) and data:
        sample = data[0]
        if isinstance(sample, dict):
            hits = _SCORE_HINT_KEYS.intersection(k.lower() for k in sample)
            return len(hits) >= _SCORE_HINT_THRESHOLD

    if isinstance(data, dict):
        for wrapper in ("data", "results", "companies", "organizations",
                        "records", "items", "scores"):
            inner = data.get(wrapper)
            if isinstance(inner, list) and inner:
                sample = inner[0]
                if isinstance(sample, dict):
                    hits = _SCORE_HINT_KEYS.intersection(k.lower() for k in sample)
                    if len(hits) >= _SCORE_HINT_THRESHOLD:
                        return True
    return False


# ---------------------------------------------------------------------------
# Main interceptor coroutine
# ---------------------------------------------------------------------------

async def intercept_scores_page(page_url: str) -> InterceptResult:
    """
    Navigate to page_url with Playwright, intercept all network traffic,
    and return the first API call that contains company scores.
    Absolutely no DOM access.
    """
    result = InterceptResult()
    found_event = asyncio.Event()

    async def on_response(response: Response) -> None:
        """Callback fired for every HTTP response - no DOM access."""
        if found_event.is_set():
            return

        try:
            url   = response.url
            req   = response.request
            ctype = (response.headers.get("content-type") or "").lower()

            # Track direct file downloads (CSV / XLSX) as fallback
            lower_url = url.lower()
            if any(lower_url.endswith(ext) for ext in (".csv", ".xlsx", ".xls")):
                logger.info("[INTERCEPT] Download link detected: %s", url)
                result.download_urls.append(url)

            # Only parse JSON responses
            if "json" not in ctype:
                return

            # Skip tiny payloads (feature flags, config pings, etc.)
            content_length = int(response.headers.get("content-length") or 0)
            if 0 < content_length < 500:
                return

            body = await response.body()
            if not body:
                return

            data = json.loads(body)

        except PlaywrightError:
            # Browser was closed while this callback was running – safe to ignore
            return
        except Exception:
            return

        if not _is_scores_json(data):
            return

        # Hit: capture everything needed for httpx replay
        logger.info("[INTERCEPT] Scores API found: %s", url)
        result.api_url         = url
        result.method          = req.method
        result.request_headers = dict(req.headers)
        result.request_body    = req.post_data
        result.first_payload   = data
        found_event.set()

    # Launch browser
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            locale="en-US",
        )
        page: Page = await context.new_page()
        page.on("response", on_response)

        logger.info("[INTERCEPT] Navigating to: %s", page_url)
        try:
            await page.goto(
                page_url,
                timeout=PAGE_LOAD_TIMEOUT,
                wait_until="networkidle",
            )
        except Exception as exc:
            logger.warning("[INTERCEPT] Navigation warning (non-fatal): %s", exc)

        # Wait for the async on_response callbacks to fire
        try:
            await asyncio.wait_for(found_event.wait(), timeout=INTERCEPT_WAIT)
        except asyncio.TimeoutError:
            logger.warning(
                "[INTERCEPT] No scores API detected within %ss for %s",
                INTERCEPT_WAIT, page_url,
            )

        result.page_cookies = await context.cookies()
        await browser.close()

    return result

"""
src/progress.py
Lightweight JSON-based progress tracker for resumable scraping.
"""
import json
from pathlib import Path
from typing import Any

from src.config import PROGRESS_PATH
from src.logger import logger


class ProgressTracker:
    """
    Persists scraping state so a run can resume without re-fetching
    already-processed pages.
    """

    def __init__(self, path: Path = PROGRESS_PATH) -> None:
        self._path = path
        self._state: dict[str, Any] = self._load()

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def mark_page_done(self, year: int, page: int) -> None:
        key = f"{year}_pages"
        self._state.setdefault(key, [])
        if page not in self._state[key]:
            self._state[key].append(page)
        self._save()

    def is_page_done(self, year: int, page: int) -> bool:
        return page in self._state.get(f"{year}_pages", [])

    def set_api_endpoint(self, year: int, endpoint: str, headers: dict) -> None:
        self._state[f"{year}_endpoint"] = endpoint
        self._state[f"{year}_headers"]  = headers
        self._save()

    def get_api_endpoint(self, year: int) -> tuple[str, dict] | tuple[None, None]:
        ep = self._state.get(f"{year}_endpoint")
        hd = self._state.get(f"{year}_headers", {})
        return (ep, hd) if ep else (None, None)

    def set_total_pages(self, year: int, total: int) -> None:
        self._state[f"{year}_total_pages"] = total
        self._save()

    def get_total_pages(self, year: int) -> int | None:
        return self._state.get(f"{year}_total_pages")

    def reset_year(self, year: int) -> None:
        for key in list(self._state):
            if key.startswith(str(year)):
                del self._state[key]
        self._save()
        logger.info("Progress reset for year %s", year)

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _load(self) -> dict:
        if self._path.exists():
            try:
                with self._path.open("r", encoding="utf-8") as fh:
                    return json.load(fh)
            except (json.JSONDecodeError, OSError):
                logger.warning("Corrupt progress file; starting fresh.")
        return {}

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open("w", encoding="utf-8") as fh:
            json.dump(self._state, fh, indent=2)

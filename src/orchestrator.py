"""
src/orchestrator.py
Top-level orchestration for a single year's scrape run.
Coordinates: Flourish Scraper -> Processor -> Exporter -> Progress.
"""
from src.config import YEAR_CONFIGS
from src.flourish_scraper import scrape_year
from src.processor import build_raw_dataframe, build_clean_dataframe
from src.exporter import export_year, export_failed_records
from src.progress import ProgressTracker
from src.logger import logger


class YearScraper:
    """Orchestrates the full pipeline for one reporting year."""

    def __init__(self, year: int, tracker: ProgressTracker) -> None:
        if year not in YEAR_CONFIGS:
            raise ValueError(
                f"Unsupported year {year}. Available: {list(YEAR_CONFIGS)}"
            )
        self._year    = year
        self._url     = YEAR_CONFIGS[year]
        self._tracker = tracker

    def run(self) -> None:
        logger.info("=" * 70)
        logger.info(
            "Starting scrape for year %s | URL: %s", self._year, self._url
        )

        # Step 1: Fetch all records from Flourish (2 HTTP calls per year)
        all_records, all_failed = scrape_year(self._year)

        # Step 2: Process into clean + raw DataFrames
        logger.info("Processing %d raw records...", len(all_records))
        raw_df   = build_raw_dataframe(all_records)
        clean_df = build_clean_dataframe(all_records)

        # Step 3: Export to Excel + CSV
        export_year(
            year         = self._year,
            clean_df     = clean_df,
            raw_df       = raw_df,
            failed_count = len(all_failed),
            source_url   = self._url,
        )
        export_failed_records(all_failed)

        logger.info(
            "Year %s complete | clean=%d raw=%d failed=%d",
            self._year, len(clean_df), len(raw_df), len(all_failed),
        )

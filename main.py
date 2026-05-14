#!/usr/bin/env python
"""
main.py – CDP Autonomous Scraping Agent
========================================
Entry point. Run from the project root:

    python main.py                     # scrape both 2024 and 2025
    python main.py --year 2024         # scrape one year only
    python main.py --year 2025 --reset # clear cached progress and re-scrape

Usage
-----
    python main.py [--year YEAR] [--reset]

Arguments
---------
    --year   INT   Reporting year to scrape (2024 or 2025). Default: both.
    --reset        Clear any saved progress and start from scratch.
"""
import argparse
import sys
from pathlib import Path

# Ensure project root is on the path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from src.config import YEAR_CONFIGS
from src.progress import ProgressTracker
from src.orchestrator import YearScraper
from src.logger import logger


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="CDP autonomous scraping agent",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "--year",
        type=int,
        choices=list(YEAR_CONFIGS.keys()),
        default=None,
        help="Reporting year to scrape. Default: all years.",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Clear cached progress before running.",
    )
    return parser.parse_args()


def main() -> None:
    args   = parse_args()
    years  = [args.year] if args.year else sorted(YEAR_CONFIGS.keys())
    tracker = ProgressTracker()

    logger.info("CDP Scraping Agent starting | years=%s", years)

    for year in years:
        if args.reset:
            tracker.reset_year(year)

        try:
            scraper = YearScraper(year=year, tracker=tracker)
            scraper.run()
        except Exception as exc:
            logger.exception("Unhandled error scraping year %s: %s", year, exc)
            # Continue to the next year rather than aborting entirely
            continue

    logger.info("All done. Check outputs/ directory for results.")


if __name__ == "__main__":
    main()

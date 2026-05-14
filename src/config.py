"""
src/config.py
Central configuration for the CDP scraping agent.
"""
from pathlib import Path

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
BASE_DIR   = Path(__file__).resolve().parent.parent
OUTPUT_DIR = BASE_DIR / "outputs"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# Target pages
# ---------------------------------------------------------------------------
YEAR_CONFIGS = {
    2025: "https://www.cdp.net/en/data/scores",
    2024: "https://cdp.net/en/data/scores-2024",
}

# ---------------------------------------------------------------------------
# HTTP / Playwright settings
# ---------------------------------------------------------------------------
REQUEST_TIMEOUT       = 60          # seconds per httpx request
PAGE_LOAD_TIMEOUT     = 60_000      # ms – Playwright page.goto timeout
NETWORK_IDLE_TIMEOUT  = 15_000      # ms – wait for networkidle after goto
INTERCEPT_WAIT        = 20          # seconds to wait for XHR interception

# Retry policy (tenacity)
MAX_RETRIES           = 5
RETRY_WAIT_MIN        = 2           # seconds
RETRY_WAIT_MAX        = 30          # seconds

# Rate limiting between paginated requests
RATE_LIMIT_DELAY      = 1.5         # seconds between API calls

# ---------------------------------------------------------------------------
# Output filenames
# ---------------------------------------------------------------------------
OUTPUT_FILES = {
    2024: {
        "excel": OUTPUT_DIR / "cdp_2024_master.xlsx",
        "raw_csv": OUTPUT_DIR / "raw_2024.csv",
    },
    2025: {
        "excel": OUTPUT_DIR / "cdp_2025_master.xlsx",
        "raw_csv": OUTPUT_DIR / "raw_2025.csv",
    },
}
SCRAPE_LOG_PATH      = OUTPUT_DIR / "scrape_log.txt"
FAILED_RECORDS_PATH  = OUTPUT_DIR / "failed_records.csv"
PROGRESS_PATH        = OUTPUT_DIR / ".progress.json"   # resumable state

# ---------------------------------------------------------------------------
# Column schema
# ---------------------------------------------------------------------------
CANONICAL_COLUMNS = [
    "company_name",
    "country",
    "sector",
    "industry",
    "climate_score",
    "water_score",
    "forests_score",
    "reporting_year",
    "source_url",
]

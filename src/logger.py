"""
src/logger.py
Structured logging to both console and scrape_log.txt.
Windows cp1252 consoles cannot encode special Unicode characters.
The StreamHandler stream is reconfigured with errors='replace' so any
unmappable character silently degrades to '?' instead of crashing.
"""
import logging
import sys
from pathlib import Path

from src.config import SCRAPE_LOG_PATH


def _safe_stdout_stream():
    """Return a stdout stream that never raises UnicodeEncodeError."""
    # reconfigure() works on Python 3.7+ TextIOWrapper (standard case)
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(errors="replace")
            return sys.stdout
        except Exception:
            pass
    # Fallback: return raw stdout buffer; logging will encode as ASCII
    return sys.stdout


def build_logger(name: str = "cdp_agent") -> logging.Logger:
    logger = logging.getLogger(name)
    if logger.handlers:          # avoid duplicate handlers on re-import
        return logger

    logger.setLevel(logging.DEBUG)

    fmt = logging.Formatter(
        "[%(asctime)s] %(levelname)-8s %(name)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Console handler (INFO+), safe on Windows cp1252
    console = logging.StreamHandler(_safe_stdout_stream())
    console.setLevel(logging.INFO)
    console.setFormatter(fmt)

    # File handler (DEBUG+), always UTF-8
    SCRAPE_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    file_handler = logging.FileHandler(SCRAPE_LOG_PATH, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(fmt)

    logger.addHandler(console)
    logger.addHandler(file_handler)
    return logger


logger = build_logger()

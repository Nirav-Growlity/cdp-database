"""
src/processor.py
Data cleaning and normalization for raw CDP records.
No network activity – pure pandas transforms.
"""
import re
from typing import Any

import pandas as pd

from src.config import CANONICAL_COLUMNS
from src.logger import logger

# ---------------------------------------------------------------------------
# Score validation
# ---------------------------------------------------------------------------
VALID_SCORES = {"A", "A-", "B", "B-", "C", "C-", "D", "D-", "F", "N/A", "-"}

# Mappings from raw key variants -> canonical column names
_COMPANY_KEY_CANDIDATES = [
    "account_name", "name", "company_name", "company", "organization_name",
    "organization", "AccountName", "Name", "CompanyName",
]
_COUNTRY_KEY_CANDIDATES = [
    "country", "Country", "country_name", "CountryName",
    "hq_country", "headquarters_country",
]
_SECTOR_KEY_CANDIDATES = [
    "sector", "Sector", "industry_group", "IndustryGroup", "primary_sector",
]
_INDUSTRY_KEY_CANDIDATES = [
    "industry", "Industry", "sub_industry", "SubIndustry",
    "industry_classification", "primary_industry",
]
_CLIMATE_KEY_CANDIDATES = [
    "climate_score", "climate", "Climate", "ClimateScore",
    "climate_change_score", "ClimateChange",
]
_WATER_KEY_CANDIDATES = [
    "water_score", "water", "Water", "WaterScore",
    "water_security_score", "WaterSecurity",
]
_FORESTS_KEY_CANDIDATES = [
    "forests_score", "forests", "Forests", "ForestsScore",
    "forest_score", "Forest", "deforestation_score",
]


def _first_match(record: dict, candidates: list[str]) -> Any:
    for key in candidates:
        if key in record:
            return record[key]
    return None


def _normalize_score(raw: Any) -> str:
    """Return a canonical score string or empty string."""
    if raw is None:
        return ""
    value = str(raw).strip().upper()
    if value in {"", "NONE", "NULL", "N/A", "-", "NOT SCORED"}:
        return ""
    # Strip surrounding quotes
    value = value.strip("\"'")
    return value if value in VALID_SCORES else value


def _normalize_whitespace(value: Any) -> str:
    if value is None:
        return ""
    text = str(value)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def map_record(raw: dict) -> dict:
    """
    Map a raw API/CSV dict to our canonical schema.
    Preserves unknown keys under their original names so nothing is lost.
    """
    return {
        "company_name":    _normalize_whitespace(_first_match(raw, _COMPANY_KEY_CANDIDATES)),
        "country":         _normalize_whitespace(_first_match(raw, _COUNTRY_KEY_CANDIDATES)),
        "sector":          _normalize_whitespace(_first_match(raw, _SECTOR_KEY_CANDIDATES)),
        "industry":        _normalize_whitespace(_first_match(raw, _INDUSTRY_KEY_CANDIDATES)),
        "climate_score":   _normalize_score(_first_match(raw, _CLIMATE_KEY_CANDIDATES)),
        "water_score":     _normalize_score(_first_match(raw, _WATER_KEY_CANDIDATES)),
        "forests_score":   _normalize_score(_first_match(raw, _FORESTS_KEY_CANDIDATES)),
        "reporting_year":  raw.get("reporting_year", ""),
        "source_url":      raw.get("source_url", ""),
        # Preserve extra fields
        **{
            k: v for k, v in raw.items()
            if k not in ("reporting_year", "source_url")
        },
    }


def build_raw_dataframe(records: list[dict]) -> pd.DataFrame:
    """Create a DataFrame preserving every field exactly as received."""
    if not records:
        return pd.DataFrame()
    df = pd.DataFrame(records)
    # Ensure canonical cols exist (fill missing with "")
    for col in CANONICAL_COLUMNS:
        if col not in df.columns:
            df[col] = ""
    return df


def build_clean_dataframe(records: list[dict]) -> pd.DataFrame:
    """Create a fully normalized DataFrame using the canonical schema."""
    if not records:
        return pd.DataFrame(columns=CANONICAL_COLUMNS)

    mapped = [map_record(r) for r in records]
    df = pd.DataFrame(mapped)

    # Ensure canonical column order, drop fully-empty columns
    canonical_present = [c for c in CANONICAL_COLUMNS if c in df.columns]
    extra_cols = [c for c in df.columns if c not in CANONICAL_COLUMNS]
    df = df[canonical_present + extra_cols]

    before = len(df)
    df.drop_duplicates(
        subset=["company_name", "climate_score", "water_score",
                "forests_score", "reporting_year"],
        keep="first",
        inplace=True,
    )
    after = len(df)
    if before != after:
        logger.info("Removed %d duplicate rows", before - after)

    # Validate scores
    for col in ("climate_score", "water_score", "forests_score"):
        if col in df.columns:
            invalid = df[col][~df[col].isin(VALID_SCORES | {""})]
            if not invalid.empty:
                logger.warning(
                    "Non-standard values in %s: %s",
                    col, invalid.unique().tolist()[:10],
                )

    # Drop rows with no company name at all
    df = df[df["company_name"].str.strip() != ""]
    logger.info("Clean dataset: %d rows", len(df))
    return df.reset_index(drop=True)

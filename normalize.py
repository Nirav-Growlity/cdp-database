"""
normalize.py
============
Normalizes the existing CDP raw CSVs into a single long-format comparison
dataset. Does NOT perform any scraping.

Run:
    C:\\Python312\\python.exe normalize.py
"""
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from openpyxl.utils.dataframe import dataframe_to_rows

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
OUTPUT_DIR = Path("outputs")
RAW_2024   = OUTPUT_DIR / "raw_2024.csv"
RAW_2025   = OUTPUT_DIR / "raw_2025.csv"
OUT_XLSX   = OUTPUT_DIR / "normalized_cdp_scores.xlsx"
OUT_CSV    = OUTPUT_DIR / "normalized_cdp_scores.csv"

SCORE_NUMERIC = {"A": 9, "A-": 8, "B": 7, "B-": 6,
                 "C": 5, "C-": 4, "D": 3, "D-": 2, "F": 1}
VALID_SCORES  = set(SCORE_NUMERIC.keys())

NON_DISCLOSURE_RE = re.compile(
    r"did\s*not\s*disclose|not\s*disclosed|non\s*disclosure|"
    r"undisclosed|not\s*available|no\s*response|not\s*reported",
    re.IGNORECASE,
)

# Themes to melt: raw column -> display theme label
THEME_COLS = {
    "climate_score": "Climate",
    "water_score":   "Water",
    "forests_score": "Forests",
}

# Columns to keep from raw data (besides theme score cols)
KEEP_COLS = ["company_name", "country", "table", "reporting_year"]

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _clean_str(value) -> str:
    if value is None:
        return ""
    try:
        is_na = pd.isna(value)
        # pd.isna on a scalar returns a bool; on a Series it would be ambiguous
        # Use a try/except to handle edge cases gracefully
        if bool(is_na):
            return ""
    except (TypeError, ValueError):
        pass
    return re.sub(r"\s+", " ", str(value)).strip()


def _is_url(value: str) -> bool:
    return value.startswith("http://") or value.startswith("https://")


def _is_valid_score(value: str) -> bool:
    return value in VALID_SCORES


def _is_valid_company_name(value: str) -> bool:
    if not value:
        return False
    name = _clean_str(value)
    if not name:
        return False
    if NON_DISCLOSURE_RE.search(name):
        return False
    # Reject placeholders that are effectively IDs/noise (e.g. "51533").
    if re.fullmatch(r"[\W_\d]+", name):
        return False
    # Require at least one letter in any language.
    return any(ch.isalpha() for ch in name)


def _load_raw(path: Path, year: int) -> pd.DataFrame:
    print(f"Loading {path.name} ...")
    df = pd.read_csv(path, encoding="utf-8-sig", low_memory=False)
    print(f"  Raw shape: {df.shape}")

    # ── 1. Rename columns to canonical names ──────────────────────────
    rename_map = {
        # 2024 cities/states columns
        "final_score":       "score",
        "final_score_score": "score_numeric_raw",
        # 2025 equivalents
        "score_score":       "score_numeric_raw",
        # Country column variants
        "country___area":    "country",
        "country_area":      "country",
        # Name variants (cities table)
        "city":              "company_name",
    }
    df = df.rename(columns={k: v for k, v in rename_map.items() if k in df.columns})

    # ── 1b. Collapse duplicate column names produced by renaming ──────
    # e.g. if both 'country___area' and 'country' existed, renaming
    # leaves two 'country' columns. Keep the first non-empty value.
    if df.columns.duplicated().any():
        df = df.loc[:, ~df.columns.duplicated(keep="first")]
        # For the dropped duplicate columns, back-fill country from the
        # original country___area if country is all blank
        if "country" in df.columns:
            original_country = df["country"].replace("", pd.NA)
            # also try country_area if it was not renamed
            for alt in ("country_area", "country___area"):
                if alt in df.columns and original_country.isna().all():
                    df["country"] = df[alt].fillna("").astype(str)
                    break
            else:
                df["country"] = original_country.fillna("")

    # ── 2. Fill country if missing ─────────────────────────────────────
    if "country" not in df.columns:
        df["country"] = ""

    # Apply non-disclosure guard before dropping any raw text columns.
    for base_col, score_col in (("climate", "climate_score"),
                                ("water", "water_score"),
                                ("forests", "forests_score")):
        if base_col in df.columns and score_col in df.columns:
            text_series = df[base_col].fillna("").astype(str)
            non_disclosure_mask = text_series.str.contains(NON_DISCLOSURE_RE)
            if non_disclosure_mask.any():
                df.loc[non_disclosure_mask, score_col] = ""

    # ── 3. Drop columns we don't need ─────────────────────────────────
    # Drop raw SVG URL columns (climate / water / forests without _score suffix)
    drop_cols = []
    for col in df.columns:
        if col in ("climate", "water", "forests"):
            drop_cols.append(col)
        # Drop any column where >90% of values are URLs
        elif col not in ("source_url",):
            sample = df[col].dropna().astype(str)
            if len(sample) > 0 and sample.apply(_is_url).mean() > 0.9:
                drop_cols.append(col)
        # Drop fully-empty columns (all NaN)
        elif df[col].isna().all():
            drop_cols.append(col)

    df = df.drop(columns=[c for c in drop_cols if c in df.columns], errors="ignore")
    print(f"  After dropping URL/empty cols: {df.shape}")

    # ── 4. Clean string fields (vectorized, no apply()) ───────────────
    import numpy as np
    for col in df.select_dtypes(include="object").columns:
        df[col] = (
            df[col]
            .fillna("")
            .astype(str)
            .str.strip()
            .str.replace(r"\s+", " ", regex=True)
            .replace("nan", "")
        )

    # Non-disclosure labels in raw text columns must not become score "D".
    # If the descriptive column says non-disclosure, blank the parsed score.
    for base_col, score_col in (("climate", "climate_score"),
                                ("water", "water_score"),
                                ("forests", "forests_score")):
        if base_col in df.columns and score_col in df.columns:
            non_disclosure_mask = df[base_col].fillna("").astype(str).str.contains(NON_DISCLOSURE_RE)
            df.loc[non_disclosure_mask, score_col] = ""

    # Remove invalid company names early so they do not flow into category analysis.
    if "company_name" in df.columns:
        before = len(df)
        df = df[df["company_name"].apply(_is_valid_company_name)].copy()
        removed = before - len(df)
        if removed:
            print(f"  Removed {removed} rows with invalid company names")

    df["reporting_year"] = year
    return df


def _melt_to_long(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Convert wide format (one row per company, cols per theme)
    to long format (one row per company per theme).

    Returns (long_df, issues_df).
    """
    id_cols = [c for c in KEEP_COLS if c in df.columns]
    theme_cols_present = {k: v for k, v in THEME_COLS.items() if k in df.columns}

    if not theme_cols_present:
        print("  WARNING: No theme score columns found in this DataFrame")
        return pd.DataFrame(), pd.DataFrame()

    # Melt
    melted = df[id_cols + list(theme_cols_present.keys())].melt(
        id_vars    = id_cols,
        value_vars = list(theme_cols_present.keys()),
        var_name   = "_raw_theme_col",
        value_name = "score_raw",
    )

    # Map raw column name -> display theme label
    melted["theme"] = melted["_raw_theme_col"].map(theme_cols_present)
    melted = melted.drop(columns=["_raw_theme_col"])

    # ── Validation ────────────────────────────────────────────────────
    issues = []

    # Flag blank scores
    blank_mask = melted["score_raw"].apply(lambda v: v == "" or pd.isna(v))
    issues_blank = melted[blank_mask].copy()
    issues_blank["issue"] = "blank_score"
    issues.append(issues_blank)

    # Flag invalid (non-blank, non-standard) scores
    nonblank = melted[~blank_mask].copy()
    invalid_mask = ~nonblank["score_raw"].isin(VALID_SCORES)
    issues_invalid = nonblank[invalid_mask].copy()
    issues_invalid["issue"] = "malformed_score"
    issues.append(issues_invalid)

    # Flag URL values that slipped through
    url_mask = nonblank["score_raw"].apply(_is_url)
    issues_url = nonblank[url_mask].copy()
    issues_url["issue"] = "url_in_score"
    issues.append(issues_url)

    issues_df = pd.concat(issues, ignore_index=True) if issues else pd.DataFrame()

    # ── Keep only valid, non-blank scores ─────────────────────────────
    valid = melted[~blank_mask & melted["score_raw"].isin(VALID_SCORES)].copy()
    valid["score"]         = valid["score_raw"].str.strip()
    valid["score_numeric"] = valid["score"].map(SCORE_NUMERIC)
    valid = valid.drop(columns=["score_raw"])

    # ── Deduplicate ───────────────────────────────────────────────────
    before = len(valid)
    valid = valid.drop_duplicates(
        subset=["company_name", "theme", "reporting_year", "score"],
        keep="first",
    )
    removed = before - len(valid)
    if removed:
        print(f"  Removed {removed} duplicates")

    # ── Column order ──────────────────────────────────────────────────
    ordered = ["company_name", "country", "theme", "score", "score_numeric",
               "table", "reporting_year"]
    valid = valid[[c for c in ordered if c in valid.columns]]
    valid = valid.sort_values(
        ["company_name", "reporting_year", "theme"]
    ).reset_index(drop=True)

    print(f"  Long-format rows: {len(valid)}")
    return valid, issues_df


# ---------------------------------------------------------------------------
# Excel export helpers
# ---------------------------------------------------------------------------
_H_FILL  = PatternFill("solid", fgColor="1F4E79")
_ALT     = PatternFill("solid", fgColor="D6E4F0")
_WHITE   = PatternFill("solid", fgColor="FFFFFF")
_META_F  = PatternFill("solid", fgColor="2E7D32")
_WARN_F  = PatternFill("solid", fgColor="C62828")
_H_FONT  = Font(bold=True, color="FFFFFF", name="Calibri", size=11)
_B_FONT  = Font(name="Calibri", size=10)
_BORDER  = Border(
    left  =Side(style="thin", color="BFBFBF"),
    right =Side(style="thin", color="BFBFBF"),
    top   =Side(style="thin", color="BFBFBF"),
    bottom=Side(style="thin", color="BFBFBF"),
)


def _auto_width(ws) -> None:
    for col in ws.columns:
        w = max((len(str(c.value)) if c.value else 0 for c in col), default=8)
        ws.column_dimensions[get_column_letter(col[0].column)].width = min(w + 3, 60)


def _write_df(ws, df: pd.DataFrame, header_fill=_H_FILL) -> None:
    for r_idx, row in enumerate(dataframe_to_rows(df, index=False, header=True), 1):
        for c_idx, val in enumerate(row, 1):
            cell           = ws.cell(r_idx, c_idx, val)
            cell.font      = _H_FONT if r_idx == 1 else _B_FONT
            cell.border    = _BORDER
            cell.alignment = Alignment(vertical="center", wrap_text=False)
            cell.fill      = header_fill if r_idx == 1 else (_ALT if r_idx % 2 == 0 else _WHITE)
    ws.freeze_panes = "A2"
    if len(df) > 0:
        ws.auto_filter.ref = ws.dimensions


def _write_kv(ws, data: dict, header_fill=_META_F) -> None:
    ws.sheet_view.showGridLines = False
    for c_idx, h in enumerate(["Metric", "Value"], 1):
        cell      = ws.cell(1, c_idx, h)
        cell.font = _H_FONT
        cell.fill = header_fill
        cell.border = _BORDER
    for r, (k, v) in enumerate(data.items(), 2):
        for c, val in enumerate([k, str(v)], 1):
            cell        = ws.cell(r, c, val)
            cell.font   = _B_FONT
            cell.border = _BORDER
            cell.fill   = _ALT if r % 2 == 0 else _WHITE
    ws.column_dimensions["A"].width = 35
    ws.column_dimensions["B"].width = 50


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    print("=" * 60)
    print("CDP Score Normalizer")
    print("=" * 60)

    # ── Load both years ───────────────────────────────────────────────
    df2024_raw = _load_raw(RAW_2024, 2024)
    df2025_raw = _load_raw(RAW_2025, 2025)

    # ── Melt to long format ───────────────────────────────────────────
    print("\nMelting 2024...")
    long2024, issues2024 = _melt_to_long(df2024_raw)

    print("\nMelting 2025...")
    long2025, issues2025 = _melt_to_long(df2025_raw)

    # ── Combine ───────────────────────────────────────────────────────
    combined = pd.concat([long2024, long2025], ignore_index=True)
    all_issues = pd.concat([issues2024, issues2025], ignore_index=True)

    print(f"\nCombined long-format rows : {len(combined):,}")
    print(f"Validation issues logged  : {len(all_issues):,}")

    # ── Summary statistics ────────────────────────────────────────────
    summary = {}
    summary["Run timestamp"]              = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    summary["Total rows (long format)"]   = f"{len(combined):,}"
    summary["Unique companies (2024)"]    = f"{long2024['company_name'].nunique():,}"
    summary["Unique companies (2025)"]    = f"{long2025['company_name'].nunique():,}"

    for yr, df in [(2024, long2024), (2025, long2025)]:
        for theme in ("Climate", "Water", "Forests"):
            sub = df[df["theme"] == theme]
            summary[f"{yr} {theme} records"]   = f"{len(sub):,}"
            summary[f"{yr} {theme} A-listers"] = f"{(sub['score'] == 'A').sum():,}"

    summary["Validation issues total"]    = f"{len(all_issues):,}"

    # ── Score distribution per year ───────────────────────────────────
    for yr, df in [(2024, long2024), (2025, long2025)]:
        dist = df.groupby(["theme", "score"]).size().reset_index(name="count")
        dist = dist.sort_values(["theme", "score"])
        print(f"\nScore distribution {yr}:\n{dist.to_string(index=False)}")

    # ── Export CSV ────────────────────────────────────────────────────
    combined.to_csv(OUT_CSV, index=False, encoding="utf-8-sig")
    print(f"\nCSV saved: {OUT_CSV}")

    # ── Export Excel ──────────────────────────────────────────────────
    wb = Workbook()

    # Sheet 1 - Normalized Scores
    ws1 = wb.active
    ws1.title = "Normalized Scores"
    _write_df(ws1, combined)
    _auto_width(ws1)

    # Sheet 2 - Summary Statistics
    ws2 = wb.create_sheet("Summary Statistics")
    _write_kv(ws2, summary, header_fill=_META_F)

    # Sheet 3 - Validation Issues
    ws3 = wb.create_sheet("Validation Issues")
    if not all_issues.empty:
        # Keep only readable columns
        issue_cols = [c for c in ["company_name", "theme", "score_raw",
                                   "reporting_year", "issue"] if c in all_issues.columns]
        _write_df(ws3, all_issues[issue_cols].head(5000), header_fill=_WARN_F)
        _auto_width(ws3)
    else:
        ws3["A1"] = "No validation issues found."

    # Sheet 4 - Score Reference
    ws4 = wb.create_sheet("Score Reference")
    ref_data = {
        "Score Grade": list(SCORE_NUMERIC.keys()),
        "Numeric Value": list(SCORE_NUMERIC.values()),
        "Band": ["Leadership", "Leadership", "Management", "Management",
                 "Awareness", "Awareness", "Disclosure", "Disclosure", "Non-Scoring"],
    }
    _write_df(ws4, pd.DataFrame(ref_data))
    _auto_width(ws4)

    wb.save(OUT_XLSX)
    print(f"Excel saved: {OUT_XLSX}")
    print("\nDone.")


if __name__ == "__main__":
    main()

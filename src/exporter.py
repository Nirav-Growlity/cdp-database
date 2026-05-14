"""
src/exporter.py
Writes the final outputs:
  - cdp_<year>_master.xlsx  (3 sheets: Clean, Raw, Metadata)
  - raw_<year>.csv
  - failed_records.csv
"""
import csv
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import (
    Font, PatternFill, Alignment, Border, Side
)
from openpyxl.utils import get_column_letter
from openpyxl.utils.dataframe import dataframe_to_rows

from src.config import OUTPUT_FILES, FAILED_RECORDS_PATH, CANONICAL_COLUMNS
from src.logger import logger

# ---------------------------------------------------------------------------
# Colour palette
# ---------------------------------------------------------------------------
_HEADER_FILL  = PatternFill("solid", fgColor="1F4E79")  # dark blue
_ALT_FILL     = PatternFill("solid", fgColor="D6E4F0")  # light blue
_META_FILL    = PatternFill("solid", fgColor="2E7D32")  # dark green
_WHITE_FILL   = PatternFill("solid", fgColor="FFFFFF")
_HEADER_FONT  = Font(bold=True, color="FFFFFF", name="Calibri", size=11)
_BODY_FONT    = Font(name="Calibri", size=10)
_META_FONT    = Font(bold=True, color="FFFFFF", name="Calibri", size=11)
_THIN_BORDER  = Border(
    left=Side(style="thin", color="BFBFBF"),
    right=Side(style="thin", color="BFBFBF"),
    top=Side(style="thin", color="BFBFBF"),
    bottom=Side(style="thin", color="BFBFBF"),
)


def _auto_width(worksheet) -> None:
    """Auto-fit column widths (capped at 60)."""
    for col_cells in worksheet.columns:
        max_len = max(
            (len(str(cell.value)) if cell.value else 0 for cell in col_cells),
            default=10,
        )
        col_letter = get_column_letter(col_cells[0].column)
        worksheet.column_dimensions[col_letter].width = min(max_len + 4, 60)


def _write_df_to_sheet(ws, df: pd.DataFrame, header_fill, header_font) -> None:
    """Write a DataFrame into a worksheet with styled headers and alternating rows."""
    rows = list(dataframe_to_rows(df, index=False, header=True))
    for r_idx, row in enumerate(rows, start=1):
        for c_idx, value in enumerate(row, start=1):
            cell = ws.cell(row=r_idx, column=c_idx, value=value)
            cell.font   = header_font if r_idx == 1 else _BODY_FONT
            cell.border = _THIN_BORDER
            cell.alignment = Alignment(wrap_text=False, vertical="center")
            if r_idx == 1:
                cell.fill = header_fill
            elif r_idx % 2 == 0:
                cell.fill = _ALT_FILL
            else:
                cell.fill = _WHITE_FILL

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions


def _write_metadata_sheet(ws, metadata: dict[str, Any]) -> None:
    """Write a simple key-value metadata sheet."""
    ws.sheet_view.showGridLines = False
    headers = ["Field", "Value"]
    for c_idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=c_idx, value=h)
        cell.font   = _META_FONT
        cell.fill   = _META_FILL
        cell.border = _THIN_BORDER
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for r_idx, (key, val) in enumerate(metadata.items(), start=2):
        for c_idx, v in enumerate([key, str(val)], start=1):
            cell = ws.cell(row=r_idx, column=c_idx, value=v)
            cell.font   = _BODY_FONT
            cell.border = _THIN_BORDER
            cell.fill   = _ALT_FILL if r_idx % 2 == 0 else _WHITE_FILL
            cell.alignment = Alignment(vertical="center")

    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 80


def export_year(
    year: int,
    clean_df: pd.DataFrame,
    raw_df: pd.DataFrame,
    failed_count: int,
    source_url: str,
) -> None:
    """
    Write cdp_<year>_master.xlsx and raw_<year>.csv for a single year.
    """
    paths = OUTPUT_FILES[year]
    excel_path: Path = paths["excel"]
    csv_path:   Path = paths["raw_csv"]
    scrape_ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    # Excel output
    wb = Workbook()

    # Sheet 1 - Cleaned Master
    ws_clean = wb.active
    ws_clean.title = "Cleaned Master Dataset"
    if clean_df.empty:
        ws_clean["A1"] = "No data extracted."
    else:
        _write_df_to_sheet(ws_clean, clean_df, _HEADER_FILL, _HEADER_FONT)
        _auto_width(ws_clean)

    # Sheet 2 - Raw Scraped Data
    ws_raw = wb.create_sheet("Raw Scraped Data")
    if raw_df.empty:
        ws_raw["A1"] = "No raw data."
    else:
        _write_df_to_sheet(ws_raw, raw_df, _HEADER_FILL, _HEADER_FONT)
        _auto_width(ws_raw)

    # Sheet 3 - Scrape Metadata
    ws_meta = wb.create_sheet("Scrape Metadata")
    metadata = {
        "Reporting Year":        year,
        "Scrape Timestamp":      scrape_ts,
        "Source URL":            source_url,
        "Total Clean Records":   len(clean_df),
        "Total Raw Records":     len(raw_df),
        "Failed Pages/Records":  failed_count,
        "Duplicate Rows Removed": len(raw_df) - len(clean_df) if not raw_df.empty else 0,
        "Canonical Columns":     ", ".join(CANONICAL_COLUMNS),
    }
    _write_metadata_sheet(ws_meta, metadata)

    wb.save(excel_path)
    logger.info("[EXPORT] Excel saved: %s", excel_path)

    # Raw CSV output
    if not raw_df.empty:
        raw_df.to_csv(csv_path, index=False, encoding="utf-8-sig")
        logger.info("[EXPORT] Raw CSV saved: %s", csv_path)


def export_failed_records(failed: list[dict]) -> None:
    """Append any failed scrape entries to failed_records.csv."""
    if not failed:
        return
    FAILED_RECORDS_PATH.parent.mkdir(parents=True, exist_ok=True)
    write_header = not FAILED_RECORDS_PATH.exists()
    with FAILED_RECORDS_PATH.open("a", newline="", encoding="utf-8") as fh:
        fieldnames = ["year", "page", "url", "error", "timestamp"]
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        if write_header:
            writer.writeheader()
        ts = datetime.now(timezone.utc).isoformat()
        for entry in failed:
            entry["timestamp"] = ts
            writer.writerow({k: entry.get(k, "") for k in fieldnames})
    logger.info("Failed records logged: %s", FAILED_RECORDS_PATH)

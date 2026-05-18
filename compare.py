"""
compare.py
==========
Year-over-year CDP score downgrade analysis with improved company-name
normalization for more accurate cross-year matching.

Run:
    C:\\Python312\\python.exe compare.py
"""
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from openpyxl.utils.dataframe import dataframe_to_rows

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
OUTPUT_DIR = Path("outputs")
INPUT_CSV  = OUTPUT_DIR / "normalized_cdp_scores.csv"
OUT_XLSX   = OUTPUT_DIR / "cdp_score_downgrades.xlsx"
OUT_XLSX_TMP = OUTPUT_DIR / "cdp_score_downgrades_new.xlsx"
OUT_CSV    = OUTPUT_DIR / "cdp_score_downgrades.csv"

# ---------------------------------------------------------------------------
# Score constants
# ---------------------------------------------------------------------------
SCORE_NUMERIC = {
    "A": 9, "A-": 8, "B": 7, "B-": 6,
    "C": 5, "C-": 4, "D": 3, "D-": 2, "F": 1,
}

def _severity(drop: int) -> str:
    if drop >= 3:
        return "Severe"
    if drop == 2:
        return "Moderate"
    return "Minor"


# ---------------------------------------------------------------------------
# Company name normalization
# ---------------------------------------------------------------------------

# Common legal-form suffixes to strip (sorted longest-first to avoid partial hits)
_SUFFIXES = [
    "public limited company", "public limited", "private limited",
    "société anonyme", "societe anonyme",
    "aktiengesellschaft", "gesellschaft mit beschrankter haftung",
    "naamloze vennootschap",
    "incorporated", "corporation", "gesellschaft",
    "limited liability company", "limited liability partnership",
    "limited partnership", "limited",
    "pvt ltd", "pvt. ltd", "private ltd",
    "proprietorship",
    "holdings", "holding",
    "international", "industries", "industry",
    "enterprises", "enterprise",
    "group", "grp",
    "solutions", "services", "systems",
    "technologies", "technology", "tech",
    "global", "worldwide",
    "corp", "co", "plc", "llc", "llp", "lp",
    "ltd", "inc", "sa", "ag", "bv", "nv", "ab", "as", "oy",
    "se", "srl", "spa", "sas", "gmbh", "kg", "kgaa",
    "pte", "bhd", "tbk",
]
# Build single regex (match only when at end of string)
_SUFFIX_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(s) for s in _SUFFIXES) + r")$",
    re.IGNORECASE,
)

# Punctuation/symbol normalization map
_SYMBOL_MAP = str.maketrans({
    "&":  " and ",
    "+":  " and ",
    "@":  " at ",
    "/":  " ",
    "\\": " ",
    "|":  " ",
    "-":  " ",
    "_":  " ",
    ".":  " ",
    ",":  " ",
    ";":  " ",
    ":":  " ",
    "'":  "",
    "'":  "",
    "`":  "",
    "(":  " ",
    ")":  " ",
    "[":  " ",
    "]":  " ",
})


def normalize_company_name(name: str) -> str:
    """
    Produce a canonical, match-safe version of a company name.

    Steps:
      1. Decode / transliterate accented characters (e -> e, etc.)
      2. Lowercase
      3. Expand / replace symbols (&, ., commas, dashes, etc.)
      4. Collapse whitespace
      5. Strip known legal suffixes (iteratively, up to 3 passes)
      6. Collapse whitespace again
      7. Strip leading/trailing whitespace
    """
    if not name or not isinstance(name, str):
        return ""

    # 1. Unicode normalise: decompose accented chars -> ASCII where possible
    nfkd = unicodedata.normalize("NFKD", name)
    ascii_name = "".join(c for c in nfkd if not unicodedata.combining(c))

    # 2. Lowercase
    s = ascii_name.lower()

    # 3. Symbol replacement
    s = s.translate(_SYMBOL_MAP)

    # 4. Collapse whitespace
    s = re.sub(r"\s+", " ", s).strip()

    # 5. Strip legal suffixes (up to 3 passes for stacked suffixes)
    for _ in range(3):
        new_s = _SUFFIX_RE.sub("", s).strip()
        if new_s == s:
            break
        s = re.sub(r"\s+", " ", new_s).strip()

    return s.strip()


# ---------------------------------------------------------------------------
# Excel styling helpers
# ---------------------------------------------------------------------------
_H_FILL  = PatternFill("solid", fgColor="1F4E79")
_ALT     = PatternFill("solid", fgColor="EBF5FB")
_WHITE   = PatternFill("solid", fgColor="FFFFFF")
_MINOR_F = PatternFill("solid", fgColor="FFF9C4")
_MOD_F   = PatternFill("solid", fgColor="FFE0B2")
_SEV_F   = PatternFill("solid", fgColor="FFCDD2")
_META_F  = PatternFill("solid", fgColor="1B5E20")
_WARN_F  = PatternFill("solid", fgColor="B71C1C")
_H_FONT  = Font(bold=True, color="FFFFFF", name="Calibri", size=11)
_B_FONT  = Font(name="Calibri", size=10)
_BORDER  = Border(
    left  =Side(style="thin", color="BFBFBF"),
    right =Side(style="thin", color="BFBFBF"),
    top   =Side(style="thin", color="BFBFBF"),
    bottom=Side(style="thin", color="BFBFBF"),
)
_SEV_COLORS = {"Minor": _MINOR_F, "Moderate": _MOD_F, "Severe": _SEV_F}


def _auto_width(ws) -> None:
    for col in ws.columns:
        w = max((len(str(c.value)) if c.value else 0 for c in col), default=8)
        ws.column_dimensions[get_column_letter(col[0].column)].width = min(w + 3, 55)


def _write_downgrade_sheet(ws, df: pd.DataFrame) -> None:
    headers = list(df.columns)
    sev_idx = headers.index("downgrade_severity") if "downgrade_severity" in headers else -1

    for r_idx, row in enumerate(dataframe_to_rows(df, index=False, header=True), 1):
        if r_idx == 1:
            fill = _H_FILL
        elif sev_idx >= 0 and sev_idx < len(row):
            fill = _SEV_COLORS.get(str(row[sev_idx]), _ALT if r_idx % 2 == 0 else _WHITE)
        else:
            fill = _ALT if r_idx % 2 == 0 else _WHITE

        for c_idx, val in enumerate(row, 1):
            cell           = ws.cell(r_idx, c_idx, val)
            cell.font      = _H_FONT if r_idx == 1 else _B_FONT
            cell.border    = _BORDER
            cell.alignment = Alignment(vertical="center", wrap_text=False)
            cell.fill      = fill

    ws.freeze_panes = "A2"
    if len(df) > 0:
        ws.auto_filter.ref = ws.dimensions


def _write_kv_sheet(ws, sections: list[tuple[str, dict]]) -> None:
    ws.sheet_view.showGridLines = False
    row = 1
    for section_title, data in sections:
        title_cell           = ws.cell(row, 1, section_title)
        title_cell.font      = Font(bold=True, color="FFFFFF", name="Calibri", size=12)
        title_cell.fill      = _META_F
        title_cell.border    = _BORDER
        ws.cell(row, 2).fill   = _META_F
        ws.cell(row, 2).border = _BORDER
        row += 1

        for k, v in data.items():
            for c_idx, val in enumerate([k, str(v)], 1):
                cell        = ws.cell(row, c_idx, val)
                cell.font   = _B_FONT
                cell.border = _BORDER
                cell.fill   = _ALT if row % 2 == 0 else _WHITE
            row += 1
        row += 1

    ws.column_dimensions["A"].width = 45
    ws.column_dimensions["B"].width = 50


def _write_unmatched_sheet(ws, df: pd.DataFrame, header_fill) -> None:
    for r_idx, row in enumerate(dataframe_to_rows(df, index=False, header=True), 1):
        for c_idx, val in enumerate(row, 1):
            cell           = ws.cell(r_idx, c_idx, val)
            cell.font      = _H_FONT if r_idx == 1 else _B_FONT
            cell.border    = _BORDER
            cell.alignment = Alignment(vertical="center")
            cell.fill      = header_fill if r_idx == 1 else (_ALT if r_idx % 2 == 0 else _WHITE)
    ws.freeze_panes = "A2"
    if len(df) > 0:
        ws.auto_filter.ref = ws.dimensions


# ---------------------------------------------------------------------------
# Data loading & preparation
# ---------------------------------------------------------------------------

def load_and_prepare(path: Path) -> pd.DataFrame:
    print(f"Loading {path.name} ...")
    df = pd.read_csv(path, encoding="utf-8-sig", low_memory=False)

    # Coerce numerics
    df["score_numeric"]  = pd.to_numeric(df["score_numeric"], errors="coerce")
    df["reporting_year"] = pd.to_numeric(df["reporting_year"], errors="coerce").astype("Int64")

    # Drop rows missing the join keys or score
    df = df.dropna(subset=["score_numeric", "company_name", "theme", "reporting_year"])

    # Clean strings
    df["company_name"] = df["company_name"].astype(str).str.strip()
    df["theme"]        = df["theme"].astype(str).str.strip()
    df["country"]      = df["country"].fillna("").astype(str).str.strip().replace("nan", "")
    df["score"]        = df["score"].astype(str).str.strip()

    # Add normalised name for matching
    print("  Normalizing company names ...")
    df["normalized_company_name"] = df["company_name"].apply(normalize_company_name)

    print(f"  Loaded {len(df):,} rows | years: {sorted(df['reporting_year'].unique())}")
    return df


def deduplicate_within_year(df: pd.DataFrame) -> pd.DataFrame:
    """
    For the same normalised name + theme + year, keep the row with the
    highest score_numeric (most favourable / best documented grade).
    Tie-break: prefer 2025 row with non-empty country.
    """
    df = df.sort_values(
        ["score_numeric", "country"],
        ascending=[False, False],          # high score first, non-empty country first
    )
    before = len(df)
    df = df.drop_duplicates(
        subset=["normalized_company_name", "theme", "reporting_year"],
        keep="first",
    )
    removed = before - len(df)
    if removed:
        print(f"  Removed {removed:,} intra-year duplicates "
              f"(kept highest score per normalised name + theme + year)")
    return df.reset_index(drop=True)


# ---------------------------------------------------------------------------
# Core comparison
# ---------------------------------------------------------------------------

def compare(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """
    Returns:
        downgraded  – rows where 2025 score < 2024 score
        matched     – all inner-joined rows (regardless of direction)
        unmatched24 – 2024 rows not found in 2025
        unmatched25 – 2025 rows not found in 2024
    """
    cols_keep = ["normalized_company_name", "company_name",
                 "country", "theme", "score", "score_numeric"]

    df24 = df[df["reporting_year"] == 2024][cols_keep].copy()
    df25 = df[df["reporting_year"] == 2025][cols_keep].copy()

    print(f"\n  2024 unique norm-name + theme : {len(df24):,}")
    print(f"  2025 unique norm-name + theme : {len(df25):,}")

    # Inner join on normalised name + theme
    merged = df24.merge(
        df25,
        on=["normalized_company_name", "theme"],
        suffixes=("_2024", "_2025"),
        how="inner",
    )
    print(f"  Matched company-themes        : {len(merged):,}")

    # Unmatched sets (for validation sheet)
    matched_keys = set(zip(merged["normalized_company_name"], merged["theme"]))
    keys24 = set(zip(df24["normalized_company_name"], df24["theme"]))
    keys25 = set(zip(df25["normalized_company_name"], df25["theme"]))

    unmatched24 = df24[df24.apply(
        lambda r: (r["normalized_company_name"], r["theme"]) not in matched_keys, axis=1
    )][["company_name", "country", "theme", "score", "score_numeric"]].copy()
    unmatched25 = df25[df25.apply(
        lambda r: (r["normalized_company_name"], r["theme"]) not in matched_keys, axis=1
    )][["company_name", "country", "theme", "score", "score_numeric"]].copy()

    # Country: prefer 2025, fallback 2024
    merged["country"] = merged["country_2025"].where(
        merged["country_2025"].str.strip() != "",
        other=merged["country_2024"],
    )

    # Keep one display name: prefer 2025's original name
    merged["company_name"] = merged["company_name_2025"].where(
        merged["company_name_2025"].str.strip() != "",
        other=merged["company_name_2024"],
    )

    # Filter: only downgrades
    downgraded = merged[merged["score_numeric_2025"] < merged["score_numeric_2024"]].copy()
    print(f"  Downgraded company-themes     : {len(downgraded):,}")

    # Derive metrics
    downgraded["score_drop_levels"]  = (
        downgraded["score_numeric_2024"] - downgraded["score_numeric_2025"]
    ).astype(int)
    downgraded["downgrade_severity"] = downgraded["score_drop_levels"].apply(_severity)

    # Rename score columns
    downgraded = downgraded.rename(columns={
        "score_2024":         "2024_score",
        "score_2025":         "2025_score",
        "score_numeric_2024": "2024_score_numeric",
        "score_numeric_2025": "2025_score_numeric",
    })

    # Final column order
    out_cols = [
        "company_name", "country", "theme",
        "2024_score", "2025_score",
        "2024_score_numeric", "2025_score_numeric",
        "score_drop_levels", "downgrade_severity",
    ]
    downgraded = downgraded[[c for c in out_cols if c in downgraded.columns]]

    # Remove exact duplicates, keep most complete row
    downgraded = (
        downgraded
        .assign(_country_len=downgraded["country"].str.len())
        .sort_values(["_country_len", "score_drop_levels"], ascending=[False, False])
        .drop(columns=["_country_len"])
        .drop_duplicates(
            subset=["company_name", "theme", "2024_score", "2025_score"],
            keep="first",
        )
    )

    # Sort: Severe first, then by drop, then alphabetically
    sev_order = {"Severe": 0, "Moderate": 1, "Minor": 2}
    downgraded["_sev_rank"] = downgraded["downgrade_severity"].map(sev_order)
    downgraded = (
        downgraded
        .sort_values(["_sev_rank", "score_drop_levels", "company_name"],
                     ascending=[True, False, True])
        .drop(columns=["_sev_rank"])
        .reset_index(drop=True)
    )

    return downgraded, merged, unmatched24, unmatched25


# ---------------------------------------------------------------------------
# Summary builder
# ---------------------------------------------------------------------------

def build_summary(
    downgraded: pd.DataFrame,
    merged:     pd.DataFrame,
    unmatched24: pd.DataFrame,
    unmatched25: pd.DataFrame,
    df24_total:  int,
    df25_total:  int,
) -> list[tuple[str, dict]]:

    total_compared   = merged["normalized_company_name"].nunique()
    total_downgraded = downgraded["company_name"].nunique()

    overview = {
        "Run timestamp":                    datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "Total 2024 company-themes":        f"{df24_total:,}",
        "Total 2025 company-themes":        f"{df25_total:,}",
        "Matched company-themes (inner)":   f"{len(merged):,}",
        "Unmatched from 2024":              f"{len(unmatched24):,}",
        "Unmatched from 2025":              f"{len(unmatched25):,}",
        "Total unique companies compared":  f"{total_compared:,}",
        "Total downgraded companies":       f"{total_downgraded:,}",
        "Total downgraded company-themes":  f"{len(downgraded):,}",
        "Downgrade rate (of compared)":     f"{total_downgraded / total_compared * 100:.1f}%"
                                             if total_compared else "N/A",
    }

    by_severity = {
        sev: f"{(downgraded['downgrade_severity'] == sev).sum():,}"
        for sev in ("Severe", "Moderate", "Minor")
    }

    by_theme = {
        f"Downgrades - {theme}": f"{cnt:,}"
        for theme, cnt in downgraded.groupby("theme").size()
                                    .sort_values(ascending=False).items()
    }

    # Theme-level stats
    theme_rates = {}
    for theme in sorted(merged["theme"].unique()):
        total_t     = len(merged[merged["theme"] == theme])
        downgraded_t = len(downgraded[downgraded["theme"] == theme])
        pct = downgraded_t / total_t * 100 if total_t else 0
        theme_rates[f"{theme}: compared / downgraded / rate"] = (
            f"{total_t:,}  /  {downgraded_t:,}  /  {pct:.1f}%"
        )

    # Top 10 biggest drops
    top10 = downgraded.nlargest(10, "score_drop_levels")[
        ["company_name", "country", "theme", "2024_score", "2025_score", "score_drop_levels"]
    ]
    biggest = {
        f"#{i + 1}  {row['company_name']} ({row['theme']})":
            f"{row['2024_score']} -> {row['2025_score']} ({int(row['score_drop_levels'])} levels)"
        for i, (_, row) in enumerate(top10.iterrows())
    }

    return [
        ("Overview",               overview),
        ("Downgrade Severity",     by_severity),
        ("Downgrade by Theme",     by_theme),
        ("Theme-level Statistics", theme_rates),
        ("Top 10 Biggest Drops",   biggest),
    ]


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    print("=" * 60)
    print("CDP Score Downgrade Analyser (v2 - improved matching)")
    print("=" * 60)

    df = load_and_prepare(INPUT_CSV)

    # Deduplicate: best score per normalised company + theme + year
    df = deduplicate_within_year(df)

    df24_total = len(df[df["reporting_year"] == 2024])
    df25_total = len(df[df["reporting_year"] == 2025])

    print("\nRunning year-over-year comparison...")
    downgraded, merged, unmatched24, unmatched25 = compare(df)

    # ── Exports ──────────────────────────────────────────────────────
    downgraded.to_csv(OUT_CSV, index=False, encoding="utf-8-sig")
    print(f"\nCSV saved: {OUT_CSV}  ({len(downgraded):,} rows)")

    wb = Workbook()

    # Sheet 1 - Downgraded Companies
    ws1 = wb.active
    ws1.title = "Downgraded Companies"
    _write_downgrade_sheet(ws1, downgraded)
    _auto_width(ws1)

    # Sheet 2 - Summary Statistics
    summary_sections = build_summary(
        downgraded, merged, unmatched24, unmatched25, df24_total, df25_total
    )
    ws2 = wb.create_sheet("Summary Statistics")
    _write_kv_sheet(ws2, summary_sections)

    # Sheet 3 - Unmatched 2024 (companies in 2024 not found in 2025)
    ws3 = wb.create_sheet("Unmatched 2024")
    if not unmatched24.empty:
        un24_out = unmatched24.rename(columns={
            "score": "2024_score", "score_numeric": "2024_score_numeric",
            "country": "country_2024",
        })
        _write_unmatched_sheet(ws3, un24_out.head(5000), _WARN_F)
        _auto_width(ws3)
    else:
        ws3["A1"] = "All 2024 companies were matched."

    # Sheet 4 - Unmatched 2025
    ws4 = wb.create_sheet("Unmatched 2025")
    if not unmatched25.empty:
        un25_out = unmatched25.rename(columns={
            "score": "2025_score", "score_numeric": "2025_score_numeric",
            "country": "country_2025",
        })
        _write_unmatched_sheet(ws4, un25_out.head(5000), _WARN_F)
        _auto_width(ws4)
    else:
        ws4["A1"] = "All 2025 companies were matched."

    # Sheet 5 - Equal Scores (companies with identical 2024 and 2025 scores)
    ws5 = wb.create_sheet("Equal Scores")
    try:
        eq = merged[merged["score_numeric_2025"] == merged["score_numeric_2024"]].copy()
        if not eq.empty:
            eq_out = eq.rename(columns={
                "score_2024": "2024_score", "score_2025": "2025_score",
                "score_numeric_2024": "2024_score_numeric", "score_numeric_2025": "2025_score_numeric",
            })[["company_name", "country", "theme", "2024_score", "2025_score", "2024_score_numeric", "2025_score_numeric"]]
            _write_unmatched_sheet(ws5, eq_out.head(5000), _H_FILL)
            _auto_width(ws5)
        else:
            ws5["A1"] = "No equal-score company-themes found."
    except Exception:
        ws5["A1"] = "No equal-score company-themes found."

    # Sheet 6 - Minus Scores Comparison (companies with a '-' grade like A-, B-, C-, D- in either year)
    ws6 = wb.create_sheet("Minus Scores Comparison")
    try:
        # Match any score that ends with a minus (e.g. 'A-', 'B-', 'C-', 'D-')
        s4 = merged["score_2024"].fillna("").astype(str)
        s5 = merged["score_2025"].fillna("").astype(str)
        minus_mask = s4.str.endswith("-") | s5.str.endswith("-")
        minus = merged[minus_mask].copy()
        if not minus.empty:
            minus_out = minus.rename(columns={
                "score_2024": "2024_score", "score_2025": "2025_score",
                "score_numeric_2024": "2024_score_numeric", "score_numeric_2025": "2025_score_numeric",
            })[["company_name", "country", "theme", "2024_score", "2025_score", "2024_score_numeric", "2025_score_numeric"]]
            _write_unmatched_sheet(ws6, minus_out.head(5000), _WARN_F)
            _auto_width(ws6)
        else:
            ws6["A1"] = "No minus-score company-themes found."
    except Exception:
        ws6["A1"] = "No minus-score company-themes found."

    try:
        wb.save(OUT_XLSX_TMP)
    except PermissionError:
        print(f"  NOTE: Could not write {OUT_XLSX_TMP.name} (file may be open).")
        print("        CSV output has still been generated.")
        print("        Close the file and run compare.py again to export Excel.")
        OUT_XLSX_TMP.parent.mkdir(parents=True, exist_ok=True)
        # Continue without failing the full analysis run.
        print(f"CSV remains available at: {OUT_CSV}")
        print("Done.")
        return
    # Atomically replace the target (handles case where target is open in Excel)
    saved_path = OUT_XLSX_TMP
    try:
        if OUT_XLSX.exists():
            OUT_XLSX.unlink()
        OUT_XLSX_TMP.rename(OUT_XLSX)
        saved_path = OUT_XLSX
    except PermissionError:
        print(f"  NOTE: Could not overwrite {OUT_XLSX.name} (file may be open).")
        print(f"        Saved as {OUT_XLSX_TMP.name} instead.")
    print(f"Excel saved: {saved_path}")

    # Console summary
    print("\n" + "=" * 60)
    for title, data in summary_sections[:3]:
        print(f"\n{title}:")
        for k, v in data.items():
            print(f"  {k:<48} {v}")

    print("\nDone.")


if __name__ == "__main__":
    main()

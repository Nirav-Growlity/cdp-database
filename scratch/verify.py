import pandas as pd, sys

df = pd.read_csv("outputs/cdp_score_downgrades.csv", encoding="utf-8-sig")
sys.stdout.buffer.write(f"Shape: {df.shape}\n".encode())
sys.stdout.buffer.write(b"\nTop 8 rows (sorted Severe first):\n")
sys.stdout.buffer.write(df.head(8).to_string().encode("utf-8", errors="replace"))
sys.stdout.buffer.write(b"\n\nSanity check (0 violations = correct):\n")
fails = df[df["2025_score_numeric"] >= df["2024_score_numeric"]]
sys.stdout.buffer.write(f"  Violations: {len(fails)}\n".encode())
sys.stdout.buffer.write(b"\nSeverity distribution:\n")
dist = df.groupby(["downgrade_severity", "score_drop_levels"]).size().reset_index(name="count")
sys.stdout.buffer.write(dist.to_string(index=False).encode("utf-8"))
sys.stdout.buffer.write(b"\n\nFile sizes:\n")
import pathlib
for f in ["cdp_score_downgrades.xlsx", "cdp_score_downgrades.csv"]:
    sz = pathlib.Path(f"outputs/{f}").stat().st_size
    sys.stdout.buffer.write(f"  {f}: {sz:,} bytes\n".encode())

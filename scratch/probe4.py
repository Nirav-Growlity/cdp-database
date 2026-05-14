"""
scratch/probe4.py - Parse the RSC flight data and find where the scores
table widget is embedded. Dump the full RSC payload to a file for analysis.
"""
import re
import sys
import json
import httpx

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "RSC": "1",
    "Next-Router-State-Tree": (
        "%5B%22%22%2C%7B%22children%22%3A%5B%22__PAGE__%22%2C%7B%7D%5D%7D%2C"
        "null%2Cnull%2Ctrue%5D"
    ),
}

client = httpx.Client(follow_redirects=True, timeout=60)

for year, url in [
    (2024, "https://cdp.net/en/data/scores-2024"),
    (2025, "https://www.cdp.net/en/data/scores"),
]:
    print(f"\n{'='*60}\nYear {year}: {url}")
    r = client.get(url, headers=HEADERS)
    print(f"Status: {r.status_code}  |  Bytes: {len(r.content)}")

    text = r.text

    # Save full RSC payload
    out = f"scratch/rsc_{year}.txt"
    with open(out, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"Saved to {out}")

    # Look for table / scores widget markers
    for keyword in ["ScoreTable", "scoreTable", "CompanyScores", "companyScores",
                     "tableauViz", "tableau", "iframe", "embed", "airtable",
                     "accountName", "account_name", "company_name",
                     "climateScore", "climate_score", "forestScore",
                     "\"score\":", "\"Score\":", "'score':"]:
        count = text.lower().count(keyword.lower())
        if count > 0:
            idx = text.lower().find(keyword.lower())
            print(f"  Keyword '{keyword}': {count}x | first at {idx}")
            print(f"    Context: {text[max(0,idx-100):idx+200][:250]}")
            print()

client.close()

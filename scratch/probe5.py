"""
scratch/probe5.py - Extract ALL Flourish embed IDs from RSC payload
and fetch raw data from Flourish's public data API.
"""
import re
import json
import sys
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
    print(f"\n{'='*60}\nYear {year}")
    r = client.get(url, headers=HEADERS)
    text = r.text

    # Extract all embedCode field values
    embed_codes = re.findall(r'"embedCode"\s*:\s*"((?:[^"\\]|\\.)*)"', text)
    print(f"Total embedCodes found: {len(embed_codes)}")

    # Also extract internalTitle alongside embedCode
    sections = re.findall(
        r'"internalTitle"\s*:\s*"([^"]+)"[^}]*?"embedCode"\s*:\s*"((?:[^"\\]|\\.)*)"',
        text
    )

    flourish_ids = []
    for title, code in sections:
        code = code.replace("\\u003c", "<").replace("\\u003e", ">").replace('\\"', '"').replace("\\n", "")
        # Extract Flourish visualisation ID
        fids = re.findall(r'flo\.uri\.sh/visualisation/(\d+)', code)
        # Extract Flourish table data-src IDs
        dsrcs = re.findall(r'data-src="([^"]+)"', code)
        print(f"\n  Title: {title}")
        print(f"  Flourish viz IDs: {fids}")
        print(f"  data-src: {dsrcs}")
        print(f"  Code snippet: {code[:250]}")
        flourish_ids.extend(fids)

    print(f"\nAll Flourish IDs for {year}: {flourish_ids}")

    # Try fetching Flourish data for each
    for fid in flourish_ids[:5]:
        # Flourish public data endpoint
        data_url = f"https://public.flourish.studio/visualisation/{fid}/data"
        dr = client.get(data_url, headers={"User-Agent": HEADERS["User-Agent"]})
        print(f"\n  Flourish {fid} /data -> status {dr.status_code} | {len(dr.content)} bytes")
        if dr.status_code == 200:
            snippet = dr.text[:400]
            sys.stdout.buffer.write(f"  Snippet: {snippet}\n".encode("utf-8", errors="replace"))

        # Also try the story/scene endpoint
        story_url = f"https://public.flourish.studio/story/{fid}/data"
        sr = client.get(story_url, headers={"User-Agent": HEADERS["User-Agent"]})
        print(f"  Flourish {fid} story/data -> status {sr.status_code}")

client.close()

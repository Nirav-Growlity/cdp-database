"""
scratch/probe3.py - Extract Contentful access token from JS bundles
and probe the Contentful Delivery API for scores data.
"""
import re
import sys
import json
import httpx
from bs4 import BeautifulSoup

SPACE_ID = "v7uy4j80khf8"
BASE_URL  = "https://cdp.net"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
}

client = httpx.Client(headers=HEADERS, follow_redirects=True, timeout=30)

# ── 1. Get main page and find JS bundle URLs ───────────────────────────
r = client.get("https://cdp.net/en/data/scores-2024")
soup = BeautifulSoup(r.text, "lxml")
script_srcs = [s["src"] for s in soup.find_all("script", src=True)]

# ── 2. Scan bundles for Contentful access token ────────────────────────
token_pattern = re.compile(r'["\']([A-Za-z0-9_\-]{40,})["\']')
delivery_token = None

print("Scanning JS bundles for Contentful token...")
for src in script_srcs:
    full_url = BASE_URL + src if src.startswith("/") else src
    try:
        js = client.get(full_url, timeout=20).text
    except Exception as e:
        print(f"  SKIP {src}: {e}")
        continue

    # Look for known Contentful token patterns near "contentful" or "delivery"
    matches = re.findall(
        r'(?:accessToken|deliveryToken|cdaToken|token)["\s:=,]+["\']([A-Za-z0-9_\-]{40,})["\']',
        js, re.IGNORECASE
    )
    if matches:
        print(f"  Found token candidates in {src}: {matches[:3]}")
        delivery_token = matches[0]
        break

    # Also just look for any 40+ char alphanumeric string near "space"
    if "v7uy4j80khf8" in js:
        print(f"  Space ID found in: {src}")
        # Grab surrounding context
        idx = js.find("v7uy4j80khf8")
        context = js[max(0, idx-300):idx+300]
        print(f"  Context: {context}")
        # Try extracting token from context
        toks = token_pattern.findall(context)
        long_toks = [t for t in toks if len(t) >= 40 and t != "v7uy4j80khf8"]
        if long_toks:
            delivery_token = long_toks[0]
            print(f"  Token candidate: {delivery_token[:20]}...")
        break

# ── 3. If we have a token, probe Contentful Delivery API ───────────────
if delivery_token:
    print(f"\nProbing Contentful with token: {delivery_token[:20]}...")
    cda_url = f"https://cdn.contentful.com/spaces/{SPACE_ID}/content_types"
    resp = client.get(cda_url, headers={"Authorization": f"Bearer {delivery_token}"})
    print(f"Content types status: {resp.status_code}")
    if resp.status_code == 200:
        data = resp.json()
        ct_names = [ct["name"] for ct in data.get("items", [])]
        print(f"Content types: {ct_names}")
else:
    print("\nNo token found in JS bundles.")
    print("Trying to probe RSC data endpoint directly...")
    # Next.js App Router serves RSC data at the same URL with a special Accept header
    rsc_r = client.get(
        "https://cdp.net/en/data/scores-2024",
        headers={**HEADERS, "RSC": "1", "Next-Router-State-Tree": "%5B%22%22%2C%7B%22children%22%3A%5B%22__PAGE__%22%2C%7B%7D%5D%7D%2Cnull%2Cnull%2Ctrue%5D"},
    )
    print(f"RSC endpoint status: {rsc_r.status_code}")
    sys.stdout.buffer.write(b"RSC response (first 1000):\n")
    sys.stdout.buffer.write(rsc_r.content[:1000])
    sys.stdout.buffer.write(b"\n")

client.close()

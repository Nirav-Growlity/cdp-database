"""
scratch/probe2.py - Deep probe: find the JS bundle that loads the scores table
and extract any API/GraphQL endpoints from it.
"""
import re
import sys
import httpx
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

url = "https://cdp.net/en/data/scores-2024"
r = httpx.get(url, headers=HEADERS, follow_redirects=True, timeout=30)
soup = BeautifulSoup(r.text, "lxml")

# 1. All script src attributes
scripts = [s.get("src") for s in soup.find_all("script") if s.get("src")]
print("Script sources:")
for s in scripts:
    print(" ", s)

# 2. Inline script content that looks like an API call
inline = [s.string or "" for s in soup.find_all("script") if not s.get("src")]
for i, code in enumerate(inline):
    if any(kw in code.lower() for kw in ["fetch(", "axios", "api", "endpoint", "graphql"]):
        print(f"\nInline script {i} (first 600 chars):")
        print(code[:600])

# 3. Look for the React RSC payload (encoded as a string starting with 1: or 0:)
# This is the App Router "flight" format
rsc_data = r.text
rsc_matches = re.findall(r'(\d+:\[?"[^"]{10,}"\]?)', rsc_data)
print(f"\nRSC payload rows: {len(rsc_matches)}")

# 4. Look for any fetch/API URL in the full HTML
all_fetches = re.findall(r'fetch\(["\']([^"\']+)["\']', rsc_data)
print(f"\nfetch() calls: {all_fetches[:10]}")

# 5. Print a chunk of the HTML around the "scores" section to see what widget is used
idx = rsc_data.find("public-corporate-scores")
if idx != -1:
    print("\nContext around 'public-corporate-scores':")
    print(rsc_data[max(0,idx-200):idx+800])

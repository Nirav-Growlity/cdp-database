"""
scratch/probe6.py - Find the correct Flourish data endpoint format
by looking at what the embed JS loads.
"""
import re
import sys
import httpx

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Referer": "https://cdp.net/",
    "Origin":  "https://cdp.net",
}

client = httpx.Client(follow_redirects=True, timeout=30)

# The main public scores table for 2024
VIZ_ID = "24439805"   # CDP public scores 2024

# 1. Fetch the embed page itself
embed_url = f"https://public.flourish.studio/visualisation/{VIZ_ID}/"
r = client.get(embed_url, headers=HEADERS)
print(f"Embed page: {r.status_code}  |  {len(r.content)} bytes")

# Search embed page for data URLs
text = r.text
data_urls = re.findall(r'https?://[^\s"\'<>]+(?:data|csv|json)[^\s"\'<>]*', text)
print(f"Data URLs in embed page: {data_urls[:10]}")

# Look for the data endpoint pattern in the embed JS
js_urls = re.findall(r'"([^"]+\.js)"', text)
print(f"JS files in embed: {js_urls[:5]}")

# 2. Try the visualisation JSON spec
spec_url = f"https://public.flourish.studio/visualisation/{VIZ_ID}/visualisation.json"
sr = client.get(spec_url, headers=HEADERS)
print(f"\nSpec JSON: {sr.status_code}  |  {len(sr.content)} bytes")
if sr.status_code == 200:
    import json
    spec = sr.json()
    print("Spec keys:", list(spec.keys())[:20])
    # Look for data bindings
    sys.stdout.buffer.write(json.dumps(spec, indent=2)[:2000].encode("utf-8"))

# 3. Try data.csv directly
for endpoint in [
    f"https://public.flourish.studio/visualisation/{VIZ_ID}/data.csv",
    f"https://public.flourish.studio/visualisation/{VIZ_ID}/data/data.csv",
    f"https://public.flourish.studio/visualisation/{VIZ_ID}/spreadsheet",
    f"https://flo.uri.sh/visualisation/{VIZ_ID}/data",
    f"https://flo.uri.sh/visualisation/{VIZ_ID}/spreadsheet",
    f"https://public.flourish.studio/story/{VIZ_ID}/",
]:
    res = client.get(endpoint, headers=HEADERS)
    print(f"\n  {endpoint}")
    print(f"  Status: {res.status_code} | {len(res.content)} bytes")
    if res.status_code == 200:
        sys.stdout.buffer.write(res.content[:300])
        sys.stdout.buffer.write(b"\n")

client.close()

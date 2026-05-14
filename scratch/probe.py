"""
scratch/probe.py - one-off HTML analysis script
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
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

for url in [
    "https://cdp.net/en/data/scores-2024",
    "https://www.cdp.net/en/data/scores",
]:
    print(f"\n{'='*60}\nURL: {url}")
    r = httpx.get(url, headers=HEADERS, follow_redirects=True, timeout=30)
    html = r.text
    print(f"Status: {r.status_code}  |  Length: {len(html)}")

    # 1. Next.js data
    idx = html.find("__NEXT_DATA__")
    print(f"__NEXT_DATA__ present: {idx != -1}")
    if idx != -1:
        snippet = html[idx: idx + 500]
        print("Snippet:", snippet[:300])

    # 2. Contentful space / access token
    spaces = re.findall(r"spaces/([a-z0-9]+)", html)
    tokens = re.findall(r"accessToken[\"':\s]+([a-zA-Z0-9_-]{20,})", html)
    print(f"Contentful spaces: {list(set(spaces))[:5]}")
    print(f"Contentful tokens: {list(set(tokens))[:3]}")

    # 3. Algolia app ID / index
    algolia = re.findall(r"algolia[^\"'<>]{0,100}", html, re.IGNORECASE)
    print(f"Algolia hints: {algolia[:3]}")

    # 4. Any JSON arrays that look like scores (look for {"score" or "climate")
    score_hints = [(m.start(), m.group()[:200]) for m in re.finditer(r'\{[^}]{0,200}(?:score|climate|forest|water)[^}]{0,200}\}', html, re.IGNORECASE)]
    print(f"Score-like JSON hints ({len(score_hints)} found):")
    for pos, snip in score_hints[:3]:
        print(f"  pos={pos}: {snip}")

    # 5. API endpoint patterns
    apis = list(set(re.findall(r'https?://[^\s"\'<>]+(?:api|scores|search|graphql)[^\s"\'<>]*', html)))
    print(f"API URLs found: {apis[:10]}")

    # 6. <table> tags
    tables = re.findall(r"<table[^>]*>", html, re.IGNORECASE)
    print(f"<table> tags: {len(tables)}")

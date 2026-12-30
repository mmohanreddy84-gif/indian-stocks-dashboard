"""
Daily Indian Market News & Bulk/Block Deals Fetcher (Pure Python Standard Library)
No pip installs required. Designed to run inside GitHub Actions alongside fetch_eod.py.

Saves:
  - data/news.json   (fresh headlines from public Indian market RSS feeds)
  - data/deals.json  (official NSE Bulk & Block Deals when reachable)
"""

from datetime import datetime, timezone
import csv
import html
import http.cookiejar
import io
import json
import os
import re
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT_DIR, "data")
NEWS_JSON = os.path.join(DATA_DIR, "news.json")
DEALS_JSON = os.path.join(DATA_DIR, "deals.json")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
}

RSS_FEEDS = [
    ("Economic Times", "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms"),
    ("LiveMint", "https://www.livemint.com/rss/markets"),
    ("Moneycontrol", "https://www.moneycontrol.com/rss/marketreports.xml"),
]


def build_opener() -> urllib.request.OpenerDirector:
    cj = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))


def fetch_text(opener: urllib.request.OpenerDirector, url: str, referer: str = "") -> str | None:
    hdrs = dict(HEADERS)
    if referer:
        hdrs["Referer"] = referer
    req = urllib.request.Request(url, headers=hdrs)
    try:
        with opener.open(req, timeout=20) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
        print(f"  [skip {url}] {exc}")
        return None


def strip_html(raw: str) -> str:
    txt = re.sub(r"<[^>]+>", " ", raw or "")
    return re.sub(r"\s+", " ", html.unescape(txt)).strip()


def fetch_news(opener: urllib.request.OpenerDirector) -> list[dict]:
    items = []
    seen_titles = set()

    for source_name, url in RSS_FEEDS:
        xml_text = fetch_text(opener, url)
        if not xml_text:
            continue
        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError as exc:
            print(f"  [rss parse skip {source_name}] {exc}")
            continue

        count = 0
        for node in root.findall(".//item"):
            title = strip_html(node.findtext("title") or "")
            link = (node.findtext("link") or "").strip()
            pub_date = (node.findtext("pubDate") or "").strip()
            desc = strip_html(node.findtext("description") or "")[:200]
            if not title or not link:
                continue
            norm = title.lower()
            if norm in seen_titles:
                continue
            seen_titles.add(norm)
            items.append(
                {
                    "source": source_name,
                    "title": title,
                    "link": link,
                    "pubDate": pub_date,
                    "summary": desc,
                }
            )
            count += 1
            if count >= 6:
                break
        print(f"  [news {source_name}] fetched {count} headline(s)")

    return items[:15]


def parse_deals_csv(csv_text: str, deal_type: str) -> list[dict]:
    rows = []
    reader = csv.DictReader(io.StringIO(csv_text))
    for r in reader:
        clean = {k.strip(): (v or "").strip() for k, v in r.items() if k}
        symbol = clean.get("Symbol") or clean.get("SYMBOL") or ""
        if not symbol:
            continue
        side_raw = (clean.get("Buy/Sell") or clean.get("Buy / Sell") or "").upper()
        side = "BUY" if "BUY" in side_raw else ("SELL" if "SELL" in side_raw else side_raw)
        rows.append(
            {
                "type": deal_type,
                "date": clean.get("Date") or "",
                "symbol": symbol,
                "name": clean.get("Security Name") or symbol,
                "client": clean.get("Client Name") or "—",
                "side": side or "—",
                "quantity": clean.get("Quantity Traded") or clean.get("Quantity") or "—",
                "price": clean.get("Trade Price / Wght. Avg. Price") or clean.get("Trade Price") or "—",
            }
        )
    return rows


def fetch_nse_deals(opener: urllib.request.OpenerDirector) -> list[dict]:
    deals = []
    endpoints = [
        ("Bulk", "https://nsearchives.nseindia.com/content/equities/bulk.csv"),
        ("Block", "https://nsearchives.nseindia.com/content/equities/block.csv"),
    ]
    for deal_type, url in endpoints:
        txt = fetch_text(opener, url, referer="https://www.nseindia.com/report-detail/display-bulk-and-block-deals")
        if txt and "," in txt and "<html" not in txt[:200].lower():
            parsed = parse_deals_csv(txt, deal_type)
            print(f"  [deals {deal_type}] parsed {len(parsed)} row(s)")
            deals.extend(parsed)
    return deals[:40]


def main() -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    opener = build_opener()
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # Fetch news
    print("Fetching Indian market RSS news...")
    news_items = fetch_news(opener)
    if news_items or not os.path.exists(NEWS_JSON):
        payload = {
            "lastUpdated": now_iso,
            "status": "ok" if news_items else "pending",
            "items": news_items,
        }
        with open(NEWS_JSON, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
        print(f"Saved {len(news_items)} headline(s) to {NEWS_JSON}")
    else:
        print("No new RSS headlines retrieved; keeping existing data/news.json.")

    # Fetch deals
    print("Fetching NSE Bulk & Block Deals...")
    deals = fetch_nse_deals(opener)
    if deals or not os.path.exists(DEALS_JSON):
        payload = {
            "lastUpdated": now_iso,
            "status": "ok" if deals else "pending",
            "sourceUrl": "https://www.nseindia.com/report-detail/display-bulk-and-block-deals",
            "items": deals,
        }
        with open(DEALS_JSON, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
        print(f"Saved {len(deals)} deal(s) to {DEALS_JSON}")
    else:
        print("No new NSE deals retrieved; keeping existing data/deals.json.")


if __name__ == "__main__":
    main()

"""
Automated NSE Official UDiFF Bhavcopy Fetcher, Daily Archiver & JSON Updater
Uses only Python's standard library (zero pip installs required).

Saves:
  - data/latest.json                   (always the newest trading day)
  - data/history/YYYY-MM-DD.json       (permanent day-by-day snapshot archive)
  - data/dates.json                    (sorted newest-first list of archived dates)
  - data/raw/YYYY-MM-DD_NSE_BhavCopy.csv (raw official CSV for local use/Excel)
"""

from datetime import datetime, timedelta, timezone
import csv
import http.cookiejar
import io
import json
import os
import urllib.error
import urllib.request
import zipfile

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT_DIR, "data")
HISTORY_DIR = os.path.join(DATA_DIR, "history")
RAW_DIR = os.path.join(DATA_DIR, "raw")
LATEST_JSON = os.path.join(DATA_DIR, "latest.json")
DATES_JSON = os.path.join(DATA_DIR, "dates.json")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
}


def build_opener() -> urllib.request.OpenerDirector:
    cj = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))


def fetch_bytes(opener: urllib.request.OpenerDirector, url: str, referer: str) -> bytes:
    req = urllib.request.Request(url, headers={**HEADERS, "Referer": referer})
    with opener.open(req, timeout=25) as resp:
        return resp.read()


def download_nse_bhavcopy_csv(opener: urllib.request.OpenerDirector, date_str: str) -> str | None:
    url = f"https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{date_str}_F_0000.csv.zip"
    try:
        raw_zip = fetch_bytes(opener, url, "https://www.nseindia.com/all-reports")
        with zipfile.ZipFile(io.BytesIO(raw_zip)) as zf:
            for name in zf.namelist():
                if name.lower().endswith(".csv"):
                    return zf.read(name).decode("utf-8", errors="replace")
    except (urllib.error.HTTPError, urllib.error.URLError, zipfile.BadZipFile) as exc:
        print(f"  [skip {date_str}] {exc}")
        return None
    return None


def parse_nse_udiff(csv_text: str) -> tuple[list[dict], list[dict], int, int]:
    """Return (top_10_gainers, top_10_losers, advances, declines)."""
    reader = csv.DictReader(io.StringIO(csv_text))
    rows = []
    advances = 0
    declines = 0

    for row in reader:
        series = (row.get("SctySrs") or "").strip().upper()
        if series and series != "EQ":
            continue
        try:
            close = float(row.get("ClsPric") or 0)
            prev_close = float(row.get("PrvsClsgPric") or 0)
            volume = int(float(row.get("TtlTradgVol") or 0))
        except ValueError:
            continue

        if close <= 0 or prev_close <= 0 or volume < 50000:
            continue

        pct = round(((close - prev_close) / prev_close) * 100.0, 2)
        if pct > 0:
            advances += 1
        elif pct < 0:
            declines += 1

        symbol = (row.get("TckrSymb") or "—").strip()
        name = (row.get("FinInstrmNm") or symbol).strip()
        rows.append(
            {
                "symbol": symbol,
                "name": name,
                "exchange": "NSE",
                "price": round(close, 2),
                "pctChange": pct,
                "volumeText": f"{volume:,}",
                "volumeNum": volume,
            }
        )

    gainers = sorted(rows, key=lambda x: x["pctChange"], reverse=True)[:10]
    losers = sorted(rows, key=lambda x: x["pctChange"])[:10]
    return gainers, losers, advances, declines


def rebuild_dates_index() -> list[str]:
    dates = []
    for fname in os.listdir(HISTORY_DIR):
        if fname.endswith(".json") and len(fname) == 15:  # YYYY-MM-DD.json
            dates.append(fname[:-5])
    dates.sort(reverse=True)
    with open(DATES_JSON, "w", encoding="utf-8") as f:
        json.dump(dates, f, indent=2)
    return dates


def main() -> None:
    os.makedirs(HISTORY_DIR, exist_ok=True)
    os.makedirs(RAW_DIR, exist_ok=True)

    existing = {}
    if os.path.exists(LATEST_JSON):
        with open(LATEST_JSON, "r", encoding="utf-8") as f:
            existing = json.load(f)

    opener = build_opener()
    ist = timezone(timedelta(hours=5, minutes=30))
    now_ist = datetime.now(ist)

    found_date = None
    csv_text = None
    print(f"Checking latest NSE CM-UDiFF Bhavcopy (IST: {now_ist.strftime('%Y-%m-%d %H:%M')})...")
    for offset in range(7):
        d = now_ist - timedelta(days=offset)
        if d.weekday() >= 5:
            continue
        ymd = d.strftime("%Y%m%d")
        csv_text = download_nse_bhavcopy_csv(opener, ymd)
        if csv_text:
            found_date = d.strftime("%Y-%m-%d")
            break

    if not csv_text or not found_date:
        print("No new NSE UDiFF Bhavcopy found; keeping existing archive intact.")
        rebuild_dates_index()
        return

    raw_csv_path = os.path.join(RAW_DIR, f"{found_date}_NSE_BhavCopy.csv")
    if not os.path.exists(raw_csv_path):
        with open(raw_csv_path, "w", encoding="utf-8") as f:
            f.write(csv_text)

    archive_json_path = os.path.join(HISTORY_DIR, f"{found_date}.json")
    if os.path.exists(archive_json_path) and existing.get("asOfDate") == found_date:
        print(f"Already archived {found_date}; skipping overwrite.")
        rebuild_dates_index()
        return

    gainers, losers, advances, declines = parse_nse_udiff(csv_text)
    if not gainers and not losers:
        print("Parsed Bhavcopy had zero qualifying EQ rows; skipping overwrite.")
        rebuild_dates_index()
        return

    updated = {
        **existing,
        "asOfDate": found_date,
        "lastUpdated": f"{found_date} (Official NSE CM-UDiFF Bhavcopy)",
        "gainersSnapshotNote": f"Official NSE EQ Bhavcopy ({found_date}, min vol 50,000)",
        "losersSnapshotNote": f"Official NSE EQ Bhavcopy ({found_date}, min vol 50,000)",
        "marketStatus": f"EOD Updated ({found_date})",
        "nseMarketBreadth": {"advances": advances, "declines": declines},
        "gainers": gainers,
        "losers": losers,
    }

    if not os.path.exists(archive_json_path):
        with open(archive_json_path, "w", encoding="utf-8") as f:
            json.dump(updated, f, indent=2)

    with open(LATEST_JSON, "w", encoding="utf-8") as f:
        json.dump(updated, f, indent=2)

    dates = rebuild_dates_index()
    print(f"Archived {found_date}: {len(gainers)} gainers, {len(losers)} losers. Total archived dates: {len(dates)}.")


if __name__ == "__main__":
    main()

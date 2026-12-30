"""
Automated NSE Official UDiFF Bhavcopy + Daily Index Close Fetcher & Archiver
Uses only Python's standard library (zero pip installs required).

Saves:
  - data/latest.json                     (always the newest trading day)
  - data/history/YYYY-MM-DD.json         (permanent day-by-day snapshot archive)
  - data/dates.json                      (sorted newest-first list of archived dates)
  - data/raw/YYYY-MM-DD_NSE_BhavCopy.csv (raw official EQ CSV for local use/Excel)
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

SECTOR_MAP = [
    ("Nifty IT", "Nifty IT"),
    ("Nifty FMCG", "Nifty FMCG"),
    ("Nifty Realty", "Nifty Realty"),
    ("Nifty Auto", "Nifty Auto"),
    ("Nifty Bank", "Nifty Bank"),
    ("Nifty Pharma", "Nifty Pharma"),
]


def build_opener() -> urllib.request.OpenerDirector:
    cj = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))


def fetch_bytes(opener: urllib.request.OpenerDirector, url: str, referer: str) -> bytes:
    req = urllib.request.Request(url, headers={**HEADERS, "Referer": referer})
    with opener.open(req, timeout=25) as resp:
        return resp.read()


def download_nse_bhavcopy_csv(opener: urllib.request.OpenerDirector, ymd: str) -> str | None:
    url = f"https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{ymd}_F_0000.csv.zip"
    try:
        raw_zip = fetch_bytes(opener, url, "https://www.nseindia.com/all-reports")
        with zipfile.ZipFile(io.BytesIO(raw_zip)) as zf:
            for name in zf.namelist():
                if name.lower().endswith(".csv"):
                    return zf.read(name).decode("utf-8", errors="replace")
    except (urllib.error.HTTPError, urllib.error.URLError, zipfile.BadZipFile) as exc:
        print(f"  [skip bhavcopy {ymd}] {exc}")
        return None
    return None


def download_nse_index_csv(opener: urllib.request.OpenerDirector, dmy: str) -> str | None:
    url = f"https://nsearchives.nseindia.com/content/indices/ind_close_all_{dmy}.csv"
    try:
        raw = fetch_bytes(opener, url, "https://www.nseindia.com/all-reports")
        return raw.decode("utf-8", errors="replace")
    except (urllib.error.HTTPError, urllib.error.URLError) as exc:
        print(f"  [skip ind_close_all {dmy}] {exc}")
        return None


def _safe_float(val: str | None) -> float | None:
    if val is None:
        return None
    s = str(val).strip().replace(",", "")
    if not s or s in {"-", "—", "NA", "N/A"}:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def parse_nse_index_csv(csv_text: str) -> dict[str, dict]:
    """Return mapping lower(index_name) -> {name, close, change, pctChange, prevClose, dayLow, dayHigh}."""
    out: dict[str, dict] = {}
    reader = csv.DictReader(io.StringIO(csv_text))
    for row in reader:
        name = (row.get("Index Name") or "").strip()
        if not name:
            continue
        close = _safe_float(row.get("Closing Index Value"))
        if close is None or close <= 0:
            continue
        change = _safe_float(row.get("Points Change"))
        pct = _safe_float(row.get("Change(%)"))
        low = _safe_float(row.get("Low Index Value"))
        high = _safe_float(row.get("High Index Value"))
        prev_close = round(close - change, 2) if change is not None else close
        if change is None:
            change = 0.0
        if pct is None:
            pct = round((change / prev_close) * 100.0, 2) if prev_close else 0.0
        out[name.lower()] = {
            "name": name,
            "close": round(close, 2),
            "change": round(change, 2),
            "pctChange": round(pct, 2),
            "prevClose": round(prev_close, 2),
            "dayLow": round(low, 2) if low is not None else round(close, 2),
            "dayHigh": round(high, 2) if high is not None else round(close, 2),
        }
    return out


def fetch_yahoo_daily_series(symbol: str, days: int = 10) -> list[dict]:
    """Fetch recent daily OHLC bars from Yahoo Finance public chart API."""
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range=1mo&interval=1d"
    try:
        req = urllib.request.Request(url, headers={**HEADERS, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
        result = payload["chart"]["result"][0]
        timestamps = result.get("timestamp") or []
        quote = (result.get("indicators", {}).get("quote") or [{}])[0]
        closes = quote.get("close") or []
        lows = quote.get("low") or []
        highs = quote.get("high") or []
        ist = timezone(timedelta(hours=5, minutes=30))
        bars = []
        for i, ts in enumerate(timestamps):
            c = closes[i] if i < len(closes) else None
            if c is None:
                continue
            dt = datetime.fromtimestamp(ts, tz=ist)
            bars.append(
                {
                    "isoDate": dt.strftime("%Y-%m-%d"),
                    "label": dt.strftime("%d %b"),
                    "close": round(float(c), 2),
                    "low": round(float(lows[i]), 2) if i < len(lows) and lows[i] is not None else round(float(c), 2),
                    "high": round(float(highs[i]), 2) if i < len(highs) and highs[i] is not None else round(float(c), 2),
                }
            )
        # Compute prevClose, change, pctChange
        for i, b in enumerate(bars):
            prev = bars[i - 1]["close"] if i > 0 else b["close"]
            b["prevClose"] = prev
            b["change"] = round(b["close"] - prev, 2)
            b["pctChange"] = round(((b["close"] - prev) / prev) * 100.0, 2) if prev else 0.0
        return bars[-days:]
    except Exception as exc:
        print(f"  [skip yahoo {symbol}] {exc}")
        return []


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


def needs_index_refresh(existing: dict, found_date: str) -> bool:
    """Return True if indices/history look stale relative to found_date."""
    if not existing:
        return True
    last_idx_date = existing.get("indicesAsOfDate")
    if last_idx_date != found_date:
        return True
    hist = existing.get("history") or []
    if not hist:
        return True
    # Old seed ended at 24 Dec
    if found_date > "2026-12-24" and hist[-1].get("date") == "24 Dec":
        return True
    return False


def build_updated_indices_and_history(
    existing: dict,
    found_date: str,
    nse_idx_map: dict[str, dict],
    nifty_series: list[dict],
    sensex_series: list[dict],
) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    """Build fresh indices, broaderIndices, sectors, and rolling history array."""
    old_indices = {i.get("id"): i for i in (existing.get("indices") or [])}

    # --- NIFTY 50 ---
    n_row = nse_idx_map.get("nifty 50")
    if n_row:
        nifty_card = {
            "id": "NIFTY_50",
            "name": "NIFTY 50",
            "exchange": "NSE",
            "close": n_row["close"],
            "change": n_row["change"],
            "pctChange": n_row["pctChange"],
            "prevClose": n_row["prevClose"],
            "dayLow": n_row["dayLow"],
            "dayHigh": n_row["dayHigh"],
            "advances": old_indices.get("NIFTY_50", {}).get("advances", 0),
            "declines": old_indices.get("NIFTY_50", {}).get("declines", 0),
        }
    elif nifty_series:
        last_n = next((b for b in reversed(nifty_series) if b["isoDate"] <= found_date), nifty_series[-1])
        nifty_card = {
            "id": "NIFTY_50",
            "name": "NIFTY 50",
            "exchange": "NSE",
            "close": last_n["close"],
            "change": last_n["change"],
            "pctChange": last_n["pctChange"],
            "prevClose": last_n["prevClose"],
            "dayLow": last_n["low"],
            "dayHigh": last_n["high"],
            "advances": old_indices.get("NIFTY_50", {}).get("advances", 0),
            "declines": old_indices.get("NIFTY_50", {}).get("declines", 0),
        }
    else:
        nifty_card = old_indices.get("NIFTY_50") or {
            "id": "NIFTY_50",
            "name": "NIFTY 50",
            "exchange": "NSE",
            "close": 0,
            "change": 0,
            "pctChange": 0,
            "prevClose": 0,
            "dayLow": 0,
            "dayHigh": 0,
        }

    # --- BSE SENSEX ---
    if sensex_series:
        last_s = next((b for b in reversed(sensex_series) if b["isoDate"] <= found_date), sensex_series[-1])
        sensex_card = {
            "id": "SENSEX",
            "name": "BSE SENSEX",
            "exchange": "BSE",
            "close": last_s["close"],
            "change": last_s["change"],
            "pctChange": last_s["pctChange"],
            "prevClose": last_s["prevClose"],
            "dayLow": last_s["low"],
            "dayHigh": last_s["high"],
            "advances": old_indices.get("SENSEX", {}).get("advances", 0),
            "declines": old_indices.get("SENSEX", {}).get("declines", 0),
        }
    else:
        sensex_card = old_indices.get("SENSEX") or {
            "id": "SENSEX",
            "name": "BSE SENSEX",
            "exchange": "BSE",
            "close": 0,
            "change": 0,
            "pctChange": 0,
            "prevClose": 0,
            "dayLow": 0,
            "dayHigh": 0,
        }

    # --- Broader indices ---
    broader = []
    for label, key in [("Nifty MidCap 100", "nifty midcap 100"), ("Nifty SmallCap 100", "nifty smallcap 100")]:
        row = nse_idx_map.get(key)
        if row:
            broader.append({"name": label, "pctChange": row["pctChange"]})
    if not broader:
        broader = existing.get("broaderIndices") or []

    # --- Sectors ---
    sectors = []
    for label, key in SECTOR_MAP:
        row = nse_idx_map.get(key.lower())
        if row:
            sectors.append({"name": label, "pctChange": row["pctChange"]})
    if not sectors:
        sectors = existing.get("sectors") or []

    # --- Rolling History (up to 10 trading days) ---
    n_by_date = {b["isoDate"]: b for b in nifty_series if b["isoDate"] <= found_date}
    s_by_date = {b["isoDate"]: b for b in sensex_series if b["isoDate"] <= found_date}
    all_dates = sorted(set(n_by_date.keys()) | set(s_by_date.keys()))[-10:]

    if all_dates:
        history = []
        for iso in all_dates:
            nb = n_by_date.get(iso)
            sb = s_by_date.get(iso)
            label = (nb or sb)["label"]
            history.append(
                {
                    "date": label,
                    "nifty": nb["close"] if nb else None,
                    "niftyPct": nb["pctChange"] if nb else None,
                    "sensex": sb["close"] if sb else None,
                    "sensexPct": sb["pctChange"] if sb else None,
                }
            )
        # Ensure exact official NSE close for found_date if available
        if n_row:
            lbl = datetime.strptime(found_date, "%Y-%m-%d").strftime("%d %b")
            if history and history[-1]["date"] == lbl:
                history[-1]["nifty"] = n_row["close"]
                history[-1]["niftyPct"] = n_row["pctChange"]
    else:
        # Fallback: append today's official NIFTY/SENSEX close to existing history
        history = list(existing.get("history") or [])
        lbl = datetime.strptime(found_date, "%Y-%m-%d").strftime("%d %b")
        entry = {
            "date": lbl,
            "nifty": nifty_card.get("close"),
            "niftyPct": nifty_card.get("pctChange"),
            "sensex": sensex_card.get("close"),
            "sensexPct": sensex_card.get("pctChange"),
        }
        if history and history[-1].get("date") == lbl:
            history[-1] = entry
        else:
            history.append(entry)
        history = history[-10:]

    return [nifty_card, sensex_card], broader, sectors, history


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
    already_archived = os.path.exists(archive_json_path) and existing.get("asOfDate") == found_date
    refresh_idx = needs_index_refresh(existing, found_date)

    if already_archived and not refresh_idx:
        print(f"Already archived {found_date} with fresh indices; skipping overwrite.")
        rebuild_dates_index()
        return

    # Load daily equities (or reuse if already archived for this date)
    if already_archived:
        gainers = existing.get("gainers") or []
        losers = existing.get("losers") or []
        breadth = existing.get("nseMarketBreadth") or {}
    else:
        gainers, losers, advances, declines = parse_nse_udiff(csv_text)
        if not gainers and not losers:
            print("Parsed Bhavcopy had zero qualifying EQ rows; skipping overwrite.")
            rebuild_dates_index()
            return
        breadth = {"advances": advances, "declines": declines}

    # Fetch real daily indices & rolling trend history
    dmy = datetime.strptime(found_date, "%Y-%m-%d").strftime("%d%m%Y")
    print(f"Fetching NSE ind_close_all ({dmy}) + Yahoo daily series for NIFTY 50 & SENSEX...")
    idx_csv = download_nse_index_csv(opener, dmy)
    nse_idx_map = parse_nse_index_csv(idx_csv) if idx_csv else {}
    nifty_series = fetch_yahoo_daily_series("%5ENSEI", days=10)
    sensex_series = fetch_yahoo_daily_series("%5EBSESN", days=10)

    indices, broader, sectors, history = build_updated_indices_and_history(
        existing, found_date, nse_idx_map, nifty_series, sensex_series
    )

    updated = {
        **existing,
        "asOfDate": found_date,
        "indicesAsOfDate": found_date if (nse_idx_map or nifty_series or sensex_series) else existing.get("indicesAsOfDate"),
        "lastUpdated": f"{found_date} (Official NSE Bhavcopy + Daily Indices)",
        "gainersSnapshotNote": f"Official NSE EQ Bhavcopy ({found_date}, min vol 50,000)",
        "losersSnapshotNote": f"Official NSE EQ Bhavcopy ({found_date}, min vol 50,000)",
        "marketStatus": f"EOD Updated ({found_date})",
        "indices": indices,
        "broaderIndices": broader,
        "sectors": sectors,
        "history": history,
        "nseMarketBreadth": breadth,
        "gainers": gainers,
        "losers": losers,
    }

    with open(archive_json_path, "w", encoding="utf-8") as f:
        json.dump(updated, f, indent=2)

    with open(LATEST_JSON, "w", encoding="utf-8") as f:
        json.dump(updated, f, indent=2)

    dates = rebuild_dates_index()
    print(
        f"Updated {found_date}: NIFTY={indices[0].get('close')}, SENSEX={indices[1].get('close')}, "
        f"history_days={len(history)}, sectors={len(sectors)}, total_dates={len(dates)}."
    )


if __name__ == "__main__":
    main()

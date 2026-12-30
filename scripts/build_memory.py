"""
Long-Term Persistent Market Memory Builder (Pure Python Standard Library)
Reads all archived snapshots in data/history/*.json and builds data/memory.json
so the dashboard, Goals tab, and AI Voice Agent grow smarter every trading day.
"""

from collections import defaultdict
from datetime import datetime, timezone
import json
import os

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT_DIR, "data")
HISTORY_DIR = os.path.join(DATA_DIR, "history")
LATEST_JSON = os.path.join(DATA_DIR, "latest.json")
MEMORY_JSON = os.path.join(DATA_DIR, "memory.json")


def classify_volatility(avg_abs_pct: float) -> str:
    if avg_abs_pct >= 6.0:
        return "High"
    if avg_abs_pct >= 3.0:
        return "Moderate"
    return "Low"


def load_snapshots() -> list[dict]:
    snaps = []
    if os.path.isdir(HISTORY_DIR):
        for fname in sorted(os.listdir(HISTORY_DIR)):
            if fname.endswith(".json") and len(fname) == 15:
                path = os.path.join(HISTORY_DIR, fname)
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                        if isinstance(data, dict):
                            snaps.append(data)
                except (OSError, json.JSONDecodeError):
                    continue
    if not snaps and os.path.exists(LATEST_JSON):
        with open(LATEST_JSON, "r", encoding="utf-8") as f:
            snaps.append(json.load(f))
    return snaps


def build_memory() -> dict:
    snaps = load_snapshots()
    dates = [s.get("asOfDate", "unknown") for s in snaps]

    stock_stats = defaultdict(
        lambda: {
            "name": "",
            "symbol": "—",
            "exchange": "NSE",
            "gainDays": 0,
            "lossDays": 0,
            "pctChanges": [],
            "volumes": [],
            "lastPrice": 0.0,
            "lastPct": 0.0,
            "lastDate": "",
            "streakType": "none",
            "streakDays": 0,
        }
    )

    sector_moves = defaultdict(list)
    index_history = []
    seen_idx_dates = set()

    for snap in snaps:
        as_of = snap.get("asOfDate", "")
        for h in snap.get("history", []):
            key = h.get("date")
            if key and key not in seen_idx_dates:
                seen_idx_dates.add(key)
                index_history.append(h)

        for sec in snap.get("sectors", []):
            name = sec.get("name")
            if name is not None and isinstance(sec.get("pctChange"), (int, float)):
                sector_moves[name].append(float(sec["pctChange"]))

        for g in snap.get("gainers", []):
            k = (g.get("symbol") if g.get("symbol") not in (None, "", "—") else g.get("name", "")).strip()
            if not k:
                continue
            st = stock_stats[k]
            st["name"] = g.get("name", k)
            st["symbol"] = g.get("symbol", "—")
            st["exchange"] = g.get("exchange", "NSE")
            st["gainDays"] += 1
            pct = float(g.get("pctChange") or 0)
            st["pctChanges"].append(pct)
            st["volumes"].append(int(g.get("volumeNum") or 0))
            st["lastPrice"] = float(g.get("price") or 0)
            st["lastPct"] = pct
            st["lastDate"] = as_of
            if st["streakType"] == "gain":
                st["streakDays"] += 1
            else:
                st["streakType"] = "gain"
                st["streakDays"] = 1

        for l in snap.get("losers", []):
            k = (l.get("symbol") if l.get("symbol") not in (None, "", "—") else l.get("name", "")).strip()
            if not k:
                continue
            st = stock_stats[k]
            st["name"] = l.get("name", k)
            st["symbol"] = l.get("symbol", "—")
            st["exchange"] = l.get("exchange", "NSE")
            st["lossDays"] += 1
            pct = float(l.get("pctChange") or 0)
            st["pctChanges"].append(pct)
            st["volumes"].append(int(l.get("volumeNum") or 0))
            st["lastPrice"] = float(l.get("price") or 0)
            st["lastPct"] = pct
            st["lastDate"] = as_of
            if st["streakType"] == "loss":
                st["streakDays"] += 1
            else:
                st["streakType"] = "loss"
                st["streakDays"] = 1

    stock_summaries = []
    for st in stock_stats.values():
        n = len(st["pctChanges"])
        avg_pct = round(sum(st["pctChanges"]) / n, 2) if n else 0.0
        avg_abs = round(sum(abs(x) for x in st["pctChanges"]) / n, 2) if n else 0.0
        avg_vol = int(round(sum(st["volumes"]) / n)) if n else 0
        stock_summaries.append(
            {
                "symbol": st["symbol"],
                "name": st["name"],
                "exchange": st["exchange"],
                "appearances": n,
                "gainDays": st["gainDays"],
                "lossDays": st["lossDays"],
                "avgPctChange": avg_pct,
                "avgAbsMove": avg_abs,
                "volatility": classify_volatility(avg_abs),
                "avgVolume": avg_vol,
                "lastPrice": round(st["lastPrice"], 2),
                "lastPct": round(st["lastPct"], 2),
                "lastDate": st["lastDate"],
                "streakType": st["streakType"],
                "streakDays": st["streakDays"],
            }
        )

    repeat_gainers = sorted(
        [s for s in stock_summaries if s["gainDays"] > 0],
        key=lambda x: (x["gainDays"], x["avgPctChange"]),
        reverse=True,
    )[:10]

    repeat_losers = sorted(
        [s for s in stock_summaries if s["lossDays"] > 0],
        key=lambda x: (x["lossDays"], -x["avgPctChange"]),
        reverse=True,
    )[:10]

    sector_summary = [
        {
            "name": name,
            "avgPctChange": round(sum(vals) / len(vals), 2),
            "daysSeen": len(vals),
        }
        for name, vals in sorted(sector_moves.items())
    ]

    memory = {
        "lastBuilt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "daysTracked": len(snaps),
        "firstDate": dates[0] if dates else "",
        "latestDate": dates[-1] if dates else "",
        "repeatGainers": repeat_gainers,
        "repeatLosers": repeat_losers,
        "sectorSummary": sector_summary,
        "indexPoints": index_history[-30:],
        "allTrackedStocks": stock_summaries,
    }
    return memory


def main() -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    mem = build_memory()
    with open(MEMORY_JSON, "w", encoding="utf-8") as f:
        json.dump(mem, f, indent=2)
    print(
        f"Built {MEMORY_JSON}: {mem['daysTracked']} archived day(s), "
        f"{len(mem['allTrackedStocks'])} tracked stock(s)."
    )


if __name__ == "__main__":
    main()

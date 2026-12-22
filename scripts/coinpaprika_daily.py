#!/usr/bin/env python3
"""CoinPaprika daily 2000 coins 1 year"""
import os, sys, time
from pathlib import Path
from datetime import datetime, timezone, timedelta
import requests
import pandas as pd
from cpk_utils import save_df_as_cpk

PP_DIR = Path("data/pp_daily")
PP_DIR.mkdir(parents=True, exist_ok=True)
BASE = "https://api.coinpaprika.com/v1"
MAX_COINS = 2000


def fetch_tickers():
    for a in range(3):
        try:
            r = requests.get(f"{BASE}/tickers", timeout=30)
            if r.status_code == 429: time.sleep(10); continue
            r.raise_for_status()
            return r.json()
        except Exception: time.sleep(5)
    return None


def fetch_hist(coin_id, start):
    for a in range(3):
        try:
            r = requests.get(f"{BASE}/tickers/{coin_id}/historical",
                             params={"start": start, "interval": "1d"}, timeout=30)
            if r.status_code == 404: return None
            if r.status_code == 429: time.sleep(10); continue
            r.raise_for_status()
            return r.json()
        except Exception: time.sleep(3)
    return None


def main():
    tickers = fetch_tickers()
    if not tickers: print("CP fail"); sys.exit(1)
    per = {}
    for c in tickers:
        sym = (c.get("symbol") or "").upper()
        mcap = c.get("quotes", {}).get("USD", {}).get("market_cap") or 0
        if sym and mcap > 0:
            if sym not in per or mcap > per[sym]["mcap"]:
                per[sym] = {"id": c["id"], "symbol": sym, "mcap": mcap}
    valid = sorted(per.values(), key=lambda x: -x["mcap"])[:MAX_COINS]
    print(f"{len(valid)} unique coins")
    start = (datetime.now(timezone.utc) - timedelta(days=370)).strftime("%Y-%m-%d")
    today = datetime.now(timezone.utc).date()
    fetched = 0
    for i, c in enumerate(valid, 1):
        if i % 100 == 0: print(f"  [{i}/{len(valid)}]")
        sym = c["symbol"]
        out = PP_DIR / f"{sym}_1D.cpk"
        if out.exists():
            mt = datetime.fromtimestamp(out.stat().st_mtime, tz=timezone.utc)
            if mt.date() == today: continue
        hist = fetch_hist(c["id"], start)
        if not hist: time.sleep(0.2); continue
        rows = [{"timestamp": d["timestamp"]*1000, "open": d["market_cap"], "high": d["market_cap"],
                 "low": d["market_cap"], "close": d["market_cap"], "volume": 0.0}
                for d in hist if d.get("timestamp") and d.get("market_cap")]
        if rows:
            df = pd.DataFrame(rows).sort_values("timestamp")
            save_df_as_cpk(df, out)
            fetched += 1
        time.sleep(0.15)
    print(f"{fetched} coins fetched")


if __name__ == "__main__":
    main()

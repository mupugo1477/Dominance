#!/usr/bin/env python3
"""CoinGecko daily 15000 coins 365 days batched"""
import os, sys, time, json
from pathlib import Path
import requests
import pandas as pd
from cpk_utils import save_df_as_cpk

CG_DIR = Path("data/cg_daily")
STATE = Path("data/cg_state")
for d in (CG_DIR, STATE): d.mkdir(parents=True, exist_ok=True)
BASE = "https://api.coingecko.com/api/v3"
BATCH_SIZE = int(os.environ.get("BATCH_SIZE", "2500"))


def load_state():
    p = STATE / "cg_progress.json"
    if p.exists(): return json.load(open(p))
    return {"next_page": 1, "fetched_symbols": []}


def save_state(state):
    json.dump(state, open(STATE / "cg_progress.json", "w"), indent=2)


def fetch_coins_batch(page_start, count):
    all_c = []; page = page_start
    while len(all_c) < count:
        r = requests.get(f"{BASE}/coins/markets",
                         params={"vs_currency": "usd", "per_page": 250, "page": page, "order": "market_cap_desc"},
                         timeout=30)
        if r.status_code == 429: time.sleep(60); continue
        if r.status_code != 200: break
        d = r.json()
        if not d: break
        all_c.extend(d); page += 1; time.sleep(3)
    return all_c[:count], page


def fetch_hist(coin_id):
    for attempt in range(3):
        try:
            r = requests.get(f"{BASE}/coins/{coin_id}/market_chart",
                             params={"vs_currency": "usd", "days": 365, "interval": "daily"}, timeout=60)
            if r.status_code == 429: time.sleep(60); continue
            if r.status_code == 404: return None
            r.raise_for_status()
            return r.json().get("market_caps", [])
        except Exception:
            if attempt < 2: time.sleep(15)
    return None


def main():
    state = load_state()
    print(f"Already: {len(state['fetched_symbols'])}, next page: {state['next_page']}")
    coins, next_page = fetch_coins_batch(state["next_page"], BATCH_SIZE)
    if not coins:
        print("No new coins - reset")
        save_state({"next_page": 1, "fetched_symbols": []})
        sys.exit(0)
    print(f"Batch: {len(coins)}")
    new = [c for c in coins if (c.get("symbol") or "").upper() not in state["fetched_symbols"]]
    print(f"New: {len(new)}")
    fetched = 0
    for i, c in enumerate(new, 1):
        if i % 100 == 0: print(f"  [{i}/{len(new)}]")
        sym = c["symbol"].upper()
        out = CG_DIR / f"{sym}_1D.cpk"
        if out.exists():
            state["fetched_symbols"].append(sym); continue
        hist = fetch_hist(c["id"])
        if not hist: time.sleep(3); continue
        rows = [{"timestamp": int(ts), "open": mcap, "high": mcap, "low": mcap, "close": mcap, "volume": 0.0}
                for ts, mcap in hist if mcap and mcap > 0]
        if rows:
            df = pd.DataFrame(rows).drop_duplicates("timestamp").sort_values("timestamp")
            save_df_as_cpk(df, out)
            fetched += 1
            state["fetched_symbols"].append(sym)
        time.sleep(2.5)
    state["next_page"] = next_page
    save_state(state)
    print(f"Fetched: {fetched}, total: {len(state['fetched_symbols'])}")


if __name__ == "__main__":
    main()

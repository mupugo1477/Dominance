#!/usr/bin/env python3
"""CMC historical weekly top-100 from 2013"""
import re, json, time, sys
from pathlib import Path
from datetime import datetime, timedelta
import requests
import pandas as pd
from cpk_utils import save_df_as_cpk, load_cpk_as_df

OUT_DIR = Path("data/dominance_cmc_weekly")
OUT_DIR.mkdir(parents=True, exist_ok=True)
START = datetime(2013, 4, 28)


def get_sundays():
    dates, cur = [], START
    end = datetime.now()
    while cur <= end:
        dates.append(cur); cur += timedelta(days=7)
    return dates


def extract_coins_from_html(html):
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not m: return None
    try: data = json.loads(m.group(1))
    except Exception: return None

    def find(obj):
        if isinstance(obj, list):
            for item in obj:
                if isinstance(item, dict) and "symbol" in item:
                    if item.get("marketCap") or item.get("market_cap") is not None:
                        return obj
                r = find(item)
                if r: return r
        elif isinstance(obj, dict):
            for v in obj.values():
                r = find(v)
                if r: return r
        return None

    coins = find(data)
    if not coins: return None
    rows = []
    for c in coins:
        sym = (c.get("symbol") or "").upper()
        mc = c.get("marketCap") or c.get("market_cap") or 0
        if isinstance(mc, str): mc = float(mc.replace(",", "").replace("$", ""))
        if sym and mc > 0: rows.append({"symbol": sym, "market_cap": float(mc)})
    return rows if rows else None


def compute_dominance(rows):
    if not rows: return None
    df = pd.DataFrame(rows); total = df["market_cap"].sum()
    if total <= 0: return None
    def mc(sym):
        r = df[df["symbol"] == sym]
        return float(r["market_cap"].iloc[0]) if not r.empty else 0.0
    btc, eth, usdt, usdc = mc("BTC"), mc("ETH"), mc("USDT"), mc("USDC")
    out = {"TOTAL": total, "TOTAL2": total - btc, "TOTAL3": total - btc - eth}
    if total > 0:
        out["BTC.D"] = btc/total*100; out["ETH.D"] = eth/total*100
        out["USDT.D"] = usdt/total*100; out["USDC.D"] = usdc/total*100
    for _, row in df.iterrows():
        out[row["symbol"]] = row["market_cap"]/total*100
    return out


def scrape_one(date):
    url = f"https://coinmarketcap.com/historical/{date.strftime('%Y%m%d')}/"
    h = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    for attempt in range(3):
        try:
            r = requests.get(url, headers=h, timeout=30)
            if r.status_code == 404: return None
            if r.status_code == 429: time.sleep(60); continue
            r.raise_for_status()
            return extract_coins_from_html(r.text)
        except Exception:
            if attempt < 2: time.sleep(5)
    return None


def main():
    sundays = get_sundays()
    print(f"{len(sundays)} weeks: {sundays[0].date()} to {sundays[-1].date()}")
    existing_ts = set()
    for f in OUT_DIR.glob("*_1W.cpk"):
        try:
            df = load_cpk_as_df(f)
            existing_ts.update(df["timestamp"].astype(int).tolist())
        except Exception: pass
    print(f"{len(existing_ts)} existing timestamps")
    all_rows = {}
    ok, skip, fail = 0, 0, 0
    for i, date in enumerate(sundays, 1):
        ts = int(date.timestamp() * 1000)
        if ts in existing_ts: skip += 1; continue
        rows = scrape_one(date)
        if not rows: fail += 1; time.sleep(3); continue
        dom = compute_dominance(rows)
        if not dom: fail += 1; continue
        for sym, val in dom.items():
            all_rows.setdefault(sym, []).append({"timestamp": ts, "close": val})
        ok += 1; time.sleep(2)
        if i % 20 == 0: print(f"  [{i}/{len(sundays)}] ok={ok} skip={skip} fail={fail}")
    print(f"\nNew: {ok} | skipped: {skip} | failed: {fail}")
    saved = 0
    for sym, points in all_rows.items():
        if not points: continue
        df = pd.DataFrame(points)
        df["open"] = df["close"]; df["high"] = df["close"]; df["low"] = df["close"]; df["volume"] = 0.0
        df = df.sort_values("timestamp")
        out = OUT_DIR / f"{sym}_1W.cpk"
        if out.exists():
            try:
                old = load_cpk_as_df(out)
                df = pd.concat([old[["timestamp", "open", "high", "low", "close", "volume"]], df])
                df = df.drop_duplicates("timestamp", keep="last").sort_values("timestamp")
            except Exception: pass
        try:
            save_df_as_cpk(df, out); saved += 1
        except Exception: pass
    print(f"{saved} files saved")


if __name__ == "__main__":
    main()

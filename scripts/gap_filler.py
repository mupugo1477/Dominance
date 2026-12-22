#!/usr/bin/env python3
"""gap_filler.py - پر کردن gap‌های daily/weekly از historical"""
import os, sys, time, json, re
from pathlib import Path
from datetime import datetime, timezone, timedelta
import requests
import pandas as pd
from cpk_utils import save_df_as_cpk, load_cpk_as_df

GAPS_DIR = Path("data/gaps")
CG_DIR = Path("data/cg_daily")
PP_DIR = Path("data/pp_daily")
CMC_W_DIR = Path("data/dominance_cmc_weekly")


def find_gaps_daily():
    """خواندن gap‌های daily"""
    for f in GAPS_DIR.glob("1D_gaps.jsonl"):
        for line in f.read_text().splitlines():
            if line.strip():
                try: yield json.loads(line)
                except: pass


def find_gaps_weekly():
    """gap‌های weekly از `cmc_historical_weekly.py`"""
    for f in GAPS_DIR.glob("1W_gaps.jsonl"):
        for line in f.read_text().splitlines():
            if line.strip():
                try: yield json.loads(line)
                except: pass


def fill_cmc_weekly(date_str):
    """یک هفته CMC را دوباره scrape کن"""
    date = datetime.strptime(date_str, "%Y-%m-%d")
    url = f"https://coinmarketcap.com/historical/{date.strftime('%Y%m%d')}/"
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    for attempt in range(3):
        try:
            r = requests.get(url, headers=headers, timeout=30)
            if r.status_code == 404: return False
            if r.status_code == 429: time.sleep(60); continue
            r.raise_for_status()

            m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', r.text, re.S)
            if not m: return False
            data = json.loads(m.group(1))

            def find(obj):
                if isinstance(obj, list):
                    for item in obj:
                        if isinstance(item, dict) and "symbol" in item and (item.get("marketCap") or item.get("market_cap") is not None):
                            return obj
                        x = find(item)
                        if x: return x
                elif isinstance(obj, dict):
                    for v in obj.values():
                        x = find(v)
                        if x: return x
                return None

            coins = find(data)
            if not coins: return False

            rows = []
            for c in coins:
                sym = (c.get("symbol") or "").upper()
                mc = c.get("marketCap") or c.get("market_cap") or 0
                if isinstance(mc, str): mc = float(mc.replace(",", "").replace("$", ""))
                if sym and mc > 0:
                    rows.append({"symbol": sym, "market_cap": float(mc)})

            if not rows: return False
            df = pd.DataFrame(rows)
            total = df["market_cap"].sum()
            if total <= 0: return False

            def mc(sym):
                rr = df[df["symbol"] == sym]
                return float(rr["market_cap"].iloc[0]) if not rr.empty else 0.0

            btc, eth, usdt, usdc = mc("BTC"), mc("ETH"), mc("USDT"), mc("USDC")
            dom = {"TOTAL": total, "TOTAL2": total - btc, "TOTAL3": total - btc - eth,
                   "BTC.D": btc/total*100, "ETH.D": eth/total*100,
                   "USDT.D": usdt/total*100, "USDC.D": usdc/total*100}
            for _, row in df.iterrows():
                dom[row["symbol"]] = row["market_cap"]/total*100

            ts = int(date.timestamp() * 1000)
            for sym, val in dom.items():
                out = CMC_W_DIR / f"{sym}_1W.cpk"
                new_row = pd.DataFrame([{"timestamp": ts, "open": val, "high": val,
                                          "low": val, "close": val, "volume": 0.0}])
                if out.exists():
                    old = load_cpk_as_df(out)
                    merged = pd.concat([old, new_row], ignore_index=True).drop_duplicates("timestamp", keep="last").sort_values("timestamp")
                    save_df_as_cpk(merged, out)
                else:
                    save_df_as_cpk(new_row, out)
            return True
        except Exception as e:
            print(f"  scrape {date_str}: {e}")
            if attempt < 2: time.sleep(5)
    return False


def main():
    filled = 0
    failed = 0

    # ۱) gap‌های weekly (CMC HTML)
    weekly_gaps = list(find_gaps_weekly())
    print(f"📅 {len(weekly_gaps)} gap weekly")
    for gap in weekly_gaps:
        date_str = gap.get("date")
        if not date_str: continue
        if fill_cmc_weekly(date_str):
            filled += 1
            print(f"  ✅ {date_str}")
        else:
            failed += 1
            print(f"  ❌ {date_str}")

    # ۲) gap‌های daily (برای intraday قابل جبران نیست — فقط لاگ)
    daily_gaps = list(find_gaps_daily())
    if daily_gaps:
        print(f"\n📅 {len(daily_gaps)} gap daily")
        print("  ⚠️ daily intraday gap قابل جبران نیست (CMC/CL historical ندارند)")

    print(f"\n✅ {filled} پر شده | ❌ {failed} باز ماند")


if __name__ == "__main__":
    main()

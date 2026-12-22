#!/usr/bin/env python3
"""unified_dominance.py - CMC+CL → CP → CG + retry + gap + all CryptoCap indicators"""
import os, sys, time, json
from pathlib import Path
from datetime import datetime, timezone
import requests
import pandas as pd
from cpk_utils import append_df_to_monthly_cpk

DOM_DIR = Path("data/dominance_cmc")
GAPS_DIR = Path("data/gaps")
TAGS_DIR = Path("data/source_tags")
RANKING_FILE = Path("data/source_ranking.json")
for d in (DOM_DIR, GAPS_DIR, TAGS_DIR):
    d.mkdir(parents=True, exist_ok=True)

INTRA_TF = os.environ.get("INTRA_TF", "1h")
MAX_COINS = int(os.environ.get("MAX_COINS", "10000"))
MAX_RETRIES = 3
RETRY_DELAY = 30

# استیبل‌کوین‌ها برای TOTALES
STABLES = {"USDT", "USDC", "DAI", "TUSD", "USDD", "FRAX", "BUSD", "USDE", "USDP", "PYUSD", "USD1", "RLUSD"}
# DeFi tokens (تقریبی) برای TOTALDEFI
DEFI_TOKENS = {"UNI", "AAVE", "MKR", "CRV", "LDO", "SNX", "COMP", "SUSHI", "YFI", "BAL", "KNC", "ZRX",
               "RUNE", "CAKE", "DYDX", "GMX", "JUP", "RAY", "PENDLE", "EIGEN", "ENA", "ONDO", "INJ",
               "ARB", "OP", "IMX", "GRT", "LRC", "ANKR", "1INCH", "BAT", "REN", "ALCX", "ALPHA"}


def safe_float(v):
    if v is None: return 0.0
    try:
        s = str(v).strip()
        for ch in [",", "$", "?", "N/A", "null", "None", "-"]:
            s = s.replace(ch, "")
        return float(s) if s else 0.0
    except Exception: return 0.0


def fetch_cmc():
    url = "https://api.coinmarketcap.com/data-api/v3/cryptocurrency/listing"
    h = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
         "Referer": "https://coinmarketcap.com/", "Accept": "application/json"}
    all_c, start, limit = [], 1, 100
    for _ in range(120):
        r = requests.get(url, params={"start": start, "limit": limit,
                                       "sortBy": "market_cap", "sortType": "desc"},
                         headers=h, timeout=30)
        if r.status_code != 200: raise RuntimeError(f"CMC {r.status_code}")
        data = r.json().get("data", {}).get("cryptoCurrencyList", [])
        if not data: break
        all_c.extend(data)
        if len(data) < limit: break
        start += limit
        time.sleep(0.3)
    out = []
    for c in all_c:
        usd = next((q for q in c.get("quotes", []) if q.get("name") == "USD"), {})
        mcap = safe_float(usd.get("marketCap"))
        sym = (c.get("symbol") or "").upper()
        if sym and mcap > 0:
            out.append({"id": f"cmc:{c.get('id', sym)}", "symbol": sym, "mcap": mcap})
    if not out: raise RuntimeError("CMC empty")
    return out


def fetch_coinlore():
    all_c = []
    for start in range(0, 15000, 100):
        r = requests.get("https://api.coinlore.net/api/tickers/",
                         params={"start": start, "limit": 100}, timeout=30)
        if r.status_code != 200: break
        d = r.json().get("data", [])
        if not d: break
        all_c.extend(d)
        time.sleep(0.3)
    out = []
    for c in all_c:
        m = safe_float(c.get("market_cap_usd"))
        sym = (c.get("symbol") or "").upper()
        if sym and m > 0:
            out.append({"id": f"cl:{c.get('id', sym)}", "symbol": sym, "mcap": m})
    if not out: raise RuntimeError("CoinLore empty")
    return out


def fetch_cmc_plus_coinlore():
    per_symbol = {}
    try:
        for c in fetch_cmc():
            sym = c["symbol"]
            if sym not in per_symbol or c["mcap"] > per_symbol[sym]["mcap"]:
                per_symbol[sym] = {"symbol": sym, "mcap": c["mcap"], "id": c["id"]}
    except Exception as e:
        print(f"  CMC: {e}")
    try:
        for c in fetch_coinlore():
            sym = c["symbol"]
            if not sym: continue
            if sym not in per_symbol or c["mcap"] > per_symbol[sym]["mcap"]:
                per_symbol[sym] = {"symbol": sym, "mcap": c["mcap"], "id": c["id"]}
    except Exception as e:
        print(f"  CoinLore: {e}")
    if not per_symbol: raise RuntimeError("both failed")
    return list(per_symbol.values())


def fetch_paprika():
    r = requests.get("https://api.coinpaprika.com/v1/tickers", timeout=30)
    if r.status_code != 200: raise RuntimeError(f"CP {r.status_code}")
    per = {}
    for c in r.json():
        m = safe_float(c.get("quotes", {}).get("USD", {}).get("market_cap"))
        sym = (c.get("symbol") or "").upper()
        if sym and m > 0:
            if sym not in per or m > per[sym]["mcap"]:
                per[sym] = {"symbol": sym, "mcap": m, "id": f"cp:{c.get('id', sym)}"}
    if not per: raise RuntimeError("CP empty")
    return list(per.values())


def fetch_cg():
    per = {}
    for p in range(1, 11):
        r = requests.get("https://api.coingecko.com/api/v3/coins/markets",
                         params={"vs_currency": "usd", "per_page": 250, "page": p,
                                 "order": "market_cap_desc"}, timeout=30)
        if r.status_code != 200: raise RuntimeError(f"CG {r.status_code}")
        d = r.json()
        if not d: break
        for c in d:
            m = safe_float(c.get("market_cap"))
            sym = (c.get("symbol") or "").upper()
            if sym and m > 0:
                if sym not in per or m > per[sym]["mcap"]:
                    per[sym] = {"symbol": sym, "mcap": m, "id": f"cg:{c.get('id', sym)}"}
        time.sleep(2)
    if not per: raise RuntimeError("CG empty")
    return list(per.values())


def get_sources_ordered():
    mapping = {"cmc+coinlore": fetch_cmc_plus_coinlore, "coinpaprika": fetch_paprika, "coingecko": fetch_cg}
    order = ["cmc+coinlore", "coinpaprika", "coingecko"]
    if RANKING_FILE.exists():
        try:
            ranked = json.load(open(RANKING_FILE)).get("ranking", [])
            if ranked:
                order = [n for n, _ in ranked] + [n for n in order if n not in [x[0] for x in ranked]]
        except Exception: pass
    return [(n, mapping[n]) for n in order if n in mapping]


def try_source(fetcher, name):
    for a in range(1, MAX_RETRIES + 1):
        try:
            print(f"  [{name}] {a}/{MAX_RETRIES}")
            r = fetcher()
            print(f"  OK {name}: {len(r)}")
            return r
        except Exception as e:
            print(f"  FAIL {name}: {e}")
            if a < MAX_RETRIES: time.sleep(RETRY_DELAY)
    return None


def save_snapshot(coins, source, tf, now_ms):
    v = [c for c in coins if c["mcap"] > 0]
    if not v: return 0
    v.sort(key=lambda x: -x["mcap"])
    v = v[:MAX_COINS]

    # Top 125
    top = v[:125]
    tot = sum(c["mcap"] for c in top)

    def mc(sym): return next((c["mcap"] for c in v if c["symbol"] == sym), 0)
    def in_top(sym): return any(c["symbol"] == sym for c in top)

    btc = mc("BTC"); eth = mc("ETH"); bnb = mc("BNB"); xrp = mc("XRP")
    sol = mc("SOL"); usdt = mc("USDT"); usdc = mc("USDC")

    # شاخص‌های اصلی
    ind = {
        "TOTAL": tot,
        "TOTAL2": tot - btc,
        "TOTAL3": tot - btc - eth,
    }

    # استیبل‌ها: مجموع در top 125
    stables_total = sum(c["mcap"] for c in top if c["symbol"] in STABLES)
    non_stable_total = tot - stables_total

    # TOTALES: TOTAL منهای استیبل‌ها
    ind["TOTALES"] = non_stable_total

    # TOTAL2ES: TOTAL2 منهای استیبل‌ها
    ind["TOTAL2ES"] = tot - btc - stables_total

    # TOTAL3ES: TOTAL3 منهای استیبل‌ها
    ind["TOTAL3ES"] = tot - btc - eth - stables_total

    # OTHERS: TOTAL منهای BTC، ETH، BNB، XRP، SOL، USDT، USDC
    top7 = btc + eth + bnb + xrp + sol + usdt + usdc
    ind["OTHERS"] = max(tot - top7, 0)

    # TOTALE50: رتبه‌های 51-125 (از top 125)
    rank51_125 = sum(c["mcap"] for c in top[50:125])
    ind["TOTALE50"] = rank51_125

    # TOTALE100: رتبه‌های 101-125
    rank101_125 = sum(c["mcap"] for c in top[100:125])
    ind["TOTALE100"] = rank101_125

    # TOTALDEFI: DeFi tokens در top 125
    defi_total = sum(c["mcap"] for c in top if c["symbol"] in DEFI_TOKENS)
    ind["TOTALDEFI"] = defi_total

    # دامیننس‌ها
    if tot > 0:
        ind["BTC.D"] = btc / tot * 100
        ind["ETH.D"] = eth / tot * 100
        ind["USDT.D"] = usdt / tot * 100
        ind["USDC.D"] = usdc / tot * 100
        ind["STABLE.C.D"] = stables_total / tot * 100

    # ذخیره شاخص‌ها
    for n, val in ind.items():
        df = pd.DataFrame([{"timestamp": now_ms, "open": val, "high": val, "low": val, "close": val, "volume": 0.0}])
        append_df_to_monthly_cpk(df, DOM_DIR, n, tf)

    # دامیننس هر ارز
    saved = 0
    for c in v:
        dom = c["mcap"] / tot * 100 if tot > 0 else 0
        df = pd.DataFrame([{"timestamp": now_ms, "open": dom, "high": dom, "low": dom, "close": dom, "volume": 0.0}])
        try:
            append_df_to_monthly_cpk(df, DOM_DIR, c["symbol"], tf)
            saved += 1
        except Exception: pass

    # source tag
    tf_tags = TAGS_DIR / tf
    tf_tags.mkdir(parents=True, exist_ok=True)
    with open(tf_tags / f"{datetime.now(timezone.utc).strftime('%Y-%m')}.jsonl", "a") as f:
        f.write(json.dumps({"ts_ms": now_ms, "tf": tf, "source": source, "coins": saved}) + "\n")

    return saved


def record_gap(now_ms, tf, reason):
    with open(GAPS_DIR / f"{tf}_gaps.jsonl", "a") as f:
        f.write(json.dumps({"ts_ms": now_ms, "tf": tf, "reason": reason, "recorded_at": datetime.now(timezone.utc).isoformat()}) + "\n")


def main():
    now_ms = int(time.time() * 1000)
    print(f"TF={INTRA_TF} MAX={MAX_COINS}")
    coins, used = None, None
    for n, fn in get_sources_ordered():
        coins = try_source(fn, n)
        if coins: used = n; break
    if not coins:
        print("ALL FAILED - gap recorded")
        record_gap(now_ms, INTRA_TF, "all_failed")
        sys.exit(1)
    saved = save_snapshot(coins, used, INTRA_TF, now_ms)
    print(f"OK source={used} | {saved} snapshot | {len(coins)} coins")


if __name__ == "__main__":
    main()

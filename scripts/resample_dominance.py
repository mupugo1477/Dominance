#!/usr/bin/env python3
"""resample_dominance.py - از 15m یا 1h، همه TFهای بالاتر را بساز"""
import os, sys, time
from pathlib import Path
import pandas as pd
from cpk_utils import save_df_as_cpk, load_cpk_as_df

SRC_DIR = Path("data/dominance_cmc")
TARGETS = {"30m": "30min", "1h": "1h", "4h": "4h", "1D": "1D", "1W": "W", "1M": "ME"}
SRC_TF = os.environ.get("SRC_TF", "1h")  # چه تایم‌فریمی به عنوان ورودی


def resample_one(df, freq):
    df = df.copy()
    df["ts"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df = df.set_index("ts").sort_index()
    r = df.resample(freq).last().dropna(how="all")
    if r.empty: return None
    r = r.reset_index()
    r["timestamp"] = r["ts"].astype("int64") // 10**6
    return r[["timestamp", "open", "high", "low", "close", "volume"]]


def main():
    print(f"Resample from {SRC_TF}")
    files_by_sym = {}
    pattern = f"*_{SRC_TF}_*.cpk" if SRC_TF != "1D" else f"*_{SRC_TF}.cpk"
    for f in SRC_DIR.glob(pattern):
        if SRC_TF == "1D":
            sym = f.stem.replace("_1D", "")
        else:
            sym = f.stem.rsplit("_", 2)[0]
        files_by_sym.setdefault(sym, []).append(f)
    print(f"{len(files_by_sym)} symbols")
    if not files_by_sym:
        print("No source files"); return

    for tf, freq in TARGETS.items():
        if tf == SRC_TF: continue
        tdir = Path(f"data/dominance_{tf}")
        tdir.mkdir(parents=True, exist_ok=True)
        saved = 0; t0 = time.time()
        for i, (sym, fl) in enumerate(files_by_sym.items(), 1):
            if i % 500 == 0: print(f"  [{tf}] {i}/{len(files_by_sym)} ({time.time()-t0:.0f}s)")
            dfs = []
            for f in sorted(fl):
                try: dfs.append(load_cpk_as_df(f))
                except Exception: pass
            if not dfs: continue
            df = pd.concat(dfs, ignore_index=True).sort_values("timestamp").drop_duplicates("timestamp")
            r = resample_one(df, freq)
            if r is None or r.empty: continue
            try:
                save_df_as_cpk(r, tdir / f"{sym}_{tf}.cpk")
                saved += 1
            except Exception: pass
        print(f"{tf}: {saved} files ({time.time()-t0:.0f}s)")


if __name__ == "__main__":
    main()

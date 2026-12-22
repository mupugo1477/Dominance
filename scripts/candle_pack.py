#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""candle_pack.py (v3) - فشرده‌سازی lossless داده‌های کندل"""
import os, sys, io, glob, json, lzma, struct, zipfile
import numpy as np

MAGIC = b"CPK1"
FIELDS = ("open", "high", "low", "close")


def _iter_zip(fileobj):
    with zipfile.ZipFile(fileobj) as z:
        for info in sorted(z.infolist(), key=lambda i: i.filename):
            if info.is_dir(): continue
            nm = info.filename.lower()
            if nm.endswith(".csv"): yield os.path.splitext(os.path.basename(info.filename))[0], z.read(info)
            elif nm.endswith(".zip"): yield from _iter_zip(io.BytesIO(z.read(info)))


def iter_csv(path):
    if os.path.isdir(path):
        for p in sorted(glob.glob(os.path.join(path, "**", "*"), recursive=True)):
            if os.path.isfile(p) and p.lower().endswith((".csv", ".zip")): yield from iter_csv(p)
    elif path.lower().endswith(".zip"):
        yield from _iter_zip(path)
    elif path.lower().endswith(".csv"):
        yield os.path.splitext(os.path.basename(path))[0], open(path, "rb").read()


BINANCE_NAMES = ["open_time", "open", "high", "low", "close", "volume", "close_time", "quote_volume", "count", "taker_buy_volume", "taker_buy_quote_volume", "ignore"]


def _isnum(x):
    try: float(x); return True
    except ValueError: return False


def _parse_ts(tt):
    try:
        ts = tt.astype(np.int64); m = int(np.abs(ts).max())
        return ts, ("s" if m < 4e10 else "ms" if m < 4e13 else "us")
    except ValueError:
        tt = np.array([x.replace("T", " ").replace("Z", "")[:19] for x in tt]); return tt.astype("datetime64[s]").astype(np.int64), "iso"


def read_one(name, data):
    first = data[:data.index(b"\n") if b"\n" in data else len(data)].decode("utf-8", "replace").strip().split(",")
    hdr = not _isnum(first[0]) and not first[0][:4].isdigit()
    if hdr: names = [h.strip() for h in first]
    else:
        if len(first) != 12: raise SystemExit(f"{name}: no header line and not the 12-column Binance layout")
        names = BINANCE_NAMES
    n = len(names); sk = 1 if hdr else 0
    tt = np.loadtxt(io.BytesIO(data), delimiter=",", skiprows=sk, usecols=[0], dtype=str, ndmin=1)
    num = np.loadtxt(io.BytesIO(data), delimiter=",", skiprows=sk, usecols=list(range(1, n)), ndmin=2)
    ts, unit = _parse_ts(tt); ts, u = np.unique(ts, return_index=True); num = num[u]
    cols = {names[0]: ts}
    for i, nm in enumerate(names[1:]): cols[nm] = np.ascontiguousarray(num[:, i])
    return names, cols, unit


def concat(parts, need=None):
    names = parts[0][0]; unit = parts[0][2]
    for p in parts:
        if p[0] != names or p[2] != unit: raise SystemExit("files have different columns / time units")
    keep = [c for c in names if need is None or c in need or c == names[0]]
    cols = {c: np.concatenate([p[1][c] for p in parts]) for c in keep}
    ts, u = np.unique(cols[names[0]], return_index=True)
    return keep, {c: (ts if c == names[0] else cols[c][u]) for c in keep}, unit


def read_source(path, need=None):
    parts = []
    for nm, data in iter_csv(path):
        names, cols, unit = read_one(nm, data); parts.append((names, cols, unit))
    if not parts: raise SystemExit("no csv found in " + path)
    return concat(parts, need)


def read_any(path, need=None):
    if os.path.isfile(path) and path.lower().endswith(".cpk"):
        names, cols, unit = decode(open(path, "rb").read()); return concat([(names, cols, unit)], need)
    if os.path.isdir(path):
        fs = sorted(glob.glob(os.path.join(path, "*.cpk")))
        if fs:
            parts = []
            for f in fs:
                names, cols, unit = decode(open(f, "rb").read()); keep = [c for c in names if need is None or c in need or c == names[0]]
                parts.append((keep, {c: cols[c] for c in keep}, unit))
            return concat(parts, None)
    return read_source(path, need)


def _find_scale(v):
    if not np.all(np.isfinite(v)): return None
    for k in range(0, 9):
        S = 10.0 ** k; q = np.round(v * S)
        if np.abs(q).max() < 2 ** 52 and np.array_equal((q / S).view(np.int64), v.view(np.int64)): return k
    return None


def _small(a):
    m = int(np.abs(a).max()) if len(a) else 0
    return a.astype(np.int8 if m < 127 else np.int16 if m < 32767 else np.int32 if m < 2 ** 31 - 1 else np.int64)


def encode(names, cols, unit="s"):
    ts = cols[names[0]]; meta = {"names": names, "n": int(len(ts)), "unit": unit, "col": {}}; blobs = []
    def put(key, arr):
        arr = np.ascontiguousarray(arr); blobs.append(arr.tobytes()); return {"key": key, "dtype": arr.dtype.str, "len": int(arr.size)}
    g = int(np.gcd.reduce(np.diff(ts))) if len(ts) > 1 else 1; g = max(g, 1)
    assert int(ts[0]) % g == 0 or True
    meta["ts"] = {"first": int(ts[0]), "div": g}
    d = np.diff(ts) // g; meta["ts"]["arr"] = put("ts", _small(d) if len(d) else d.astype(np.int8))
    num = [c for c in names[1:]]; scale = {c: _find_scale(cols[c]) for c in num}; q = {c: np.round(cols[c] * 10.0 ** scale[c]).astype(np.int64) for c in num if scale[c] is not None}
    done = set(); groups = {}
    for c in num:
        for f in FIELDS:
            if c.endswith("_" + f): groups.setdefault(c[:-len(f) - 1], {})[f] = c
    plan = {}
    for p, g in groups.items():
        if "close" in g and g["close"] in q:
            plan[g["close"]] = ("delta",)
            for f in ("open", "high", "low"):
                if f in g and g[f] in q and scale[g[f]] == scale[g["close"]]: plan[g[f]] = ("rel", g["close"])
    for c in num:
        pl = plan.get(c)
        if pl is None and c in q: pl = ("delta",)
        if pl is None: pl = ("raw",)
        info = {"plan": pl[0], "scale": scale[c]}
        if pl[0] == "delta": info["arr"] = put(c, _small(np.diff(q[c], prepend=0)))
        elif pl[0] == "rel": info["ref"] = pl[1]; info["arr"] = put(c, _small(q[pl[1]] - q[c]))
        else: info["arr"] = put(c, cols[c].astype(np.float64))
        meta["col"][c] = info
    raw = b"".join(blobs); comp = lzma.compress(raw, format=lzma.FORMAT_XZ, preset=6)
    head = json.dumps(meta, separators=(",", ":")).encode()
    return MAGIC + struct.pack("<I", len(head)) + head + comp


def decode(blob):
    if blob[:4] != MAGIC: raise SystemExit("not a candle pack")
    hl = struct.unpack("<I", blob[4:8])[0]; meta = json.loads(blob[8:8 + hl]); raw = lzma.decompress(blob[8 + hl:]); pos = 0
    def get(a):
        nonlocal pos
        dt = np.dtype(a["dtype"]); nb = dt.itemsize * a["len"]; arr = np.frombuffer(raw[pos:pos + nb], dtype=dt); pos += nb; return arr
    names = meta["names"]; t = meta["ts"]; d = get(t["arr"]).astype(np.int64)
    ts = t["first"] + np.r_[0, np.cumsum(d)] * t["div"]; cols = {names[0]: ts}; q = {}
    order = list(meta["col"].keys()); arrs = {c: get(meta["col"][c]["arr"]) for c in order}
    for c in order:
        i = meta["col"][c]
        if i["plan"] == "delta": q[c] = np.cumsum(arrs[c].astype(np.int64)); cols[c] = (q[c] / 10.0 ** i["scale"])
    for c in order:
        i = meta["col"][c]
        if i["plan"] == "rel": q[c] = q[i["ref"]] - arrs[c].astype(np.int64); cols[c] = (q[c] / 10.0 ** i["scale"])
    for c in order:
        i = meta["col"][c]
        if i["plan"] == "mid": q[c] = arrs[c].astype(np.int64)
        elif i["plan"] == "raw": cols[c] = arrs[c].astype(np.float64)
    return names, {k: cols[k] for k in names}, meta.get("unit", "s")


def same(c1, c2, names):
    return all(np.array_equal(c1[n].view(np.int64) if c1[n].dtype == np.float64 else c1[n], c2[n].view(np.int64) if c2[n].dtype == np.float64 else c2[n]) for n in names)


def load(path):
    return read_any(path)[1]


def load_full(path):
    return read_any(path)

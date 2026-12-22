#!/usr/bin/env python3
"""proxy_test.py - تست پروکسی‌ها از proxy_sources.txt"""
import requests, time, random
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

SOURCES = Path("data/proxy_sources.txt")
OUT_RAW = Path("data/proxies_raw.txt")
OUT_WORKING = Path("data/proxies_working.txt")
OUT_RAW.parent.mkdir(parents=True, exist_ok=True)


def collect():
    urls = [l.strip() for l in SOURCES.read_text().splitlines() if l.strip()]
    proxies = set()
    for i, url in enumerate(urls, 1):
        try:
            r = requests.get(url, timeout=10)
            if r.status_code == 200:
                for line in r.text.split("\n"):
                    line = line.strip()
                    if line and ":" in line and len(line) < 30:
                        proxies.add(line)
        except Exception:
            pass
        if i % 10 == 0:
            print(f"  [{i}/{len(urls)}] مجموع: {len(proxies)}")
    return list(proxies)


def test_one(proxy, timeout=4):
    try:
        r = requests.get(
            "https://api.ipify.org",
            proxies={"http": f"http://{proxy}", "https": f"http://{proxy}"},
            timeout=timeout,
            headers={"User-Agent": "Mozilla/5.0"}
        )
        return proxy if r.status_code == 200 else None
    except Exception:
        return None


def main():
    raw = collect()
    print(f"✅ {len(raw)} پروکسی خام")
    OUT_RAW.write_text("\n".join(raw))

    random.shuffle(raw)
    sample = raw[:800]
    print(f"🔍 تست {len(sample)} نمونه...")

    working = []
    with ThreadPoolExecutor(max_workers=100) as ex:
        futures = [ex.submit(test_one, p) for p in sample]
        for i, f in enumerate(as_completed(futures, timeout=120), 1):
            try:
                r = f.result()
                if r:
                    working.append(r)
                    if i % 20 == 0:
                        print(f"  {i}/{len(sample)} — {len(working)} کارکرده")
            except Exception:
                pass

    OUT_WORKING.write_text("\n".join(working))
    print(f"✅ {len(working)} پروکسی کارکرده")


if __name__ == "__main__":
    main()

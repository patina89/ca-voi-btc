#!/usr/bin/env python3
"""
Thu thap du lieu on-chain BTC theo nhom vi (mien phi, chi dung thu vien chuan).

  - Phan bo BTC theo so du vi: bang "Bitcoin distribution" cua BitInfoCharts
  - Lich su cu: cac ban luu cua trang do tren Wayback Machine (archive.org)
  - Gia dong cua tuan: Kraken (XBTUSD)

Cach chay:
  python3 fetch_data.py              # them moc hom nay + cap nhat gia
  python3 fetch_data.py --backfill   # lay them lich su moi thang tu 2017 (moi lan toi da 5 phut)

Ket qua nam trong thu muc data/: cohorts.json, price.json, meta.json
"""
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.request

URL = "https://bitinfocharts.com/top-100-richest-bitcoin-addresses.html"
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
HEAD = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}
# Nhom: 0 Tom <1 | 1 Cua 1-10 | 2 Ca 10-100 | 3 Ca map 100-1k | 4 Ca voi 1k-10k | 5 Khong lo >10k
BOUNDS = [1, 10, 100, 1000, 10000]
BACKFILL_MINUTES = 5    # moi lan chay chi lay lich su toi da 5 phut, lay dan moi ngay
RANGE = re.compile(r"[\[\(]\s*([\d,\.]+)\s*-\s*([\d,\.]+)\s*[\)\]]")


def get(url, timeout=60):
    req = urllib.request.Request(url, headers=HEAD)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def num(s):
    try:
        return float(s.replace(",", "").strip())
    except ValueError:
        return None


def text(html):
    return re.sub(r"<[^>]+>", " ", html).replace("&nbsp;", " ").strip()


def parse(html):
    """Tra ve [tom, cua, ca, ca map, ca voi, khong lo] (so BTC) hoac None."""
    cohorts = [0.0] * 6
    rows = 0
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S | re.I):
        cells = [text(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.S | re.I)]
        if len(cells) < 4:
            continue
        m = RANGE.search(cells[0])
        if not m:
            continue
        lo = num(m.group(1))
        if lo is None:
            continue
        coins = None
        for c in cells[1:]:
            mm = re.search(r"([\d,\.]+)\s*BTC", c)
            if mm:
                coins = num(mm.group(1))
                break
        if coins is None:
            mm = re.search(r"[\d,\.]+", cells[3])
            coins = num(mm.group(0)) if mm else None
        if coins is None:
            continue
        cohorts[sum(1 for b in BOUNDS if lo >= b)] += coins
        rows += 1
    total = sum(cohorts)
    if rows < 8 or not (1e6 < total < 2.2e7):
        return None
    return [round(x) for x in cohorts]


def load(name, default):
    try:
        with open(os.path.join(DATA, name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save(name, obj):
    os.makedirs(DATA, exist_ok=True)
    with open(os.path.join(DATA, name), "w", encoding="utf-8") as f:
        json.dump(obj, f, separators=(",", ":"))


def add(snaps, day, c):
    snaps = [s for s in snaps if s["d"] != day]
    snaps.append({"d": day, "c": c})
    return sorted(snaps, key=lambda s: s["d"])


def today():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")


def snapshot_today(snaps):
    c = parse(get(URL))
    if not c:
        raise RuntimeError("Khong doc duoc bang phan bo tu BitInfoCharts")
    print("Hom nay", today(), c)
    return add(snaps, today(), c)


def backfill(snaps):
    cdx = ("https://web.archive.org/cdx/search/cdx?url=bitinfocharts.com/top-100-richest-bitcoin-addresses.html"
           "&output=json&from=2017&filter=statuscode:200&collapse=timestamp:6&fl=timestamp")
    rows = json.loads(get(cdx, 60))[1:]
    have = {s["d"][:7] for s in snaps}
    print("Wayback co", len(rows), "thang")
    added = 0
    deadline = time.time() + BACKFILL_MINUTES * 60
    for (ts,) in rows:
        if time.time() > deadline:
            print("Het thoi gian cho lan nay; chay lai --backfill de lay tiep")
            break
        day = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"
        if day[:7] in have:
            continue
        try:
            c = parse(get(f"https://web.archive.org/web/{ts}id_/{URL}", 30))
        except Exception as e:
            print("  loi", day, e)
            time.sleep(4)
            continue
        if c:
            snaps = add(snaps, day, c)
            added += 1
            print("  +", day, c)
        else:
            print("  bo qua", day, "(khong doc duoc bang)")
        time.sleep(3)
    print("Da them", added, "moc lich su")
    return snaps


def prices():
    j = json.loads(get("https://api.kraken.com/0/public/OHLC?pair=XBTUSD&interval=10080"))
    if j.get("error"):
        raise RuntimeError(j["error"])
    key = next(k for k in j["result"] if k != "last")
    return [[dt.datetime.fromtimestamp(int(r[0]), dt.timezone.utc).strftime("%Y-%m-%d"), round(float(r[4]))]
            for r in j["result"][key]]


def main():
    ok = False
    snaps = load("cohorts.json", [])
    if "--backfill" in sys.argv:
        try:
            snaps = backfill(snaps)
            ok = True
        except Exception as e:
            print("CANH BAO backfill:", e)
    try:
        snaps = snapshot_today(snaps)
        ok = True
    except Exception as e:
        print("CANH BAO:", e)
    save("cohorts.json", snaps)

    old = {d: p for d, p in load("price.json", [])}
    try:
        for d, p in prices():
            old[d] = p
        ok = True
    except Exception as e:
        print("CANH BAO gia:", e)
    save("price.json", sorted([[d, p] for d, p in old.items()]))
    save("meta.json", {"updated": today(), "snapshots": len(snaps)})
    print("Tong so moc:", len(snaps), "| so tuan gia:", len(old))
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()

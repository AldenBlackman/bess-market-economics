"""
Download ISO New England ancillary service (reserve and regulation) prices for one year,
from ISO Express public CSV reports. No ISO-NE account needed.

Usage:
    python pull_isone_as.py 2025
    python pull_isone_as.py 2024

Saves into prices_<year>/ :
  isone_da_reserves_hourly.csv   Day-ahead reserve prices and designations (TMSR, TMNSR, TMOR,
                                 energy imbalance reserve). This market started March 1, 2025.
  isone_rt_reserves_hourly.csv   Final hourly real-time reserve prices by reserve zone.
  isone_regulation_5min.csv      Final five-minute regulation clearing prices (capacity + service).
  isone_da_strike_prices.csv     Day-ahead reserve strike prices (2025 only), used to estimate close-out charges.

Downloads one month at a time (falls back to one week at a time if a month fails), saves as it
goes, and skips anything already downloaded. If it stops, run the same command again.
"""
import csv
import io
import sys
import time
import warnings
from pathlib import Path

import pandas as pd
import requests

warnings.filterwarnings("ignore")

YEAR = int(sys.argv[1]) if len(sys.argv) > 1 else 2025
OUT = Path(f"prices_{YEAR}")
PARTS = OUT / "isone_as_parts"
PARTS.mkdir(parents=True, exist_ok=True)
BASE = "https://www.iso-ne.com/transform/csv/"

# file name -> (report URL piece, first date the report exists)
DATASETS = {
    "isone_da_reserves_hourly": ("daasreservedata?", "2025-03-01"),
    "isone_rt_reserves_hourly": ("finalhourlyreserveprice?", None),
    "isone_regulation_5min": ("fiveminrcp?type=final&", None),
    "isone_da_strike_prices": ("daasstrikeprices?", "2025-03-01"),
}


def get_csv(url, tries=3):
    """ISO Express needs a cookie from a normal page first; then the CSV link works."""
    for attempt in range(1, tries + 1):
        try:
            with requests.Session() as s:
                s.headers["User-Agent"] = "Mozilla/5.0 (student research script)"
                s.get("https://www.iso-ne.com/isoexpress/web/reports/pricing/-/tree/ancillary", timeout=60)
                r = s.get(url, timeout=180)
            if r.status_code == 200 and "csv" in r.headers.get("Content-Type", ""):
                return parse(r.text)
            raise RuntimeError(f"HTTP {r.status_code}, {r.headers.get('Content-Type')}")
        except Exception as ex:
            wait = 30 * attempt
            print(f"      failed ({attempt}/{tries}): {str(ex)[:120]}; waiting {wait}s")
            time.sleep(wait)
    return None


def parse(text):
    """ISO Express CSVs tag each row: C = comment, H = header, D = data, T = total/trailer."""
    header, rows = None, []
    for row in csv.reader(io.StringIO(text)):
        if not row:
            continue
        if row[0] == "H" and header is None:
            header = row[1:]
        elif row[0] == "D":
            rows.append(row[1:])
    if header is None or not rows:
        return pd.DataFrame()
    n = len(header)
    return pd.DataFrame([r[:n] + [None] * (n - len(r)) for r in rows], columns=header)


def chunks(first, step):
    start = pd.Timestamp(f"{YEAR}-01-01")
    if first is not None:
        start = max(start, pd.Timestamp(first))
    stop = pd.Timestamp(f"{YEAR}-12-31")
    s = start
    while s <= stop:
        e = min((s + pd.offsets.MonthEnd(0)) if step == "month" else s + pd.Timedelta(days=6), stop)
        yield s, e
        s = e + pd.Timedelta(days=1)


for name, (piece, first) in DATASETS.items():
    if first is not None and pd.Timestamp(first).year > YEAR:
        print(f"{name}: skipped (doesn't exist in {YEAR})")
        continue
    print(f"\n{name}")
    failed = []
    for s, e in chunks(first, "month"):
        part = PARTS / f"{name}_{s:%Y%m}.csv"
        if part.exists():
            print(f"   {s:%Y-%m}: already downloaded")
            continue
        print(f"   {s:%Y-%m}: downloading")
        df = get_csv(f"{BASE}{piece}start={s:%Y%m%d}&end={e:%Y%m%d}")
        if df is None or df.empty:
            print("   month failed; trying one week at a time")
            pieces = []
            for ws, we in chunks(None, "week"):
                if ws < s or we > e:
                    continue
                w = get_csv(f"{BASE}{piece}start={ws:%Y%m%d}&end={we:%Y%m%d}")
                if w is not None and not w.empty:
                    pieces.append(w)
                time.sleep(5)
            df = pd.concat(pieces) if pieces else None
        if df is None or df.empty:
            failed.append(f"{s:%Y-%m}")
            continue
        df.to_csv(part, index=False)
        print(f"      {len(df):,} rows")
        time.sleep(5)
    files = sorted(PARTS.glob(f"{name}_*.csv"))
    if files:
        full = pd.concat([pd.read_csv(f) for f in files]).drop_duplicates()
        full.to_csv(OUT / f"{name}.csv", index=False)
        print(f"   saved {OUT / (name + '.csv')}: {len(full):,} rows from {len(files)} months")
    if failed:
        print(f"   months that failed: {failed}. Wait a while, then run the same command again.")

print(f"\nDone. Combined files are in {OUT} (monthly pieces are kept in {PARTS}).")

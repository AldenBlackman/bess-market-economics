"""
Fill missing days in the CAISO price files with the actual CAISO data, then report coverage.

Usage:
    python fix_caiso_gaps.py 2024          # day-ahead energy + ancillary prices for 2024
    python fix_caiso_gaps.py 2024 --rt     # also the real-time 15-min file (optional; slow)

What it does: finds calendar days with no data in each file, re-downloads only those days
from CAISO OASIS in chunks of 28 days or less with long pauses (CAISO refuses requests that
come too fast), retries failures, merges the new rows in, removes duplicates and saves.
If a file is missing entirely, it downloads the whole year. Safe to run more than once.
"""
import sys
import time
from pathlib import Path

import pandas as pd
import gridstatus

args = [a for a in sys.argv[1:] if not a.startswith("--")]
YEAR = int(args[0]) if args else 2025
DIR = Path(f"prices_{YEAR}")
LOC = ["TH_SP15_GEN-APND"]
caiso = gridstatus.CAISO()

# file name -> (function that fetches a date range, column that identifies a series)
FILES = {
    "caiso_dam_hourly": (lambda s, e: caiso.get_lmp(s, end=e, market="DAY_AHEAD_HOURLY", locations=LOC, sleep=10), "Location"),
    "caiso_as_dam_hourly": (lambda s, e: caiso.get_as_prices(s, end=e, market="DAM", sleep=10), "Region"),
}
if "--rt" in sys.argv:
    FILES["caiso_rt_15min"] = (lambda s, e: caiso.get_lmp(s, end=e, market="REAL_TIME_15_MIN", locations=LOC, sleep=10), "Location")


def missing_days(df):
    want = pd.date_range(f"{YEAR}-01-01", f"{YEAR}-12-31").date
    if df.empty:
        return list(want)
    have = set(pd.to_datetime(df["Interval Start"], utc=True).dt.tz_convert("US/Pacific").dt.date)
    return [d for d in want if d not in have]


def runs_of(days):
    """Group days into runs of consecutive dates."""
    runs, start, prev = [], None, None
    for d in days:
        if start is None:
            start = prev = d
        elif (pd.Timestamp(d) - pd.Timestamp(prev)).days == 1:
            prev = d
        else:
            runs.append((start, prev))
            start = prev = d
    if start is not None:
        runs.append((start, prev))
    return runs


for name, (fetch, key) in FILES.items():
    path = DIR / f"{name}.csv"
    if path.exists():
        df = pd.read_csv(path)
    else:
        print(f"\n{name}: file not found, downloading the full year")
        df = pd.DataFrame(columns=["Interval Start", key])
    gaps = missing_days(df)
    print(f"\n{name}: {len(gaps)} missing days")

    new = []
    for a, b in runs_of(gaps):
        s = pd.Timestamp(a)
        while s <= pd.Timestamp(b):
            e = min(s + pd.Timedelta(days=27), pd.Timestamp(b))
            for attempt in range(1, 4):
                try:
                    print(f"   fetching {s.date()} to {e.date()} (try {attempt})")
                    new.append(fetch(s, e + pd.Timedelta(days=1)))
                    break
                except Exception as ex:
                    print(f"      failed: {type(ex).__name__}: {ex}; waiting 60s")
                    time.sleep(60)
            s = e + pd.Timedelta(days=1)
            time.sleep(15)

    if new:
        new = [n.astype({c: str for c in ["Interval Start", "Interval End", "Time"] if c in n}) for n in new]
        merged = pd.concat([df] + new)
        merged["_k"] = pd.to_datetime(merged["Interval Start"], utc=True)
        merged = merged[merged["_k"].dt.tz_convert("US/Pacific").dt.year == YEAR]
        merged = merged.drop_duplicates(subset=["_k", key]).sort_values(["_k", key]).drop(columns="_k")
        merged.to_csv(path, index=False)
        print(f"   saved {path}: {len(merged):,} rows, {len(missing_days(merged))} days still missing")

print("\n================ COVERAGE ================")
for f in sorted(DIR.glob("*.csv")):
    d = pd.read_csv(f)
    t = pd.to_datetime(d["Interval Start"], utc=True)
    key = "Location" if "Location" in d else ("Region" if "Region" in d else None)
    n_series = d[key].nunique() if key else 1
    print(f"{f.name:28s} rows={len(d):>8,}  hours per series≈{len(d) / n_series:>7,.0f}  "
          f"series={n_series}")

"""
Pull one year of wholesale prices for the battery project (ERCOT, CAISO, ISO-NE).

Usage (needs internet access to the grid operators' websites):
    pip install gridstatus pandas openpyxl
    python pull_battery_prices.py            # defaults to 2025
    python pull_battery_prices.py 2024       # or pick another year

Output: a folder "prices_<year>/" with one CSV per dataset, plus a summary printed at the end.
Each market is pulled separately, so if one fails the others still finish.
Expect roughly 10-30 minutes in total; CAISO and ISO-NE are fetched in chunks.
"""
import sys
import time
from pathlib import Path

import pandas as pd
import gridstatus

YEAR = int(sys.argv[1]) if len(sys.argv) > 1 else 2025
START, END = f"{YEAR}-01-01", f"{YEAR + 1}-01-01"
OUT = Path(f"prices_{YEAR}")
OUT.mkdir(exist_ok=True)

# Price points for each anchor project
ERCOT_POINTS = ["HB_HOUSTON", "LZ_HOUSTON", "HB_BUSAVG"]   # Sahara BESS, Brazoria Co. (Houston area)
CAISO_POINTS = ["TH_SP15_GEN-APND"]                        # Menifee Power Bank, Riverside Co. (SP15)
ISONE_POINTS = [".Z.SEMASS", ".H.INTERNAL_HUB"]            # Cranberry Point, Plymouth Co., MA (SEMA zone)

results = {}


def save(name, df):
    path = OUT / f"{name}.csv"
    df.to_csv(path, index=False)
    results[name] = df
    print(f"   saved {path}  ({len(df):,} rows)")


def step(label, fn):
    print(f"\n>> {label}")
    t = time.time()
    try:
        fn()
        print(f"   done in {time.time() - t:.0f}s")
    except Exception as e:  # keep going if one source fails
        print(f"   FAILED: {type(e).__name__}: {e}")


# ---------------- ERCOT ----------------
ercot = gridstatus.Ercot()


def ercot_dam():
    df = ercot.get_dam_spp(YEAR)
    save("ercot_dam_hourly", df[df["Location"].isin(ERCOT_POINTS)])


def ercot_rtm():
    df = ercot.get_rtm_spp(YEAR)
    save("ercot_rtm_15min", df[df["Location"].isin(ERCOT_POINTS)])


def ercot_as():
    # Day-ahead ancillary service clearing prices. ERCOT's public archive may only
    # keep recent days; if this fails, download the yearly file
    # "Historical DAM Clearing Prices for Capacity" (NP4-181-ER) from ercot.com instead.
    save("ercot_as_dam_hourly", ercot.get_as_prices(START, end=END))


# ---------------- CAISO ----------------
caiso = gridstatus.CAISO()


def caiso_dam():
    df = caiso.get_lmp(START, end=END, market="DAY_AHEAD_HOURLY", locations=CAISO_POINTS)
    save("caiso_dam_hourly", df)


def caiso_rt():
    df = caiso.get_lmp(START, end=END, market="REAL_TIME_15_MIN", locations=CAISO_POINTS)
    save("caiso_rt_15min", df)


def caiso_as():
    save("caiso_as_dam_hourly", caiso.get_as_prices(START, end=END, market="DAM"))


# ---------------- ISO-NE ----------------
isone = gridstatus.ISONE()


def isone_dam():
    df = isone.get_lmp(START, end=END, market="DAY_AHEAD_HOURLY", locations=ISONE_POINTS)
    save("isone_dam_hourly", df)


def isone_rt():
    df = isone.get_lmp(START, end=END, market="REAL_TIME_HOURLY", locations=ISONE_POINTS)
    save("isone_rt_hourly", df)


# ISO-NE reserve and regulation prices are not in gridstatus; download them from
# ISO Express > Pricing Reports (hourly reserve and regulation prices).

for label, fn in [
    ("ERCOT day-ahead settlement point prices", ercot_dam),
    ("ERCOT real-time settlement point prices", ercot_rtm),
    ("ERCOT day-ahead ancillary service prices", ercot_as),
    ("CAISO day-ahead LMPs", caiso_dam),
    ("CAISO real-time 15-min LMPs", caiso_rt),
    ("CAISO day-ahead ancillary service prices", caiso_as),
    ("ISO-NE day-ahead LMPs", isone_dam),
    ("ISO-NE real-time hourly LMPs", isone_rt),
]:
    step(label, fn)

# ---------------- quick sanity summary ----------------
print("\n================ SUMMARY ================")
for name, df in results.items():
    price_col = next((c for c in ["SPP", "LMP"] if c in df.columns), None)
    if price_col is None:
        print(f"{name}: {len(df):,} rows, columns: {list(df.columns)[:8]}")
        continue
    g = df.groupby("Location")[price_col]
    s = pd.DataFrame({"rows": g.size(), "mean $/MWh": g.mean(), "min": g.min(), "max": g.max()}).round(1)
    t = pd.to_datetime(df["Interval Start"])
    print(f"\n{name}  ({t.min()} to {t.max()})\n{s.to_string()}")
print(f"\nFiles are in {OUT.resolve()}.")

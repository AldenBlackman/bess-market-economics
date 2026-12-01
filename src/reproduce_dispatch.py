"""
Re-run the dispatch optimizer on the hourly prices stored in models/battery_dispatch_data.xlsx
and check that it reproduces the revenue totals used in the financial model.

Usage (from the repo root):
    python src/reproduce_dispatch.py

No market-data download is needed: the workbook holds every hour's energy and reserve prices
for each project-year. Small differences (<0.02%) come from prices rounded to 4 decimals.
"""
from pathlib import Path

import openpyxl
import pandas as pd

from dispatch import AS_DN, AS_UP, Battery, solve_day

ROOT = Path(__file__).resolve().parents[1]
WORKBOOK = ROOT / "models" / "battery_dispatch_data.xlsx"

# project -> (market, power MW, energy MWh), from EIA-860M (Aug 2026)
PROJECTS = {
    "Sahara": ("ERCOT", 408.7, 817.4),       # Sahara BESS, Brazoria Co., TX
    "Menifee": ("CAISO", 680.0, 2720.0),     # Menifee Power Bank, Riverside Co., CA
    "Cranberry": ("ISO-NE", 150.0, 300.0),   # Cranberry Point, Plymouth Co., MA
}


def main():
    wb = openpyxl.load_workbook(WORKBOOK, read_only=True)
    reference = {r[2]: r[7] for r in wb["Summary"].iter_rows(min_row=5, values_only=True) if r[2] and r[7]}

    print(f"{'Project-year':16s} {'Rebuilt ($)':>16s} {'Workbook ($)':>16s} {'Diff':>8s}")
    for tab in [t for t in wb.sheetnames if t != "Summary"]:
        market, power, energy = PROJECTS[tab.split()[0]]
        rows = list(wb[tab].iter_rows(values_only=True))
        df = pd.DataFrame(rows[1:], columns=rows[0])
        df["day"] = df["Local time"].str[:10]
        up = {n: h for n, h in AS_UP[market].items() if f"{n} price ($/MW-h)" in df}
        dn = {n: h for n, h in AS_DN[market].items() if f"{n} price ($/MW-h)" in df}
        bat = Battery(power, energy)

        total = 0.0
        for _, g in df.groupby("day", sort=False):
            price = g["Energy price ($/MWh)"].astype(float).to_numpy()
            reserve = {n: g[f"{n} price ($/MW-h)"].astype(float).to_numpy() for n in list(up) + list(dn)}
            o = solve_day(price, bat,
                          as_up={n: reserve[n] for n in up}, as_dn={n: reserve[n] for n in dn},
                          up_h=up, dn_h=dn)
            total += ((o["discharge"] - o["charge"]) * price).sum()
            total += sum((o[n] * reserve[n]).sum() for n in reserve)

        ref = reference[tab]
        print(f"{tab:16s} {total:16,.0f} {ref:16,.0f} {100 * (total / ref - 1):+7.3f}%")


if __name__ == "__main__":
    main()

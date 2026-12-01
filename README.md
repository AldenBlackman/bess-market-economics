# Utility-Scale Battery Storage Economics: ERCOT, CAISO, and ISO-NE

**Why do nearly identical battery plants earn so differently in Texas, California, and New England?**

This project models three real utility-scale battery projects, one representative of each market, using real hourly prices from 2023–2025. A perfect-foresight dispatch optimizer feeds a 15-year after-tax cash-flow model (LCOS, NPV, IRR).

*Dartmouth ENGS 174 (Energy Conversion), Fall 2026 · Alden Blackman with Emmanuel Olasoju*
*Portfolio write-up: [journeys.dartmouth.edu/aldenblackman](https://journeys.dartmouth.edu/aldenblackman/portfolio/evaluating-utility-scale-battery-storage-in-ercot-caiso-and-iso-ne/) · Final presentation: [slides (PDF)](docs/ENGS174_Battery_Markets.pdf)*

| Project | Market | Size | Duration | Market design |
|---|---|---|---|---|
| Sahara BESS (Brazoria Co., TX) | ERCOT | 409 MW / 817 MWh | 2 h | Energy-only: earns from price spikes and reserves |
| Menifee Power Bank (Riverside Co., CA) | CAISO | 680 MW / 2,720 MWh | 4 h | Resource adequacy (capacity) contracts + energy + reserves |
| Cranberry Point (Plymouth Co., MA) | ISO-NE | 150 MW / 300 MWh | 2 h | Forward Capacity Auction + energy |

## Key findings

- **Selling energy alone doesn't pay for a battery.** Levelized cost of storage is $155–199/MWh delivered, while the energy sells for an average of $51–83/MWh.
- **Capacity payments decide who gets close to profitable.** Menifee comes within 10% of break-even (NPV −$100M, IRR 3.9%), with 74% of its revenue from capacity contracts. Sahara has no capacity market and earns about a quarter of break-even (NPV −$260M).
- **ERCOT is boom or bust.** As ERCOT's battery fleet grew from 4.2 to 13.9 GW (2023–2025), real fleet revenue fell from $115 to $20/kW-yr. Sahara earns 36% of its annual revenue in its 10 best days, compared with 9% for Menifee.
- **Policy is the biggest single lever.** Without the 30% investment tax credit, Menifee's NPV falls from −$100M to −$472M.

## Method

1. **Prices.** Hourly day-ahead energy and ancillary-service prices for ERCOT (Houston hub), CAISO (SP15), and ISO-NE (SEMA zone), 2023–2025, pulled with [`gridstatus`](https://github.com/gridstatus/gridstatus) and ISO Express.
2. **Dispatch optimization** ([`src/dispatch.py`](src/dispatch.py)). One linear program per day (SciPy/HiGHS) with perfect foresight, co-optimizing energy arbitrage and reserves subject to:
   - power limits (discharge + up-reserves ≤ MW; charge + down-reserves ≤ MW)
   - 85% round-trip efficiency, at most one full cycle per day
   - reserve energy backing (1 h; ERCOT ECRS 2 h, Non-Spin 4 h)
   - at most 50% of MW in any one reserve product
3. **Realization factor.** Perfect foresight overstates what real operators earn. Modeled energy and reserve revenue is scaled down to match fleet earnings reported by each market monitor (ERCOT IMM, CAISO DMM).
4. **Financial model** ([`models/battery_project_financials.xlsx`](models/battery_project_financials.xlsx)). NREL ATB 2024 costs, 30% ITC, 5-year MACRS, 15-year life, 5.5% real discount rate. Capacity prices come from the CPUC 2025 RA benchmark and ISO-NE FCA 15–16. Outputs are LCOS, NPV, IRR, and sensitivity tables, all driven by live Excel formulas with a price-year switch.

## Repository layout

```
src/
  pull_battery_prices.py   Download a year of energy + ancillary prices (ERCOT, CAISO, ISO-NE)
  pull_isone_as.py         Download ISO-NE reserve and regulation prices from ISO Express
  fix_caiso_gaps.py        Re-fetch missing days from CAISO OASIS (it rate-limits heavily)
  dispatch.py              The daily perfect-foresight LP
  reproduce_dispatch.py    Re-run the optimizer on the stored prices and check the totals
docs/
  ENGS174_Battery_Markets.pdf       Final presentation slides
models/
  battery_dispatch_data.xlsx        Hourly prices + optimizer decisions for every project-year
  battery_project_financials.xlsx   Cash-flow model: LCOS, NPV, IRR, scenarios, sensitivities
```

## How to run

```bash
pip install -r requirements.txt

# Reproduce the dispatch results from the stored hourly prices (no download needed)
python src/reproduce_dispatch.py

# Or pull fresh price data (10–30 min; CAISO and ISO-NE are slow)
python src/pull_battery_prices.py 2025
python src/pull_isone_as.py 2025
python src/fix_caiso_gaps.py 2025
```

`reproduce_dispatch.py` re-solves every day of every project-year and matches the workbook's totals to within 0.02%. The small differences come from prices rounded to 4 decimals in the workbook.

## Data sources

- Project specs: U.S. EIA, Form EIA-860M generator inventory (Aug 2026)
- Prices: ERCOT, CAISO OASIS, and ISO-NE ISO Express via `gridstatus`; ERCOT DAM clearing prices for capacity (NP4-181)
- Costs: NREL Annual Technology Baseline 2024; cross-checked against Lazard LCOE+ (2026)
- Capacity prices: CPUC Resource Adequacy Report (2025 benchmark); ISO-NE FCA 15 and 16 results
- Calibration: Potomac Economics, ERCOT 2025 State of the Market; CAISO DMM battery reports

## Notes

- Results are an upper bound before the realization factor: the optimizer sees each day's prices in advance.
- ISO-NE's day-ahead reserve market (launched March 2025) is not in the main case. A separate what-if estimates it would add about $10–30/kW-yr for Cranberry Point, which isn't enough to break even.
- Code and analysis were developed with AI-assisted programming (Claude). I directed the methodology, validated outputs against EIA and market-monitor data, and built the final models.

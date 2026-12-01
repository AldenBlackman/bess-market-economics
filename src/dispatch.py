"""
Perfect-foresight battery dispatch: one linear program per day that co-optimizes
energy arbitrage and ancillary services.

For each day the optimizer knows every hour's energy and reserve prices in advance and
chooses, hour by hour, how many MW to charge, discharge, and hold in each reserve product
to maximize that day's revenue. Constraints:

  * Power:       discharge + up-reserves <= P      and      charge + down-reserves <= P
  * Energy:      0 <= state of charge <= E, battery starts each day empty
  * Efficiency:  round-trip efficiency split evenly between charging and discharging
  * Throughput:  at most `cycles_per_day` full discharges per day (warranty-style limit)
  * Reserves:    an up-reserve needs stored energy for the product's required duration at
                 both the start and end of the hour; a down-reserve needs empty room
  * Market size: at most `as_cap_frac` of P in any single reserve product

Solved with SciPy's HiGHS solver. Because prices are known in advance, results are an
upper bound on what a real operator earns; the financial model applies a realization
factor calibrated to market-monitor fleet revenue.
"""
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
import scipy.sparse as sp
from scipy.optimize import linprog

# Hours of stored energy needed per MW of each up-reserve, by market
AS_UP = {
    "ERCOT": {"REGUP": 1, "RRS": 1, "ECRS": 2, "NSPIN": 4},
    "CAISO": {"REGUP": 1, "SPIN": 1, "NSPIN": 1},
    "ISO-NE": {},  # ISO-NE reserves not modeled in the main case
}
# Hours of empty room needed per MW of each down-reserve
AS_DN = {
    "ERCOT": {"REGDN": 1},
    "CAISO": {"REGDN": 1},
    "ISO-NE": {},
}


@dataclass
class Battery:
    power_mw: float
    energy_mwh: float
    rte: float = 0.85            # round-trip efficiency (AC)
    cycles_per_day: float = 1.0  # max full discharges per day
    soc0: float = 0.0            # starting state of charge, fraction of E
    as_cap_frac: float = 0.5     # max share of MW in any one reserve product


def solve_day(price, bat, dt=1.0, as_up=None, as_dn=None, up_h=None, dn_h=None):
    """Optimize one day.

    price : (T,) energy price, $/MWh
    as_up, as_dn : dict product -> (T,) reserve price, $/MW-h
    up_h, dn_h : dict product -> hours of energy backing required
    Returns a dict of (T,) arrays: charge, discharge, soc, and one per reserve product (MW).
    """
    as_up, as_dn = as_up or {}, as_dn or {}
    ups, dns = list(as_up), list(as_dn)
    T, K = len(price), len(ups) + len(dns)
    P, E = bat.power_mw, bat.energy_mwh
    nv = 3 + K                      # variables per hour: charge, discharge, soc, reserves...
    ic = lambda t: nv * t
    idd = lambda t: nv * t + 1
    isoc = lambda t: nv * t + 2
    ias = lambda t, k: nv * t + 3 + k

    # Objective (linprog minimizes): pay to charge, earn from discharge and reserves
    cost = np.zeros(nv * T)
    for t in range(T):
        cost[ic(t)] = price[t] * dt
        cost[idd(t)] = -price[t] * dt
        for k, n in enumerate(ups):
            cost[ias(t, k)] = -as_up[n][t] * dt
        for k, n in enumerate(dns):
            cost[ias(t, len(ups) + k)] = -as_dn[n][t] * dt

    # State-of-charge balance: s_t = s_{t-1} + eff_c * c_t * dt - d_t * dt / eff_d
    eff = np.sqrt(bat.rte)
    s0 = bat.soc0 * E
    Aeq = sp.lil_matrix((T, nv * T))
    beq = np.zeros(T)
    for t in range(T):
        Aeq[t, isoc(t)] = 1
        Aeq[t, ic(t)] = -eff * dt
        Aeq[t, idd(t)] = dt / eff
        if t > 0:
            Aeq[t, isoc(t - 1)] = -1
        else:
            beq[t] = s0

    rows, rhs = [], []
    for t in range(T):
        # discharge + up-reserves <= P
        rows.append({idd(t): 1, **{ias(t, k): 1 for k in range(len(ups))}}); rhs.append(P)
        # charge + down-reserves <= P
        rows.append({ic(t): 1, **{ias(t, len(ups) + k): 1 for k in range(len(dns))}}); rhs.append(P)
        # up-reserves must be backed by stored energy at both the start and the end of the
        # hour (so the same MWh can't be both discharged and held in reserve)
        if ups:
            for at_end in (False, True):
                r = {ias(t, k): up_h[n] for k, n in enumerate(ups)}
                if at_end:
                    r[isoc(t)] = -1; b = 0
                elif t > 0:
                    r[isoc(t - 1)] = -1; b = 0
                else:
                    b = s0
                rows.append(r); rhs.append(b)
        # down-reserves need empty room to absorb energy at both the start and end of the hour
        if dns:
            for at_end in (False, True):
                r = {ias(t, len(ups) + k): dn_h[n] for k, n in enumerate(dns)}
                if at_end:
                    r[isoc(t)] = 1; b = E
                elif t > 0:
                    r[isoc(t - 1)] = 1; b = E
                else:
                    b = E - s0
                rows.append(r); rhs.append(b)
    # throughput: total discharge <= cycles_per_day * E
    rows.append({idd(t): dt for t in range(T)}); rhs.append(bat.cycles_per_day * E)

    Aub = sp.lil_matrix((len(rows), nv * T))
    for i, r in enumerate(rows):
        for j, v in r.items():
            Aub[i, j] = v

    bounds = []
    for _ in range(T):
        bounds += [(0, P), (0, P), (0, E)] + [(0, bat.as_cap_frac * P)] * K

    res = linprog(cost, A_ub=Aub.tocsr(), b_ub=rhs, A_eq=Aeq.tocsr(), b_eq=beq,
                  bounds=bounds, method="highs")
    if res.status != 0:
        raise RuntimeError(res.message)
    x = res.x.reshape(T, nv)
    out = {"charge": x[:, 0], "discharge": x[:, 1], "soc": x[:, 2]}
    for k, n in enumerate(ups + dns):
        out[n] = x[:, 3 + k]
    return out


def run_year(price, bat, market, as_prices=None, dt=1.0):
    """Dispatch a full year, one LP per local calendar day.

    price : pd.Series of $/MWh indexed by timezone-aware local timestamps
    as_prices : optional DataFrame of reserve prices ($/MW-h) on the same index,
                with columns named as in AS_UP / AS_DN for the market
    Returns an hourly DataFrame of decisions and revenue.
    """
    up = AS_UP[market] if as_prices is not None else {}
    dn = AS_DN[market] if as_prices is not None else {}
    frames = []
    for _, g in price.groupby(price.index.date):
        kw = {}
        if up or dn:
            a = as_prices.loc[g.index]
            kw = dict(as_up={n: a[n].to_numpy() for n in up},
                      as_dn={n: a[n].to_numpy() for n in dn},
                      up_h=up, dn_h=dn)
        o = solve_day(g.to_numpy(), bat, dt=dt, **kw)
        f = pd.DataFrame(o, index=g.index)
        f["price"] = g.to_numpy()
        f["energy_rev"] = (f.discharge - f.charge) * f.price * dt
        for n in list(up) + list(dn):
            f[f"{n}_price"] = as_prices.loc[g.index, n].to_numpy()
            f[f"{n}_rev"] = f[n] * f[f"{n}_price"] * dt
        frames.append(f)
    return pd.concat(frames)


def summarize(result):
    """Annual energy, ancillary, and total revenue ($) from run_year output."""
    as_cols = [c for c in result if c.endswith("_rev") and c != "energy_rev"]
    energy = result.energy_rev.sum()
    anc = result[as_cols].sum().sum() if as_cols else 0.0
    return {"energy": energy, "ancillary": anc, "total": energy + anc}

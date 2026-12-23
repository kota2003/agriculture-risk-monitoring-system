"""Phase 05 Step 04a — are the temperature changes an artefact of SILO?

SILO interpolates station observations that are not homogenised. The same trend
model is fitted here to the coldest August–October night and the hottest
September–October day at each ACORN-SAT station (homogenised by the Bureau of Meteorology) that lies in the cropping
area, and to the SILO cell at the station. If the two agree in sign and size,
the changes found in Step 04a are not produced by the interpolation or by
changes in the station network.

Usage:
    python scripts/phase05_s04a_checks.py

Output:
    outputs/tables/phase05_s04a_check_acorn.csv            one row per station
    outputs/tables/phase05_s04a_check_acorn_by_decade.csv  SILO minus ACORN-SAT
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from src.indicators._base import get_cropping_cells  # noqa: E402
from src.models import evt  # noqa: E402
from src.models import evt_trend as tr  # noqa: E402
from src.models.block_maxima import BLOCK_VARIABLES, load_block_series  # noqa: E402
from src.paths import DATA_PROCESSED, DATA_RAW, TABLES_DIR  # noqa: E402

CASES = {"tnn_aug_oct": ("tmin", "min"), "txx_sep_oct": ("tmax", "max")}
STATIONS: Path = DATA_RAW / "acorn_sat" / "station_list.csv"
ACORN_DIR: Path = DATA_PROCESSED / "bom_acornsat"
MAX_DISTANCE = 0.1  # degrees between a station and its cropping cell
MAX_MISSING_DAYS = 7  # in the window, for a season to count
MIN_SEASONS = 55  # of 64


def station_extremes(path: Path, var, kind: str, years: np.ndarray) -> np.ndarray:
    """Seasonal extreme per year at one station; NaN if the season is incomplete."""
    d = pd.read_csv(path, usecols=[0, 1], names=["date", "value"], skiprows=2)
    d["date"] = pd.to_datetime(d["date"], errors="coerce")
    d = d.dropna()
    d = d[d["date"].dt.month.isin(var.months)]
    g = d.groupby(d["date"].dt.year)["value"].agg([kind, "count"])
    full = sum(pd.Period(f"2001-{m:02d}").days_in_month for m in var.months)
    g.loc[g["count"] < full - MAX_MISSING_DAYS, kind] = np.nan
    return g[kind].reindex(years).to_numpy()


def level_change(extremes: np.ndarray, t: np.ndarray, var) -> tuple[float, bool]:
    """Change in the 20-season level, first to last climate (°C)."""
    ok = np.isfinite(extremes)
    y = var.sign * extremes[ok]
    lm = evt.sample_lmoments(y)
    fit = tr.fit_trend((y - lm.l1) / lm.l2, t[ok], "location")
    q = tr.quantities(fit, var, np.atleast_1d(lm.l1), np.atleast_1d(lm.l2), np.ones(1))
    return float(q[tr.QUANTITIES.index("level20_change")]), fit.converged


def compare(name: str, cells: pd.DataFrame, stations: pd.DataFrame):
    var = BLOCK_VARIABLES[name]
    folder, kind = CASES[name]
    silo = load_block_series(name)
    years = silo["block"].values
    t = tr.season_time(years)
    rows, gaps = [], []
    for s in stations.itertuples():
        path = ACORN_DIR / folder / f"{s.station_id:06d}.daily.csv"
        d = np.hypot(cells["lat"] - s.latitude, cells["lon"] - s.longitude)
        if not path.exists() or d.min() > MAX_DISTANCE:
            continue
        obs = station_extremes(path, var, kind, years)
        seen = np.isfinite(obs)
        if seen.sum() < MIN_SEASONS:
            continue
        cell = var.sign * silo.values[:, int(d.argmin())].astype(float)
        a, ok_a = level_change(obs, t, var)
        b, ok_b = level_change(np.where(seen, cell, np.nan), t, var)  # same seasons
        if not (ok_a and ok_b):
            continue
        gaps.append(cell - obs)
        rows.append(
            {
                "variable": name,
                "station_id": s.station_id,
                "name": s.name,
                "aagis_code": cells["aagis_code"].iloc[int(d.argmin())],
                "seasons": int(seen.sum()),
                "acorn_change": a,
                "silo_change": b,
                "difference": b - a,
                "season_correlation": np.corrcoef(obs[seen], cell[seen])[0, 1],
                "mean_silo_minus_acorn": float(np.mean(cell[seen] - obs[seen])),
            }
        )
    gap = pd.DataFrame(np.array(gaps).T, index=years)
    by_decade = gap.groupby(gap.index // 10 * 10).mean().median(axis=1)
    decades = by_decade.rename("silo_minus_acorn").rename_axis("decade").reset_index()
    return pd.DataFrame(rows).sort_values(["aagis_code", "station_id"]), decades.assign(
        variable=name
    )


def main() -> None:
    cells = get_cropping_cells()
    stations = pd.read_csv(STATIONS)
    parts = [compare(n, cells, stations) for n in CASES]
    df = pd.concat([p[0] for p in parts], ignore_index=True)
    decades = pd.concat([p[1] for p in parts], ignore_index=True)
    for table, name in ((df, "acorn"), (decades, "acorn_by_decade")):
        path = TABLES_DIR / f"phase05_s04a_check_{name}.csv"
        tmp = path.with_suffix(".csv.part")
        table.to_csv(tmp, index=False, float_format="%.3f")
        tmp.replace(path)
    print(df.round(2).to_string(index=False))
    print(
        "\nSILO minus ACORN-SAT seasonal extreme, median over stations of decade means:"
    )
    print(decades.pivot(index="decade", columns="variable").round(2).to_string())
    for name, g in df.groupby("variable", sort=False):
        same = int((np.sign(g["acorn_change"]) == np.sign(g["silo_change"])).sum())
        r = np.corrcoef(g["acorn_change"], g["silo_change"])[0, 1]
        print(
            f"\n{name}: {len(g)} stations; median change ACORN-SAT "
            f"{g['acorn_change'].median():+.2f}, SILO {g['silo_change'].median():+.2f}, "
            f"difference {g['difference'].median():+.2f} °C "
            f"(SILO lower at {int((g['difference'] < 0).sum())}); same sign at {same}; "
            f"correlation of changes {r:.2f}"
        )


if __name__ == "__main__":
    main()

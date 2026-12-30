"""Phase 06 Step 04 — poor seasons, heat in dry seasons, shape of the responses.

Implements PROJECT_LOG, Phase 06 Step 01 (design), §7a, and closes the secondary
tests of §10 (Holm at 5% over three tests, wheat).

Usage:
    python scripts/phase06_s04_tail_and_shape.py [--crop wheat] [--n-draws 1000]
    (after phase06_s02_warm_days.py and phase06_s03_main_model.py)

Outputs (outputs/tables/), with <crop> in the name:
    phase06_s04_<crop>_quantiles.csv     coefficients at five quantiles, 0.1 less 0.5
    phase06_s04_<crop>_interaction.csv   heat by dryness, log yield and t/ha
    phase06_s04_<crop>_poor_season.csv   logistic model (exploratory)
    phase06_s04_<crop>_water_shape.csv   slopes of the piecewise water terms
    phase06_s04_<crop>_bands.csv         days in 2 °C bands (exploratory)
    phase06_s04_<crop>_secondary.csv     the three secondary tests

Expected, recorded in the design (§9): heat more harmful at the 0.1 quantile than at
the median (low confidence); more harmful when dry, a positive interaction (low);
water response steeper below SPI 0 than above (moderate).

Validation (exit code 1 on failure): all estimates finite; the median regression
gives SPI-12 a positive coefficient.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from src.models import season_bootstrap as sb  # noqa: E402
from src.models import yield_model as ym  # noqa: E402
from src.models import yield_results as yr  # noqa: E402
from src.models import yield_tail as yt  # noqa: E402
from src.paths import TABLES_DIR  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)


def _write_csv(df: pd.DataFrame, name: str) -> None:
    path = TABLES_DIR / name
    tmp = path.with_suffix(".csv.part")
    df.to_csv(tmp, index=False, float_format="%.6f")
    tmp.replace(path)
    log.info("Saved -> %s (%d rows)", path, len(df))


def quantiles(panel, counts) -> pd.DataFrame:
    d = ym.design(panel, ym.MAIN)
    est = yt.quantile_coefficients(d, d.weights)
    draws = {k: yt.quantile_draws(d, c) for k, c in counts.items()}
    low, mid = yt.QUANTILES.index(0.1), yt.QUANTILES.index(0.5)
    rows = []
    for j, name in enumerate(ym.MAIN.predictors):
        for i, q in enumerate(yt.QUANTILES):
            part = {k: v[:, i, j] for k, v in draws.items()}
            rows.append(
                {"predictor": name, "quantile": str(q)} | yt.summary(est[i, j], part)
            )
        gap = {k: v[:, low, j] - v[:, mid, j] for k, v in draws.items()}
        rows.append(
            {"predictor": name, "quantile": "0.1 less 0.5"}
            | yt.summary(est[low, j] - est[mid, j], gap)
        )
    return pd.DataFrame(rows)


def combinations(panel, spec, counts, terms) -> list[dict]:
    """Linear combinations of the coefficients of one model."""
    est = ym.fit(panel, spec)
    draws = {k: ym.bootstrap(panel, spec, c) for k, c in counts.items()}
    rows = []
    for name, weights in terms.items():
        w = np.array([weights.get(p, 0.0) for p in spec.predictors])
        part = {k: v @ w for k, v in draws.items()}
        rows.append({"quantity": name} | yt.summary(est.to_numpy() @ w, part))
    return rows


def interaction(panel, counts) -> pd.DataFrame:
    p = yt.add_interaction(panel)
    base = ym.MAIN._replace(predictors=(*ym.MAIN.predictors, yt.INTERACTION))
    terms = {"interaction": {yt.INTERACTION: 1.0}}
    terms |= {
        f"heat at SPI-12 {s:+d} from the regional mean": {
            ym.HEAT: 1.0,
            yt.INTERACTION: float(s),
        }
        for s in (-1, 0, 1)
    }
    rows = []
    for outcome in ("log_yield", "yield_t_ha"):
        spec = base._replace(outcome=outcome)
        rows += [{"outcome": outcome} | r for r in combinations(p, spec, counts, terms)]
    return pd.DataFrame(rows)


def water_shape(panel, counts) -> pd.DataFrame:
    rows = []
    for w in ym.WATER:
        a, b, c = w, f"{w}_over-1", f"{w}_over0"
        terms = {
            "slope below -1": {a: 1},
            "slope -1 to 0": {a: 1, b: 1},
            "slope above 0": {a: 1, b: 1, c: 1},
            "above 0 less -1 to 0": {c: 1},
        }
        found = combinations(panel, ym.CHECKS["C4"], counts, terms)
        rows += [{"index": w} | r for r in found]
    return pd.DataFrame(rows)


def poor_season(panel, counts) -> pd.DataFrame:
    d = ym.design(panel, ym.MAIN)
    region = panel["aagis_code"].to_numpy()[d.rows]
    y = yt.poor_seasons(d, region)
    ones = np.ones(y.size)
    x = np.column_stack([ones, sb.partial_out(d.nuisance, d.x, ones)])
    est = yt.logistic_fit(x, y, ones)
    draws = {
        k: np.array([yt.logistic_fit(x, y, c[d.season]) for c in cs])
        for k, cs in counts.items()
    }
    step = x[:, 1:].std(axis=0)

    def chance(b, j, s):
        return 100 / (1 + np.exp(-(b[..., 0] + s * step[j] * b[..., j + 1])))

    rows = []
    for j, name in enumerate(ym.MAIN.predictors):
        part = {k: v[:, j + 1] * step[j] for k, v in draws.items()}
        log_odds = yt.summary(est[j + 1] * step[j], part)
        rows.append(
            {
                "predictor": name,
                "step": step[j],
                "odds_ratio": np.exp(log_odds["estimate"]),
                "low": np.exp(log_odds["low"]),
                "high": np.exp(log_odds["high"]),
                "chance_at_average_pct": chance(est, j, 0),
                "chance_one_step_up_pct": chance(est, j, 1),
                "chance_one_step_down_pct": chance(est, j, -1),
                "poor_seasons": int(y.sum()),
                "n": y.size,
            }
        )
    share = pd.Series(y).groupby(sb.SEASONS[d.season]).mean().nlargest(5)
    log.info(
        "poor region-seasons: %d of %d; share of regions, worst seasons: %s",
        y.sum(),
        y.size,
        ", ".join(f"{s} {100 * v:.0f}%" for s, v in share.items()),
    )
    return pd.DataFrame(rows)


def bands(panel, counts) -> pd.DataFrame:
    p = yt.add_bands(panel, pd.read_parquet(ym.BANDS_PARQUET))
    names = [c for c in p.columns if c.startswith("band_")]
    spec = ym.MAIN._replace(predictors=(*ym.WATER, *names), heat="")
    rows = combinations(p, spec, counts, {n: {n: 1.0} for n in names})
    out = pd.DataFrame(rows).rename(columns={"quantity": "band"})
    out["mean_days"] = p[names].mean().to_numpy()
    return out


def main(crop: str, n_draws: int) -> None:
    panel = ym.load_panel(crop)
    counts = {k: sb.season_draws(n_draws, b) for k, b in sb.SCHEMES.items()}
    log.info("%s: %d region-seasons", crop, len(panel))
    tables = {}
    for name, f in (
        ("quantiles", quantiles),
        ("interaction", interaction),
        ("water_shape", water_shape),
        ("poor_season", poor_season),
        ("bands", bands),
    ):
        tables[name] = f(panel, counts)
        log.info("%s done", name)

    q, i = tables["quantiles"], tables["interaction"]
    gap = q[(q["predictor"] == ym.HEAT) & (q["quantile"] == "0.1 less 0.5")].iloc[0]
    cross = i[(i["outcome"] == "log_yield") & (i["quantity"] == "interaction")].iloc[0]
    s03 = pd.read_csv(TABLES_DIR / f"phase06_s03_{crop}_prediction.csv")
    s03 = s03.set_index("model")
    p_pred = float(s03.loc["M1", "p_against_previous"])
    # The claim is that hot days IMPROVE the prediction; a change for the worse is no
    # support, however regular. It is also what to expect without an effect: a
    # coefficient estimated near zero adds a little error in almost every season.
    if s03.loc["M1", "rmse_log"] >= s03.loc["M0", "rmse_log"]:
        p_pred = 1.0
    p = {
        "hot days improve the prediction of seasons left out": p_pred,
        "heat coefficient differs between quantiles 0.1 and 0.5": gap["p"],
        "heat coefficient depends on dryness (log scale)": cross["p"],
    }
    adjusted = yt.holm(p)
    tables["secondary"] = pd.DataFrame(
        [
            {
                "test": k,
                "p": v,
                "p_holm": adjusted[k],
                "supported": adjusted[k] < 0.05,
            }
            for k, v in p.items()
        ]
    )

    errors = [
        f"{k}: values not finite"
        for k, t in tables.items()
        if not np.isfinite(t.select_dtypes("number").to_numpy(dtype=float)).all()
    ]
    median = q[(q["predictor"] == "spi12_oct") & (q["quantile"] == "0.5")]
    if not median["estimate"].iloc[0] > 0:
        errors.append("SPI-12 not positive at the median")
    for e in errors:
        log.error("VALIDATION FAILED: %s", e)
    if errors:
        sys.exit(1)
    log.info("Validation PASSED")
    heat_step = yr.typical_departure(panel, ym.MAIN)
    for k, t in tables.items():
        _write_csv(t, f"phase06_s04_{crop}_{k}.csv")
    for k, t in tables.items():
        print(f"\n{k}:")
        print(t.round(4).to_string(index=False))
    print(
        f"\nOne standard deviation of hot days around the trend: {heat_step:.2f} days"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Phase 06 Step 04: tail and shape")
    parser.add_argument(
        "--crop", default="wheat", choices=["wheat", "barley", "canola"]
    )
    parser.add_argument("--n-draws", type=int, default=sb.N_DRAWS)
    a = parser.parse_args()
    main(a.crop, a.n_draws)

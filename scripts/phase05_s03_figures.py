"""Phase 05 Step 03b — figures for the stationary extreme value fits.

Usage:
    python scripts/phase05_s03_figures.py      (after phase05_s03_stationary_fits.py)

Outputs (outputs/figures/):
    phase05_s03_return_level_20_map.png     20-season level per cell
    phase05_s03_interval_width_map.png      width of its 95% interval
    phase05_s03_shape_ppcc_maps.png         shape used and PPCC per cell
    phase05_s03_qq_{variable}.png           QQ plots, one panel per region
    phase05_s03_return_curve_{variable}.png region-season return levels
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import xarray as xr  # noqa: E402

from src.indicators._base import get_cropping_cells  # noqa: E402
from src.models import evt_stationary as es  # noqa: E402
from src.models.block_maxima import (  # noqa: E402
    BLOCK_DIR,
    BLOCK_VARIABLES,
    broadacre_codes,
    load_block_series,
)
from src.paths import TABLES_DIR  # noqa: E402
from src.viz.maps import load_region_geometries  # noqa: E402
from src.viz.style import CMAP_ANOMALY, OKABE_ITO, apply_style, savefig  # noqa: E402

IN_DIR: Path = BLOCK_DIR.parent / "stationary"
BLUE, ORANGE, GREY = OKABE_ITO[0], OKABE_ITO[3], "#777777"

LABELS = {
    "cdd_apr_oct": ("Longest dry spell, Apr–Oct", "days", "YlOrBr"),
    "txx_sep_oct": ("Hottest day, Sep–Oct", "°C", "YlOrRd"),
    "tnn_aug_oct": ("Coldest night, Aug–Oct", "°C", "YlGnBu_r"),
    "ehf_max_jul_jun": ("Maximum EHF, Jul–Jun", "°C²", "YlOrRd"),
}


def _map(ax, regions, ds, values, *, cmap, label, vmin=None, vmax=None) -> None:
    ok = np.isfinite(values)
    if vmin is None:
        vmin, vmax = np.percentile(values[ok], [2, 98])
    regions.plot(ax=ax, color="#F4F4F4", edgecolor="#999999", linewidth=0.4)
    pts = ax.scatter(
        ds["lon"].values[ok],
        ds["lat"].values[ok],
        c=values[ok],
        s=1.1,
        marker="s",
        linewidths=0,
        cmap=cmap,
        vmin=vmin,
        vmax=vmax,
        rasterized=True,
    )
    ax.set(xlim=(112.5, 154.5), ylim=(-44.2, -15.5))
    ax.set_aspect(1.15)
    ax.axis("off")
    bar = plt.colorbar(pts, ax=ax, shrink=0.62, pad=0.01, extend="both")
    bar.set_label(label)


def maps(data: dict, regions) -> None:
    fig, axes = plt.subplots(2, 2, figsize=(12, 9.6), layout="constrained")
    for ax, (name, ds) in zip(axes.flat, data.items()):
        title, unit, cmap = LABELS[name]
        z = ds["level"].sel(period=20).values
        _map(ax, regions, ds, z, cmap=cmap, label=unit)
        ax.set_title(title)
    fig.suptitle("Level reached once in 20 seasons", fontweight="bold")
    savefig(fig, "phase05_s03_return_level_20_map")
    plt.close(fig)

    fig, axes = plt.subplots(2, 2, figsize=(12, 9.6), layout="constrained")
    for ax, (name, ds) in zip(axes.flat, data.items()):
        title, unit, _ = LABELS[name]
        width = (ds["level20_high"] - ds["level20_low"]).values
        _map(ax, regions, ds, width, cmap="cividis", label=unit)
        ax.set_title(title)
    fig.suptitle("Width of the 95% interval of the 20-season level", fontweight="bold")
    savefig(fig, "phase05_s03_interval_width_map")
    plt.close(fig)

    fig, axes = plt.subplots(4, 2, figsize=(11.5, 18), layout="constrained")
    for row, (name, ds) in zip(axes, data.items()):
        title = LABELS[name][0]
        xi, r = ds["xi"].values, ds["ppcc"].values
        _map(row[0], regions, ds, xi, cmap=CMAP_ANOMALY, label="ξ", vmin=-0.5, vmax=0.5)
        _map(row[1], regions, ds, r, cmap="cividis", label="PPCC", vmin=0.96, vmax=1)
        row[0].set_title(f"{title}: shape used")
        row[1].set_title(f"{title}: PPCC")
    savefig(fig, "phase05_s03_shape_ppcc_maps")
    plt.close(fig)


def _panels(title: str, xlabel: str, ylabel: str):
    fig, axes = plt.subplots(4, 5, figsize=(15, 11.5), layout="constrained")
    fig.suptitle(title, fontweight="bold")
    fig.supxlabel(xlabel)
    fig.supylabel(ylabel)
    return fig, axes.flat


def _panel_title(ax, shapes: pd.DataFrame, code: str) -> None:
    s = shapes.loc[code]
    notes = [
        text
        for flag, text in (
            (s["treatment"] == "cell-wise", "own shapes"),
            (s["small_region"], "few cells"),
            (s["weak_fit"], "weak fit"),
        )
        if flag
    ]
    name = s["region_name"]
    name = name if len(name) <= 30 else name[:29] + "…"
    ax.set_title(
        f"{code} {name}" + (f"\n({', '.join(notes)})" if notes else ""),
        fontsize=8.5,
        color=ORANGE if notes else "black",
    )


def qq_plots(name: str, ds: xr.Dataset, shapes: pd.DataFrame, cells, codes) -> None:
    """Ordered blocks on the Gumbel scale against Gumbel quantiles."""
    x = load_block_series(name).values.astype(float)
    fit = es.CellFit(ds["loc"].values, ds["scale"].values, ds["xi"].values, None)
    # finite limits, so that a season at a cell's fitted bound can still be ranked
    resid = np.sort(np.clip(es.gumbel_residuals(x, fit), -10, 50), axis=0)
    n = x.shape[0]
    q = -np.log(-np.log((np.arange(1, n + 1) - 0.44) / (n + 0.12)))
    z20 = ds["level"].sel(period=20).values
    region = cells["aagis_code"].astype(str).to_numpy()
    fig, axes = _panels(
        f"{LABELS[name][0]}: QQ plots of the fitted cells",
        "Standard Gumbel quantile",
        "Ordered seasons on the Gumbel scale",
    )
    for ax, code in zip(axes, codes):
        idx = np.flatnonzero((region == code) & np.isfinite(z20))
        r = resid[:, idx]
        middle = idx[np.argsort(z20[idx])[idx.size // 2]]
        lo, mid, hi = np.nanpercentile(r, [10, 50, 90], axis=1)
        ax.plot([-2, 5], [-2, 5], color=GREY, lw=1)
        ax.fill_between(q, lo, hi, color=BLUE, alpha=0.25, lw=0)
        ax.plot(q, mid, color=BLUE, lw=1.6)
        ax.plot(q, resid[:, middle], ".", color=ORANGE, ms=3.5)
        ax.set(xlim=(-2, 5), ylim=(-2.5, 7.5))
        _panel_title(ax, shapes, code)
    handles = [
        plt.Line2D([], [], color=BLUE, lw=1.6, label="Median over cells"),
        plt.Rectangle((0, 0), 1, 1, color=BLUE, alpha=0.25, label="10–90% of cells"),
        plt.Line2D([], [], color=ORANGE, ls="", marker=".", label="Median-level cell"),
    ]
    fig.legend(handles=handles, loc="outside lower right", ncols=3)
    savefig(fig, f"phase05_s03_qq_{name}")
    plt.close(fig)


def return_curves(name: str, shapes, cells, codes, curves, levels) -> None:
    """Region-season fits with their data and the typical-cell levels."""
    var = BLOCK_VARIABLES[name]
    x = load_block_series(name).values.astype(float)
    per_cell = xr.open_dataset(IN_DIR / f"{name}.nc")["loc"].values
    index = es.RegionIndex(cells, np.isfinite(per_cell))
    series = np.sort(index.mean(x), axis=0)
    n = series.shape[0]
    t = 1 / (1 - (np.arange(1, n + 1) - 0.44) / (n + 0.12))
    title, unit, _ = LABELS[name]
    fig, axes = _panels(
        f"{title}: return levels of the region-mean season",
        "Return period (seasons)",
        unit,
    )
    for ax, code in zip(axes, codes):
        c = curves[(curves["variable"] == name) & (curves["aagis_code"] == code)]
        z = levels[
            (levels["variable"] == name)
            & (levels["aagis_code"] == code)
            & (levels["product"] == "typical cell")
            & (levels["statistic"] == "mean")
        ]
        ax.fill_between(c["period"], c["low"], c["high"], color=BLUE, alpha=0.25, lw=0)
        ax.plot(c["period"], c["estimate"], color=BLUE, lw=1.6)
        obs = var.sign * series[:, index.regions.index(code)]
        ax.plot(t, obs, ".", color="black", ms=3.5)
        ax.plot(z["period"], z["estimate"], "D", color=ORANGE, ms=4)
        ax.set_xscale("log")
        ax.set_xlim(1.05, 130)
        ax.set_xticks([2, 5, 10, 20, 50], ["2", "5", "10", "20", "50"])
        ax.minorticks_off()
        _panel_title(ax, shapes, code)
    handles = [
        plt.Line2D([], [], color=BLUE, lw=1.6, label="Region season, GEV"),
        plt.Rectangle((0, 0), 1, 1, color=BLUE, alpha=0.25, label="95% interval"),
        plt.Line2D([], [], color="black", ls="", marker=".", label="Observed seasons"),
        plt.Line2D([], [], color=ORANGE, ls="", marker="D", label="Typical cell"),
    ]
    fig.legend(handles=handles, loc="outside lower right", ncols=4)
    savefig(fig, f"phase05_s03_return_curve_{name}")
    plt.close(fig)


def main() -> None:
    apply_style()
    text = {"aagis_code": str}
    cells = get_cropping_cells()
    codes = sorted(broadacre_codes())
    shapes = pd.read_csv(TABLES_DIR / "phase05_s03_shapes.csv", dtype=text)
    levels = pd.read_csv(TABLES_DIR / "phase05_s03_return_levels.csv", dtype=text)
    curves = pd.read_parquet(IN_DIR / "region_curves.parquet")
    data = {n: xr.open_dataset(IN_DIR / f"{n}.nc").load() for n in LABELS}
    maps(data, load_region_geometries())
    for name, ds in data.items():
        s = shapes[shapes["variable"] == name].set_index("aagis_code")
        qq_plots(name, ds, s, cells, codes)
        return_curves(name, s, cells, codes, curves, levels)
        print(f"{name}: figures written")


if __name__ == "__main__":
    main()

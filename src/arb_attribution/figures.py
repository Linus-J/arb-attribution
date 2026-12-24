"""The eight figures of the write-up. Input: reports/results.json (see scripts/07a_collect_results.py)."""

from pathlib import Path

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.axes import Axes
from matplotlib.colors import LinearSegmentedColormap, LogNorm

INK, SOFT, GRID = "#191919", "#666666", "#e6e6e6"
KIND = {"atomic": ("Atomic", "#257de0"), "cexdex": ("CEX-DEX", "#f47230")}
PART = {"searcher": ("Searcher", "#00b894"), "builder": ("Builder", "#f2a600"), "proposer": ("Proposer", "#ee7fac"), "base_fee": ("Base fee", "#bdbdbd")}
STYLE = {"font.family": "DejaVu Sans", "font.size": 10, "text.color": INK, "axes.labelcolor": SOFT, "xtick.color": SOFT, "ytick.color": SOFT, "axes.edgecolor": GRID,
         "axes.spines.top": False, "axes.spines.right": False, "axes.axisbelow": True, "grid.color": GRID, "grid.linewidth": 0.6, "savefig.dpi": 160, "legend.frameon": False}
VENUE = {"uniswap_v3": "Uniswap V3", "uniswap_v4": "Uniswap V4", "uniswap_v2": "Uniswap V2", "sushiswap_v2": "SushiSwap V2", "pancakeswap_v3": "PancakeSwap V3", "pancakeswap_v2": "PancakeSwap V2", "other": "Other exchanges"}


def _title(fig: plt.Figure, main: str, sub: str) -> None:
    h = fig.get_figheight()
    fig.text(0.01, 1 + 0.42 / h, main, fontsize=12.5, fontweight="bold", color=INK, va="bottom")
    fig.text(0.01, 1 + 0.12 / h, sub, fontsize=9.5, color=SOFT, va="bottom")


def _save(fig: plt.Figure, folder: Path, name: str) -> None:
    fig.savefig(folder / f"{name}.png", bbox_inches="tight", pad_inches=0.15, metadata={"Software": None})
    plt.close(fig)


def _percent(ax: Axes, axis: str, ticks: list[float]) -> None:
    (ax.set_xticks if axis == "x" else ax.set_yticks)(ticks, [f"{100 * t:.0f}%" for t in ticks])


def split(r: dict, folder: Path) -> None:
    rows = [("Atomic", r["atomic"]), ("Atomic, without\nthe pushed blocks", r["atomic"]["calm"]), ("CEX-DEX (estimate)", r["cexdex"]), ("CEX-DEX, without\nthe pushed blocks", r["cexdex"]["calm"])]
    fig, ax = plt.subplots(figsize=(7.6, 3.3), layout="constrained")
    for y, (_, d) in enumerate(rows):
        x = 0.0
        for k, (lab, col) in PART.items():
            ax.barh(y, d[k], left=x, height=0.62, color=col, edgecolor="white", linewidth=1.5, label=lab if y == 0 else None)
            if d[k] > 14:
                ax.text(x + d[k] / 2, y, f"{d[k]:.0f}", ha="center", va="center", fontsize=9)
            x += d[k]
        ax.text(x + 5, y, f"{d['gross']:.0f} ETH", va="center", fontweight="bold")
    ax.set_yticks(range(4), [x[0] for x in rows], color=INK)
    ax.invert_yaxis()
    ax.set(xlabel="Gross profit, ETH", xlim=(0, 420))
    ax.grid(axis="x")
    ax.tick_params(length=0)
    ax.legend(ncols=4, loc="upper center", bbox_to_anchor=(0.42, -0.2), labelcolor=INK)
    _title(fig, "Builders and proposers take most of the profit", "Arbitrage profit in one week. CEX-DEX: only trades with a gain, before exchange fees")
    _save(fig, folder, "1_split")


def distribution(r: dict, folder: Path) -> None:
    lo, hi = -0.5, 1.5
    fig, axes = plt.subplots(1, 2, figsize=(8.4, 3), sharey=True, layout="constrained")
    for ax, (kind, (lab, _)) in zip(axes, KIND.items(), strict=True):
        for y, (k, (_, col)) in enumerate(PART.items()):
            q = r[kind]["quantiles"][k]
            a, b = max(q[0], lo), min(q[4], hi)
            ax.plot([a, b], [y, y], color=col, lw=2, solid_capstyle="butt")
            ax.plot(q[1:4:2], [y, y], color=col, lw=11, solid_capstyle="butt")
            ax.plot(q[2], y, "o", color="white", mec=INK, mew=1.4, ms=7)
            ax.text(q[2], y - 0.36, f"{100 * q[2]:.0f}%", ha="center", fontsize=9, bbox={"fc": "white", "ec": "none", "pad": 0.8})
            for end, mark, cut in ((lo, "<", q[0] < lo), (hi, ">", q[4] > hi)):
                if cut:
                    ax.plot(end, y, mark, color=col, ms=7, clip_on=False)
        ax.set_title(f"{lab}, {r[kind]['trades']:,} trades", loc="left", fontsize=10, color=INK)
        ax.set_xlim(lo, hi)
        _percent(ax, "x", [-0.5, 0, 0.5, 1, 1.5])
        ax.axvline(0, color=SOFT, lw=0.8)
        ax.grid(axis="x")
        ax.tick_params(length=0)
        ax.set_xlabel("Share of the trade's gross profit")
    axes[0].set_yticks(range(4), [x[0] for x in PART.values()], color=INK)
    axes[0].set_ylim(3.5, -0.65)
    _title(fig, "In a typical atomic arb, the burned base fee is the largest part", "Each trade counted once. Dot: median. Thick bar: middle half. Thin line: 5% to 95% (arrow: goes further)")
    _save(fig, folder, "2_distribution")


def concentration(r: dict, folder: Path) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(8.4, 3.4), sharey=True, layout="constrained")
    for ax, who in zip(axes, ("searchers", "builders"), strict=True):
        for kind, (lab, col) in KIND.items():
            d = r[kind][who]
            ax.plot(d["rank"], d["share"], color=col, lw=2, marker="o", ms=4, markevery=[0, 1, 2, 3, 4], label=lab)
            calm = r[kind]["calm"][who]
            ax.plot(calm["rank"], calm["share"], color=col, lw=1.5, ls=(0, (4, 2)), label=f"{lab}, without the pushed blocks")
        ax.set_xscale("log")
        ax.set_xticks([1, 2, 5, 10, 100, 1000], ["1", "2", "5", "10", "100", "1,000"])
        ax.minorticks_off()
        ax.set(xlim=(0.9, 1000), ylim=(0, 1.02), xlabel=f"Number of {who}, largest first")
        ax.set_title(who.capitalize(), loc="left", fontsize=10, color=INK)
        ax.grid()
        ax.tick_params(length=0)
    _percent(axes[0], "y", [0, 0.25, 0.5, 0.75, 1])
    axes[0].set_ylabel("Share of gross profit")
    axes[1].legend(loc="lower right", labelcolor=INK)
    _title(fig, "A few searchers and builders handle most of the CEX-DEX profit", "Running share of gross profit held by the largest. Builders include validators who build their own blocks")
    _save(fig, folder, "3_concentration")


def size(r: dict, folder: Path) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(8.4, 3.4), sharey=True, layout="constrained")
    for ax, (lab, f) in zip(axes, (("All trades of a size together", lambda s: s["searcher"] / s["gross"]), ("Median trade", lambda s: s["median_searcher"])), strict=True):
        for kind, (name, col) in KIND.items():
            y = [f(s) for s in r[kind]["sizes"]]
            ax.plot(y, color=col, lw=2, marker="o", ms=6, label=name)
            ax.annotate(f"{100 * y[-1]:.0f}%", (5, y[-1]), xytext=(8, 0), textcoords="offset points", va="center", fontsize=9)
        ax.set_xticks(range(6), ["up to\n0.0001", "to\n0.001", "to\n0.01", "to\n0.1", "to 1", "over 1"])
        ax.set_xlim(-0.3, 5.7)
        ax.axhline(0, color=SOFT, lw=0.8)
        ax.set_title(lab, loc="left", fontsize=10, color=INK)
        ax.set_xlabel("Gross profit of the trade, ETH")
        ax.grid(axis="y")
        ax.tick_params(length=0)
    _percent(axes[0], "y", [-0.4, -0.2, 0, 0.2, 0.4, 0.6])
    axes[0].set_ylabel("Share the searcher keeps")
    axes[1].legend(loc="lower right", labelcolor=INK)
    _title(fig, "Bigger atomic arbs do not leave the searcher a clearly bigger share", "CEX-DEX: only trades with a gain, hedged at block time, before exchange fees")
    _save(fig, folder, "4_size")


def venues(r: dict, folder: Path) -> None:
    order = sorted(VENUE, key=lambda v: -sum(r[k]["legs"]["venue"][v][1] for k in KIND))
    tiers = list(r["atomic"]["legs"]["tier"])
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.9), layout="constrained")
    for ax, what, keys, labels in ((axes[0], "venue", order, [VENUE[v] for v in order]), (axes[1], "tier", tiers, tiers)):
        for i, (kind, (lab, col)) in enumerate(KIND.items()):
            d = r[kind]["legs"][what]
            total = sum(x[1] for x in d.values())
            for y, k in enumerate(keys):
                v = d[k][1] / total
                ax.barh(y + (i - 0.5) * 0.4, v, height=0.37, color=col, label=lab if y == 0 else None)
                ax.text(v + 0.01, y + (i - 0.5) * 0.4, f"{100 * v:.0f}%" if v >= 0.01 else "<1%", va="center", fontsize=8.5)
        ax.set_yticks(range(len(keys)), labels, color=INK)
        ax.invert_yaxis()
        ax.set_xlim(0, 0.85)
        _percent(ax, "x", [0, 0.2, 0.4, 0.6, 0.8])
        ax.grid(axis="x")
        ax.tick_params(length=0)
        ax.set_xlabel("Share of gross profit")
    axes[0].set_title("Exchange", loc="left", fontsize=10, color=INK)
    axes[1].set_title("Pool fee (without other exchanges)", loc="left", fontsize=10, color=INK)
    axes[1].legend(loc="lower right", labelcolor=INK)
    _title(fig, "Uniswap V3 brings the largest part of the profit", "Profit of a trade divided equally over its swaps. Fee ranges include their upper end")
    _save(fig, folder, "5_venues")


def time(r: dict, folder: Path) -> None:
    fig, ax = plt.subplots(figsize=(7.6, 3.5), layout="constrained")
    x = np.arange(0, 169) / 24
    for kind, (lab, col) in KIND.items():
        y = [0, *r["hours"][kind]]
        ax.plot(x, y, color=col, lw=2)
        ax.text(7.06, y[-1], f"{lab}\n{y[-1]:.0f} ETH", va="center", color=INK)
    for h in (r["hours"]["push_hours"][0], r["hours"]["push_hours"][-1]):
        ax.axvline(h / 24, color=SOFT, lw=0.8, ls=(0, (4, 3)), zorder=0)
    n = sum(h < 24 for h in r["hours"]["push_hours"])
    ax.text(r["hours"]["push_hours"][0] / 24 + 0.06, 352, f"{n} pushed blocks\nwithin 20 minutes", va="top", fontsize=9, color=SOFT)
    ax.text(r["hours"]["push_hours"][-1] / 24 + 0.06, 40, "1 pushed block", va="top", fontsize=9, color=SOFT)
    ax.set_xticks(np.arange(7) + 0.5, [f"{d} Dec" for d in range(7, 14)])
    ax.set(xlim=(0, 7), ylim=(0, 385), ylabel="Gross profit so far, ETH")
    ax.grid(axis="y")
    ax.tick_params(length=0)
    _title(fig, "A few minutes made a large part of the week's profit", "Running total by hour, 2026, UTC")
    _save(fig, folder, "6_time")


def timing(r: dict, folder: Path) -> None:
    d = r["timing"]
    fig, ax = plt.subplots(figsize=(7.6, 3.4), layout="constrained")
    for k, lab, col, dy in (("followers", "Operators found by the test", KIND["cexdex"][1], 10), ("public", "Users of public contracts", "#8c8c8c", -14)):
        ax.plot(d["seconds"], d[k], color=col, lw=2, marker="o", ms=4)
        ax.annotate(lab, (60, d[k][-1]), xytext=(0, dy), textcoords="offset points", ha="right", va="center")
    ax.axhline(0, color=SOFT, lw=0.8)
    ax.axvline(0, color=SOFT, lw=0.8, ls=(0, (4, 3)))
    ax.text(-1, 5.1, "block time", ha="right", va="top", fontsize=9, color=SOFT)
    ax.set(xlim=(-62, 62), ylim=(-6.5, 5.3), xlabel="Time of the Binance price, seconds after the block", ylabel="Median gain, hundredths of a percent")
    ax.grid(axis="y")
    ax.tick_params(length=0)
    _title(fig, "The operators' trades fit the price at block time better than older prices", "Median gain of all their trades, losing ones included, at the Binance price of another moment")
    _save(fig, folder, "7_timing")


def best_size(r: dict, folder: Path) -> None:
    h = r["sizing"]["hist"]
    grid = np.full((h["n"], h["n"]), np.nan)
    for i, j, n in h["cells"]:
        grid[j, i] = n
    edges = np.linspace(h["lo"], h["hi"], h["n"] + 1)
    fig, ax = plt.subplots(figsize=(6.2, 5.2), layout="constrained")
    ax.plot(edges[[0, -1]], edges[[0, -1]], color="#f47230", lw=1, zorder=1)
    m = ax.pcolormesh(edges, edges, grid, norm=LogNorm(1, np.nanmax(grid)), cmap=LinearSegmentedColormap.from_list("blue", ["#cfe2f9", "#257de0", "#0b2f5e"]), zorder=2)
    ax.text(2.6, 2.75, "real = best", color=SOFT, ha="right", rotation=45, rotation_mode="anchor", fontsize=9)
    t = [-6, -4, -2, 0, 2]
    names = ["0.000001", "0.0001", "0.01", "1", "100"]
    ax.set_xticks(t, names)
    ax.set_yticks(t, names)
    ax.set(xlabel="Best input, ETH", ylabel="Real input, ETH", aspect="equal")
    ax.grid()
    cb = fig.colorbar(m, ax=ax, shrink=0.6, pad=0.02)
    cb.outline.set_visible(False)
    cb.set_label("Arbs per cell", color=SOFT)
    cb.set_ticks([1, 10, 100], labels=["1", "10", "100"])
    cb.ax.minorticks_off()
    _title(fig, "Simulated atomic arbs are traded at almost the best size", f"{h['shown']:,} arbs that could be simulated and start in WETH. Log scales, a cell covers a factor of 1.4")
    _save(fig, folder, "8_best_size")


def draw_all(r: dict, folder: Path) -> list[str]:
    """Draw every figure into `folder` and return the file names in order."""
    folder.mkdir(parents=True, exist_ok=True)
    with plt.rc_context(STYLE):
        for f in (split, distribution, concentration, size, venues, time, timing, best_size):
            f(r, folder)
    return sorted(p.name for p in folder.glob("[1-8]_*.png"))

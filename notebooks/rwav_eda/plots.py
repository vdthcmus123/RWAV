"""Các hàm vẽ dùng chung cho notebook EDA. Mỗi hàm nhận dữ liệu đã chuẩn bị, trả về Figure.

Nguyên tắc: nét mảnh, lưới chìm, nhãn trực tiếp có chọn lọc, không trục kép,
màu theo vai trò (xem theme.py).
"""

from __future__ import annotations

from collections.abc import Sequence

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib import colors as mcolors
from matplotlib import patheffects as pe
from matplotlib.lines import Line2D
from matplotlib.patches import Patch, Rectangle

from rwav_eda import geo
from rwav_eda.theme import (
    AQI_LEVELS,
    AXIS,
    BLUE_RAMP,
    CAT,
    CMAP_AQI,
    CMAP_DIV,
    CMAP_HEAT,
    CONTEXT,
    GRID,
    HEAT_RAMP,
    INK,
    INK_2,
    MACRO_COLORS,
    MACRO_ORDER,
    MUTED,
    ORANGE_RAMP,
    REGION_NAMES,
    REGION_ORDER,
    SEASONS,
    SURFACE,
    fmt_vn,
    headline,
    label_color_on,
)

MONTHS_VN = ["T1", "T2", "T3", "T4", "T5", "T6", "T7", "T8", "T9", "T10", "T11", "T12"]
HALO = [pe.withStroke(linewidth=2.6, foreground=SURFACE)]


# ============================================================== helpers
def _cbar(fig, mappable, ax, label: str, orientation="horizontal", **kw):
    cb = fig.colorbar(mappable, ax=ax, orientation=orientation, fraction=kw.pop("fraction", 0.035),
                      pad=kw.pop("pad", 0.04), aspect=kw.pop("aspect", 40), **kw)
    cb.outline.set_visible(False)
    cb.ax.tick_params(labelsize=8, colors=INK_2, length=0)
    cb.set_label(label, color=INK_2, fontsize=8.5)
    return cb


def _macro_legend(ax, loc="lower left", title=None, sizes=False, **kw):
    handles = [Line2D([], [], marker="o", ls="", ms=7, mfc=MACRO_COLORS[m], mec=SURFACE, mew=1, label=m)
               for m in MACRO_ORDER]
    return ax.legend(handles=handles, loc=loc, title=title, handletextpad=0.3, borderaxespad=0.2, **kw)


def _region_sort(df: pd.DataFrame) -> pd.DataFrame:
    """Sắp trạm theo vùng (Bắc -> Nam), trong mỗi vùng theo vĩ độ giảm."""
    order = {r: i for i, r in enumerate(REGION_ORDER)}
    return df.assign(_r=df["region_code"].map(order)).sort_values(["_r", "lat"], ascending=[True, False]).drop(
        columns="_r")


def _region_separators(ax, region_codes: Sequence[str], orientation="h", label=True):
    """Kẻ vạch ngăn + ghi tên vùng cho heatmap có hàng là trạm."""
    codes = list(region_codes)
    starts = [0] + [i for i in range(1, len(codes)) if codes[i] != codes[i - 1]]
    ends = starts[1:] + [len(codes)]
    for s, e in zip(starts, ends, strict=True):
        if s > 0:
            if orientation == "h":
                ax.axhline(s - 0.5, color=SURFACE, lw=2.2)
            else:
                ax.axvline(s - 0.5, color=SURFACE, lw=2.2)
        if label and orientation == "h":
            name = REGION_NAMES.get(codes[s], codes[s])
            x = -label if isinstance(label, float) else -0.2
            ax.annotate("", xy=(x + 0.008, s - 0.35), xytext=(x + 0.008, e - 0.65), xycoords=ax.get_yaxis_transform(),
                        arrowprops={"arrowstyle": "-", "color": AXIS, "lw": 1.2})
            ax.text(x, (s + e - 1) / 2, name, transform=ax.get_yaxis_transform(), ha="right", va="center",
                    fontsize=7.5, color=INK, fontweight="semibold")


def _label_points(ax, xs, ys, texts, offsets=None, fontsize=7.5, color=INK_2):
    """Nhãn trực tiếp có chọn lọc: so le trên/dưới theo thứ tự x để hạn chế chồng chữ."""
    pts = sorted(zip(xs, ys, texts, strict=True), key=lambda p: p[0])
    for i, (x, y, t) in enumerate(pts):
        dx, dy = (offsets[i] if offsets is not None else ((-6, 14) if i % 2 else (8, -15)))
        ax.annotate(t, (x, y), xytext=(dx, dy), textcoords="offset points", fontsize=fontsize, color=color,
                    ha="right" if dx < 0 else "left", va="center", path_effects=HALO, zorder=6,
                    arrowprops={"arrowstyle": "-", "color": MUTED, "lw": 0.5, "shrinkA": 0, "shrinkB": 3})


# ============================================================== dữ liệu & bao phủ
def coverage_heatmap(cov: pd.DataFrame, st: pd.DataFrame, dataset: str = "era5", years=None):
    sub = cov[cov.dataset == dataset]
    years = years or (range(sub.year.min(), sub.year.max() + 1) if len(sub) else range(1995, 2025))
    meta = _region_sort(st)
    mat = np.zeros((len(meta), len(years)))
    pos = {s: i for i, s in enumerate(meta.index)}
    ycol = {y: j for j, y in enumerate(years)}
    for r in sub.itertuples():
        if r.station_id in pos and r.year in ycol:
            mat[pos[r.station_id], ycol[r.year]] = 1
    fig, ax = plt.subplots(figsize=(9, 0.13 * len(meta) + 1.2))
    ax.imshow(mat, aspect="auto", cmap=mcolors.ListedColormap([NEUTRAL_CELL, BLUE_RAMP[4]]), vmin=0, vmax=1,
              interpolation="nearest")
    ax.set_yticks(range(len(meta)))
    ax.set_yticklabels(meta["name"], fontsize=6.3)
    step = 5 if len(years) > 12 else 1
    ax.set_xticks(range(0, len(years), step))
    ax.set_xticklabels([years[i] for i in range(0, len(years), step)])
    ax.grid(False)
    for j in range(len(years) + 1):
        ax.axvline(j - 0.5, color=SURFACE, lw=0.6)
    _region_separators(ax, meta["region_code"].tolist(), label=False)
    done = int(mat.sum())
    pct = done / mat.size
    ax.set_title(f"{dataset.upper()}: {done:,} / {mat.size:,} trạm-năm đã tải ({pct:.0%})".replace(",", "."))
    ax.legend(handles=[Patch(color=BLUE_RAMP[4], label="đã có"), Patch(color=NEUTRAL_CELL, label="chưa tải")],
              loc="upper left", bbox_to_anchor=(1.0, 1.0))
    return fig


NEUTRAL_CELL = "#ecebe6"


# ============================================================== bản đồ
def map_panels(
    st: pd.DataFrame,
    values: dict[str, pd.Series],
    cmap,
    norm,
    cbar_label: str,
    title: str,
    subtitle: str | None = None,
    source: str | None = None,
    annotate: int = 2,
    fmt=lambda v: fmt_vn(v, 1),
    size: float = 34,
    scales: dict | None = None,
):
    """1..3 bản đồ cạnh nhau. `values`: {tiêu đề panel: Series theo station_id}.
    Mặc định chung một thang màu (cmap, norm); `scales` = {panel: (cmap, norm, nhãn)} để mỗi panel có thang riêng
    (bắt buộc khi các panel khác đơn vị)."""
    k = len(values)
    fig, axes = plt.subplots(1, k, figsize=(3.9 * k, 5.9), squeeze=False)
    sc = None
    for ax, (panel, ser) in zip(axes[0], values.items(), strict=True):
        geo.basemap(ax, labels=(ax is axes[0][0]))
        d = st.join(ser.rename("v"), how="inner").dropna(subset=["v"]).sort_values("v")
        p_cmap, p_norm, p_label = scales[panel] if scales else (cmap, norm, cbar_label)
        sc = ax.scatter(d.lon, d.lat, c=d.v, cmap=p_cmap, norm=p_norm, s=size, edgecolors=SURFACE, linewidths=0.8,
                        zorder=5)
        if scales:
            _cbar(fig, sc, ax, p_label, fraction=0.04, pad=0.02, aspect=30)
        if annotate and len(d):
            ext = pd.concat([d.head(annotate), d.tail(annotate)]).drop_duplicates().sort_values("lat")
            for i, r in enumerate(ext.itertuples()):
                ax.annotate(f"{r.name} {fmt(r.v)}", (r.lon, r.lat), xytext=(7, 5 if i % 2 else -7),
                            textcoords="offset points", fontsize=7, color=INK, path_effects=HALO, zorder=7,
                            arrowprops={"arrowstyle": "-", "color": MUTED, "lw": 0.5, "shrinkA": 0, "shrinkB": 3})
        ax.set_title(panel, loc="left", fontsize=10)
    if not scales:
        fig.subplots_adjust(wspace=0.03, left=0.01, right=0.99, top=0.95, bottom=0.12)
        _cbar(fig, sc, list(axes[0]), cbar_label, fraction=0.035, pad=0.03, aspect=55)
    headline(fig, title, subtitle, source, note="Bản đồ minh họa, không thể hiện đường biên chính thức")
    return fig


# ============================================================== nhiệt độ
def climograph_grid(monthly: pd.DataFrame, order: dict[str, str], title: str, source: str):
    """monthly: station_id, month, tmean, tmin, tmax, tmean_lo, tmean_hi (dao động giữa các năm)."""
    n = len(order)
    cols = 4
    rows = int(np.ceil(n / cols))
    fig, axes = plt.subplots(rows, cols, figsize=(11, 2.55 * rows), sharex=True, sharey=True)
    axes = np.atleast_2d(axes)
    x = np.arange(1, 13)
    for ax, (sid, name) in zip(axes.flat, order.items(), strict=False):
        d = monthly[monthly.station_id == sid].set_index("month").reindex(x)
        ax.fill_between(x, d.tmin, d.tmax, color=HEAT_RAMP[1], alpha=0.55, lw=0, label="Tmin–Tmax TB")
        ax.fill_between(x, d.tmean_lo, d.tmean_hi, color=HEAT_RAMP[3], alpha=0.28, lw=0, label="dao động Tmean")
        ax.plot(x, d.tmean, color=HEAT_RAMP[4], lw=1.8, label="Tmean")
        rng = d.tmean.max() - d.tmean.min()
        ax.set_title(name, fontsize=9.5)
        ax.text(0.03, 0.06, f"biên độ năm {fmt_vn(rng)}°C", transform=ax.transAxes, fontsize=7.3, color=INK_2)
        imax = int(d.tmax.idxmax())
        ax.annotate(f"{fmt_vn(d.tmax.max())}°", (imax, d.tmax.max()), xytext=(0, 3), textcoords="offset points",
                    ha="center", fontsize=7, color=INK_2)
    for ax in list(axes.flat)[n:]:
        ax.set_visible(False)
    for ax in axes[-1]:
        ax.set_xticks([1, 4, 7, 10])
        ax.set_xticklabels(["T1", "T4", "T7", "T10"])
    for ax in axes[:, 0]:
        ax.set_ylabel("°C")
    handles, labels = axes.flat[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper right", ncol=3, bbox_to_anchor=(1.0, 1.03))
    fig.tight_layout()
    headline(fig, title, "Nhiệt độ trung bình tháng, dải Tmin–Tmax trung bình và dao động Tmean giữa các năm (p10–p90)",
             source, y=0.97)
    return fig


def amplitude_vs_lat(df: pd.DataFrame, fit: tuple[float, float], label_ids: Sequence[str], source: str):
    """df: lat, amplitude, macro, elev, name (index station_id)."""
    fig, ax = plt.subplots(figsize=(8, 5))
    for m in MACRO_ORDER:
        d = df[df.macro == m]
        ax.scatter(d.lat, d.amplitude, s=18 + d.elev.clip(0, 1600) / 25, color=MACRO_COLORS[m], edgecolors=SURFACE,
                   linewidths=1, zorder=4, label=m)
    xs = np.linspace(df.lat.min() - 0.3, df.lat.max() + 0.3, 50)
    ax.plot(xs, fit[0] * xs + fit[1], color=INK_2, lw=1, zorder=3)
    ax.text(xs[-1], fit[0] * xs[-1] + fit[1], f"  +{fmt_vn(fit[0], 2)}°C / độ vĩ", va="center", fontsize=8,
            color=INK_2)
    lab = df.loc[[i for i in label_ids if i in df.index]]
    _label_points(ax, lab.lat, lab.amplitude, lab.name)
    ax.set_xlabel("Vĩ độ (°B)")
    ax.set_ylabel("Biên độ nhiệt năm (°C)\n= Tmean tháng nóng nhất − tháng lạnh nhất")
    ax.grid(axis="x")
    leg = _macro_legend(ax, loc="upper left")
    ax.add_artist(leg)
    for e, lab_txt in ((50, "50 m"), (1500, "1.500 m")):
        ax.scatter([], [], s=18 + e / 25, color=CONTEXT, label=lab_txt)
    h, lb = ax.get_legend_handles_labels()
    ax.legend(h[-2:], lb[-2:], loc="lower right", title="Độ cao")
    headline(fig, "Càng ra Bắc, mùa càng rõ rệt",
             "Biên độ nhiệt năm tăng gần tuyến tính theo vĩ độ; kích thước điểm = độ cao", source, y=0.92)
    return fig


def lapse_rate(df: pd.DataFrame, slope_per_km: float, intercept: float, label_ids: Sequence[str], source: str):
    fig, ax = plt.subplots(figsize=(7.5, 4.6))
    for m in MACRO_ORDER:
        d = df[df.macro == m]
        ax.scatter(d.elev, d.resid, s=26, color=MACRO_COLORS[m], edgecolors=SURFACE, linewidths=1, zorder=4)
    xs = np.linspace(0, df.elev.max() * 1.05, 20)
    ax.plot(xs, intercept + slope_per_km * xs / 1000, color=INK_2, lw=1)
    xm = xs[len(xs) // 2]
    ax.annotate(f"{fmt_vn(slope_per_km, 1)}°C/km", (xm, intercept + slope_per_km * xm / 1000), xytext=(10, 10),
                textcoords="offset points", fontsize=8.5, color=INK, fontweight="semibold", path_effects=HALO)
    lab = df.loc[[i for i in label_ids if i in df.index]]
    _label_points(ax, lab.elev, lab.resid, lab.name)
    ax.axhline(0, color=AXIS, lw=0.8)
    ax.set_xlabel("Độ cao (m)")
    ax.set_ylabel("Nhiệt độ TB năm sau khi loại\nảnh hưởng vĩ độ (°C)")
    _macro_legend(ax, loc="lower left")
    headline(fig, "Lên cao 1 km, nhiệt độ giảm khoảng " + fmt_vn(-slope_per_km, 1) + "°C",
             "Phần dư của hồi quy nhiệt độ năm theo vĩ độ, so với độ cao ô lưới", source, y=0.92)
    return fig


def month_hour_heatmaps(mats: dict[str, np.ndarray], title: str, subtitle: str, source: str, cmap=CMAP_HEAT,
                        cbar_label="°C", fmt=lambda v: fmt_vn(v, 1), norm=None, range_note: bool = True):
    k = len(mats)
    fig, axes = plt.subplots(1, k, figsize=(3.7 * k, 4.4), sharey=True)
    axes = np.atleast_1d(axes)
    allv = np.concatenate([m.ravel() for m in mats.values()])
    norm = norm or mcolors.Normalize(np.nanmin(allv), np.nanmax(allv))
    im = None
    for ax, (name, m) in zip(axes, mats.items(), strict=True):
        im = ax.imshow(m, aspect="auto", cmap=cmap, norm=norm, origin="upper", interpolation="nearest")
        ax.set_title(name)
        ax.set_xticks([0, 6, 12, 18, 23])
        ax.set_xticklabels(["0h", "6h", "12h", "18h", "23h"])
        ax.set_yticks(range(12))
        ax.set_yticklabels(MONTHS_VN)
        ax.grid(False)
        i, j = np.unravel_index(np.nanargmax(m), m.shape)
        ax.scatter([j], [i], s=14, color=SURFACE, edgecolors=INK, linewidths=0.8, zorder=5)
        ax.annotate(f"cao nhất {fmt(m[i, j])}°", (j, i), xytext=(0, 9 if i > 2 else -9), textcoords="offset points",
                    ha="center", va="center", fontsize=7, color=INK, path_effects=HALO)
        rng = np.nanmax(m, axis=1) - np.nanmin(m, axis=1)
        if range_note:
            ax.text(1.0, -0.13, f"biên độ ngày TB {fmt_vn(np.nanmean(rng))}°", transform=ax.transAxes,
                    ha="right", fontsize=7.3, color=INK_2)
    _cbar(fig, im, list(axes), cbar_label, orientation="vertical", fraction=0.02, pad=0.015, aspect=30)
    headline(fig, title, subtitle, source, y=0.93)
    return fig


def ridgeline(values_by_month: dict[int, np.ndarray], ref: float, title: str, subtitle: str, source: str,
              xlabel="Tmax ngày (°C)"):
    from scipy.stats import gaussian_kde

    allv = np.concatenate([v for v in values_by_month.values() if len(v)])
    xs = np.linspace(np.nanpercentile(allv, 0.2) - 1, np.nanpercentile(allv, 99.8) + 1, 300)
    means = {m: np.nanmean(v) for m, v in values_by_month.items() if len(v)}
    norm = mcolors.Normalize(min(means.values()), max(means.values()))
    fig, ax = plt.subplots(figsize=(8, 6.2))
    gap = 1.0
    for k, m in enumerate(sorted(values_by_month, reverse=True)):
        v = values_by_month[m]
        v = v[~np.isnan(v)]
        if len(v) < 10:
            continue
        dens = gaussian_kde(v)(xs)
        dens = dens / dens.max() * 1.6
        base = k * gap
        color = CMAP_HEAT(norm(means[m]))
        ax.fill_between(xs, base, base + dens, color=color, lw=0, alpha=0.92, zorder=20 - k)
        ax.plot(xs, base + dens, color=SURFACE, lw=1.2, zorder=20 - k)
        share = (v >= ref).mean()
        ax.text(xs[0] - 0.4, base + 0.05, MONTHS_VN[m - 1], fontsize=8.5, color=INK_2, va="bottom", ha="right",
                zorder=30)
        if share >= 0.005:
            ax.text(xs[-1] + 0.6, base + 0.05, f"{share:.0%}", fontsize=7.5, color=INK_2, ha="left", va="bottom",
                    zorder=30)
    ax.axvline(ref, color=INK_2, lw=0.9, zorder=40)
    top = len(values_by_month) * gap + 0.75
    ax.text(ref, top, f"{ref:g}°C – ngưỡng nắng nóng", fontsize=7.5, color=INK_2, ha="center")
    ax.text(xs[-1] + 0.6, top, f"% ngày\n≥ {ref:g}°C", fontsize=7.5, color=INK_2, ha="left", va="bottom",
            fontweight="semibold")
    ax.set_xlim(xs[0] - 2.2, xs[-1] + 4.5)
    ax.set_yticks([])
    ax.spines["left"].set_visible(False)
    ax.grid(axis="x")
    ax.grid(axis="y", visible=False)
    ax.set_xlabel(xlabel)
    headline(fig, title, subtitle, source, y=0.93)
    return fig


def station_month_heatmap(mat: pd.DataFrame, st: pd.DataFrame, title: str, subtitle: str, source: str, cmap,
                          cbar_label: str, norm=None, mark_peak=False, fmt="{:.0f}", annotate_min=None):
    """mat: index station_id, cột 1..12."""
    meta = _region_sort(st.loc[st.index.intersection(mat.index)])
    m = mat.loc[meta.index, list(range(1, 13))]
    h = 0.16 * len(m) + 0.9
    fig = plt.figure(figsize=(9.2, h))
    ax = fig.add_axes([0.32, 0.6 / h, 0.66, 1 - 0.95 / h])
    cax = fig.add_axes([0.32, 0.12 / h, 0.66, 0.1 / h])
    norm = norm or mcolors.Normalize(0, np.nanpercentile(m.values, 99))
    im = ax.imshow(m.values, aspect="auto", cmap=cmap, norm=norm, interpolation="nearest")
    ax.set_yticks(range(len(m)))
    ax.set_yticklabels(meta["name"], fontsize=6.4)
    ax.set_xticks(range(12))
    ax.set_xticklabels(MONTHS_VN)
    ax.xaxis.tick_top()
    ax.grid(False)
    for j in range(13):
        ax.axvline(j - 0.5, color=SURFACE, lw=0.8)
    _region_separators(ax, meta["region_code"].tolist(), label=0.17)
    ax.tick_params(axis="y", pad=2)
    if mark_peak:
        peaks = np.nanargmax(m.values, axis=1)
        ax.scatter(peaks, range(len(m)), s=7, color=INK, zorder=5, label="tháng cao nhất")
        ax.legend(loc="lower left", bbox_to_anchor=(-0.47, -0.6 / h * 1.4), fontsize=7.5)
    if annotate_min is not None:
        for i in range(m.shape[0]):
            for j in range(12):
                v = m.values[i, j]
                if v >= annotate_min:
                    ax.text(j, i, fmt.format(v), ha="center", va="center", fontsize=5.6,
                            color=label_color_on(mcolors.to_hex(cmap(norm(v)))))
    cb = fig.colorbar(im, cax=cax, orientation="horizontal")
    cb.outline.set_visible(False)
    cb.ax.tick_params(labelsize=8, colors=INK_2, length=0)
    cb.set_label(cbar_label, color=INK_2, fontsize=8.5)
    headline(fig, title, subtitle, source)
    return fig


def dry_hot_hexbin(panels: dict[str, pd.DataFrame], t_ref=35, rh_ref=55, title="", subtitle="", source=""):
    """panels: {tên: DataFrame t_14, rh_14}. Vùng khô nóng: T ≥ t_ref và RH ≤ rh_ref."""
    k = len(panels)
    fig, axes = plt.subplots(1, k, figsize=(4.4 * k, 4.3), sharex=True, sharey=True)
    axes = np.atleast_1d(axes)
    cmap = mcolors.LinearSegmentedColormap.from_list("hb", [SURFACE, *BLUE_RAMP])
    hb = None
    for ax, (name, d) in zip(axes, panels.items(), strict=True):
        hb = ax.hexbin(d.t_14, d.rh_14, gridsize=30, cmap=cmap, mincnt=1, linewidths=0.2, edgecolors=SURFACE,
                       extent=(20, 44, 10, 100))
        ax.add_patch(Rectangle((t_ref, 10), 44 - t_ref, rh_ref - 10, fill=False, ec=HEAT_RAMP[4], lw=1.3))
        share = ((d.t_14 >= t_ref) & (d.rh_14 <= rh_ref)).mean()
        ax.text(43.5, 12, f"khô nóng\n{share:.0%} số ngày", ha="right", va="bottom", fontsize=8,
                color=HEAT_RAMP[5], fontweight="semibold")
        ax.set_title(name)
        ax.set_xlabel("Nhiệt độ lúc 14h (°C)")
        ax.grid(axis="both")
    axes[0].set_ylabel("Độ ẩm lúc 14h (%)")
    _cbar(fig, hb, list(axes), "số ngày", orientation="vertical", fraction=0.02, pad=0.015)
    headline(fig, title, subtitle, source, y=0.93)
    return fig


def nested_cold_bars(counts: dict[str, pd.DataFrame], title: str, source: str):
    """counts: {tên trạm: DataFrame index=winter_year, cột 'ret_dam' (≤15°C), 'ret_hai' (≤13°C)}."""
    k = len(counts)
    cols = 2 if k > 1 else 1
    rows = int(np.ceil(k / cols))
    fig, axes = plt.subplots(rows, cols, figsize=(10, 2.6 * rows), sharex=True, sharey=True, squeeze=False)
    for ax, (name, d) in zip(axes.flat, counts.items(), strict=False):
        x = d.index.to_numpy()
        ax.bar(x, d.ret_dam, width=0.78, color=BLUE_RAMP[1], label="rét đậm (Tavg ≤ 15°C)")
        ax.bar(x, d.ret_hai, width=0.42, color=BLUE_RAMP[5], label="rét hại (Tavg ≤ 13°C)")
        ax.set_title(name)
        mx = d.ret_dam.idxmax()
        ax.annotate(f"{int(d.ret_dam.max())} ngày\nđông {mx}–{str(mx + 1)[-2:]}", (mx, d.ret_dam.max()),
                    xytext=(0, 3), textcoords="offset points", ha="center", fontsize=7, color=INK_2)
    for ax in list(axes.flat)[k:]:
        ax.set_visible(False)
    for ax in axes[:, 0]:
        ax.set_ylabel("số ngày / mùa đông")
    h, lb = axes.flat[0].get_legend_handles_labels()
    fig.legend(h, lb, loc="upper right", ncol=2, bbox_to_anchor=(1.0, 1.02))
    fig.tight_layout()
    headline(fig, title, "Mùa đông tính từ tháng 11 đến tháng 3 năm sau; rét hại là tập con của rét đậm",
             source, y=0.96)
    return fig


def warming_stripes(anom: pd.DataFrame, title: str, subtitle: str, source: str, trend_text: dict | None = None):
    """anom: index = nhóm (miền), cột = năm, giá trị = dị thường °C."""
    years = anom.columns.to_numpy()
    lim = np.nanmax(np.abs(anom.values))
    norm = mcolors.TwoSlopeNorm(0, -lim, lim)
    fig, axes = plt.subplots(len(anom), 1, figsize=(10, 0.95 * len(anom) + 1.0), sharex=True)
    axes = np.atleast_1d(axes)
    for ax, (name, row) in zip(axes, anom.iterrows(), strict=True):
        ax.bar(years, np.ones(len(years)), width=1.0, color=CMAP_DIV(norm(row.to_numpy())), lw=0)
        ax.set_yticks([])
        ax.set_ylim(0, 1)
        ax.grid(False)
        for s in ("left", "bottom"):
            ax.spines[s].set_visible(False)
        ax.text(-0.01, 0.5, name, transform=ax.transAxes, ha="right", va="center", fontsize=8.5, color=INK,
                fontweight="semibold")
        if trend_text and name in trend_text:
            ax.text(1.01, 0.5, trend_text[name], transform=ax.transAxes, ha="left", va="center", fontsize=8,
                    color=INK_2)
    axes[-1].set_xlim(years.min() - 0.5, years.max() + 0.5)
    sm = plt.cm.ScalarMappable(norm=norm, cmap=CMAP_DIV)
    _cbar(fig, sm, list(axes), "dị thường so với trung bình cả giai đoạn (°C)", fraction=0.06, pad=0.12)
    headline(fig, title, subtitle, source, y=0.95)
    return fig


def trend_dotplot(tr: pd.DataFrame, unit: str, title: str, subtitle: str, source: str):
    """tr: name, lat, macro, per_decade, lo, hi (đã ×10), significant."""
    d = tr.sort_values("lat")
    fig, ax = plt.subplots(figsize=(7.2, 0.16 * len(d) + 1.5))
    y = np.arange(len(d))
    ax.hlines(y, d.lo, d.hi, color=GRID, lw=2.2, zorder=2)
    for m in MACRO_ORDER:
        mask = (d.macro == m).to_numpy()
        sig = mask & d.significant.to_numpy()
        ns = mask & ~d.significant.to_numpy()
        ax.scatter(d.per_decade[sig], y[sig], s=30, color=MACRO_COLORS[m], edgecolors=SURFACE, lw=1, zorder=4)
        ax.scatter(d.per_decade[ns], y[ns], s=30, facecolors=SURFACE, edgecolors=MACRO_COLORS[m], lw=1.3, zorder=4)
    ax.axvline(0, color=AXIS, lw=0.9)
    ax.set_yticks(y)
    ax.set_yticklabels(d.name, fontsize=6.4)
    ax.grid(axis="x")
    ax.grid(axis="y", visible=False)
    ax.set_xlabel(f"Xu hướng ({unit} / thập kỷ), Theil–Sen ± KTC 95%")
    leg = _macro_legend(ax, loc="lower right")
    ax.add_artist(leg)
    ax.legend(handles=[Line2D([], [], marker="o", ls="", mfc=INK_2, mec=INK_2, label="có ý nghĩa (p < 0,05)"),
                       Line2D([], [], marker="o", ls="", mfc=SURFACE, mec=INK_2, label="không có ý nghĩa")],
              loc="upper right")
    headline(fig, title, subtitle, source, y=0.96)
    return fig


def ranked_bars(df: pd.DataFrame, value: str, label: str, title: str, subtitle: str, source: str, unit="",
                color=None, xlabel="", note: str | None = None, dots: bool = False):
    """Xếp hạng ngang. `dots=True`: biểu đồ chấm, trục không bắt đầu từ 0 (dùng khi so sánh chênh lệch nhỏ)."""
    d = df.sort_values(value)
    fig, ax = plt.subplots(figsize=(7.5, 0.27 * len(d) + 1.3))
    if dots:
        lo = d[value].min() - (d[value].max() - d[value].min()) * 0.6 - 0.5
        ax.hlines(range(len(d)), lo, d[value], color=GRID, lw=1.2)
        ax.scatter(d[value], range(len(d)), s=42, color=color or CAT[0], zorder=3, edgecolors=SURFACE, lw=1)
        for i, v in enumerate(d[value]):
            ax.text(v, i, f"   {fmt_vn(v, 1)}{unit}", va="center", fontsize=7.8, color=INK_2)
        ax.set_yticks(range(len(d)))
        ax.set_yticklabels(d[label], fontsize=8)
        ax.set_xlim(lo, d[value].max() + (d[value].max() - lo) * 0.18)
        ax.grid(axis="x")
        ax.grid(axis="y", visible=False)
        ax.spines["left"].set_visible(False)
        ax.set_xlabel(xlabel)
        headline(fig, title, subtitle, source)
        return fig
    ax.barh(range(len(d)), d[value], color=color or CAT[0], height=0.62)
    ax.set_yticks(range(len(d)))
    ax.set_yticklabels(d[label], fontsize=8)
    for i, v in enumerate(d[value]):
        ax.text(v, i, f" {fmt_vn(v, 1)}{unit}", va="center", fontsize=7.5, color=INK_2)
    if note:
        for i, t in enumerate(d[note]):
            ax.text(0, i, f" {t}", va="center", fontsize=6.8, color=SURFACE, fontweight="semibold")
    ax.grid(axis="x")
    ax.grid(axis="y", visible=False)
    ax.set_xlabel(xlabel)
    ax.set_xlim(0, d[value].max() * 1.14)
    headline(fig, title, subtitle, source, y=0.93)
    return fig


# ============================================================== mưa & gió
def precip_climographs(monthly: pd.DataFrame, order: dict[str, str], title: str, source: str):
    """monthly: station_id, month, median, p10, p90 (mm/tháng)."""
    n = len(order)
    cols = 4
    rows = int(np.ceil(n / cols))
    fig, axes = plt.subplots(rows, cols, figsize=(11, 2.45 * rows), sharex=True, sharey=True)
    axes = np.atleast_2d(axes)
    x = np.arange(1, 13)
    for ax, (sid, name) in zip(axes.flat, order.items(), strict=False):
        d = monthly[monthly.station_id == sid].set_index("month").reindex(x)
        ax.bar(x, d["median"], width=0.72, color=BLUE_RAMP[3], label="trung vị")
        ax.vlines(x, d.p10, d.p90, color=BLUE_RAMP[6], lw=1.1, label="p10–p90 giữa các năm")
        total = d["median"].sum()
        ax.set_title(name, fontsize=9.5)
        ax.text(0.03, 0.88, f"≈ {fmt_vn(total, 0)} mm/năm", transform=ax.transAxes, fontsize=7.3, color=INK_2)
        ax.grid(axis="y")
    for ax in list(axes.flat)[n:]:
        ax.set_visible(False)
    for ax in axes[-1]:
        ax.set_xticks([1, 4, 7, 10])
        ax.set_xticklabels(["T1", "T4", "T7", "T10"])
    for ax in axes[:, 0]:
        ax.set_ylabel("mm / tháng")
    h, lb = axes.flat[0].get_legend_handles_labels()
    fig.legend(h, lb, loc="upper right", ncol=2, bbox_to_anchor=(1.0, 1.03))
    fig.tight_layout()
    headline(fig, title, "Lượng mưa tháng: trung vị và khoảng p10–p90 giữa các năm", source, y=0.97)
    return fig


def diurnal_profile(shares: dict[str, np.ndarray], title: str, subtitle: str, source: str):
    """shares: {miền: mảng 24 giá trị % lượng mưa theo giờ VN}. Vạch ngang = phân bố đều (100/24 %)."""
    fig, ax = plt.subplots(figsize=(9, 4.2))
    uniform = 100 / 24
    ax.axhline(uniform, color=AXIS, lw=1)
    ax.text(23.3, uniform, " nếu mưa đều\n mọi giờ", fontsize=7, color=MUTED, va="center")
    h = np.arange(24)
    for name, v in shares.items():
        color = MACRO_COLORS.get(name, CAT[0])
        ax.plot(h, v, color=color, lw=1.9, marker="o", ms=3.2)
        k = int(np.nanargmax(v))
        ax.annotate(f"{name}: đỉnh {k}h", (k, v[k]), xytext=(0, 8), textcoords="offset points", ha="center",
                    fontsize=7.5, color=INK, path_effects=HALO)
    ax.set_xticks(range(0, 24, 3))
    ax.set_xticklabels([f"{x}h" for x in range(0, 24, 3)])
    ax.set_xlim(-0.5, 25.5)
    ax.set_xlabel("Giờ Việt Nam")
    ax.set_ylabel("% lượng mưa trong ngày")
    _macro_legend(ax, loc="upper left", ncol=3)
    ax.set_ylim(min(np.nanmin(v) for v in shares.values()) * 0.85, max(np.nanmax(v) for v in shares.values()) * 1.18)
    headline(fig, title, subtitle, source)
    return fig


def freq_intensity(df: pd.DataFrame, label_ids, title, subtitle, source):
    """df: rain_days, intensity, macro, name, annual."""
    fig, ax = plt.subplots(figsize=(7.8, 5))
    for m in MACRO_ORDER:
        d = df[df.macro == m]
        ax.scatter(d.rain_days, d.intensity, s=d.annual / 60, color=MACRO_COLORS[m], edgecolors=SURFACE,
                   linewidths=1, zorder=4, alpha=0.95)
    # đường đồng mức tổng lượng mưa năm = ngày mưa × cường độ
    x0, x1 = df.rain_days.min() * 0.92, df.rain_days.max() * 1.04
    y0, y1 = df.intensity.min() * 0.88, df.intensity.max() * 1.1
    xs = np.linspace(x0, x1, 80)
    for total in np.arange(500, 6001, 500):
        ys = total / xs
        if ys.min() > y1 or ys.max() < y0:
            continue
        ax.plot(xs, ys, color=GRID, lw=1, zorder=1)
        inside = np.where((ys >= y0) & (ys <= y1))[0]
        i = inside[-1] if len(inside) else len(xs) - 1
        ax.text(xs[i], ys[i], f"{fmt_vn(total, 0)} mm/năm ", fontsize=6.8, color=MUTED, ha="right",
                va="bottom", rotation=0, clip_on=True)
    ids = list(dict.fromkeys([*label_ids, df.intensity.idxmax(), df.rain_days.idxmax(), df.rain_days.idxmin()]))
    lab = df.loc[[i for i in ids if i in df.index]]
    _label_points(ax, lab.rain_days, lab.intensity, lab.name)
    ax.set_xlabel("Số ngày mưa / năm (≥ 1 mm)")
    ax.set_ylabel("Cường độ TB ngày mưa (mm/ngày)")
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.grid(axis="both")
    _macro_legend(ax, loc="lower left", bbox_to_anchor=(0, 1.0), ncol=3)
    headline(fig, title, subtitle, source, y=0.92)
    return fig


def dekad_heatmap(mat: pd.DataFrame, title: str, subtitle: str, source: str, cmap, cbar_label: str, fmt_pct=True):
    """mat: index = region_code (thứ tự REGION_ORDER), cột = 1..36 (tuần 10 ngày)."""
    mat = mat.reindex([r for r in REGION_ORDER if r in mat.index])
    fig, ax = plt.subplots(figsize=(11, 3.6))
    vmax = np.nanpercentile(mat.values, 99) or 1
    im = ax.imshow(mat.values, aspect="auto", cmap=cmap, vmin=0, vmax=vmax, interpolation="nearest")
    ax.set_yticks(range(len(mat)))
    ax.set_yticklabels([REGION_NAMES[r] for r in mat.index])
    ax.set_xticks(np.arange(0, 36, 3) + 1)
    ax.set_xticklabels(MONTHS_VN)
    ax.grid(False)
    for j in range(0, 37, 3):
        ax.axvline(j - 0.5, color=SURFACE, lw=1.6)
    for i in range(len(mat) + 1):
        ax.axhline(i - 0.5, color=SURFACE, lw=1.6)
    _cbar(fig, im, ax, cbar_label, fraction=0.05, pad=0.18)
    headline(fig, title, subtitle, source, y=0.93)
    return fig


def return_levels(fits: dict[str, dict], title: str, subtitle: str, source: str):
    """fits: {tên: {'emp_T','emp_x','T','level','ci_lo','ci_hi','n'}}."""
    k = len(fits)
    fig, axes = plt.subplots(1, k, figsize=(3.2 * k, 3.9), sharey=True)
    axes = np.atleast_1d(axes)
    ytop = max(max(np.nanmax(f["emp_x"]), np.nanmax(f["level"])) for f in fits.values()) * 1.35
    for ax, (name, f) in zip(axes, fits.items(), strict=True):
        ax.fill_between(f["T"], f["ci_lo"], np.minimum(f["ci_hi"], ytop * 2), color=BLUE_RAMP[0], lw=0,
                        label="KTC 90%")
        if np.nanmax(f["ci_hi"]) > ytop:
            ax.text(0.97, 0.97, "KTC vượt khung ↑", transform=ax.transAxes, ha="right", va="top", fontsize=6.8,
                    color=MUTED)
        ax.plot(f["T"], f["level"], color=BLUE_RAMP[5], lw=1.8, label="GEV")
        ax.scatter(f["emp_T"], f["emp_x"], s=14, color=INK_2, zorder=4, label="cực đại năm quan trắc")
        ax.set_xscale("log")
        ax.set_xticks([2, 5, 10, 25, 50, 100])
        ax.set_xticklabels(["2", "5", "10", "25", "50", "100"])
        ax.minorticks_off()
        ax.grid(axis="both")
        for T in (10, 50):
            i = int(np.argmin(np.abs(np.asarray(f["T"]) - T)))
            ax.annotate(f"{T} năm: {fmt_vn(f['level'][i], 0)} mm", (f["T"][i], f["level"][i]), xytext=(-4, 8),
                        textcoords="offset points", ha="right", fontsize=7.2, color=INK, path_effects=HALO)
        ax.set_title(f"{name}  (n = {f['n']} năm)")
        ax.set_xlabel("Chu kỳ lặp lại (năm)")
    axes[0].set_ylabel("Lượng mưa ngày lớn nhất (mm)")
    axes[0].set_ylim(0, ytop)
    h, lb = axes[0].get_legend_handles_labels()
    fig.legend(h, lb, loc="upper right", ncol=3, bbox_to_anchor=(1.0, 1.04))
    fig.tight_layout()
    headline(fig, title, subtitle, source, y=0.97)
    return fig


def anomaly_lines(df: pd.DataFrame, ylabel: str, title: str, subtitle: str, source: str):
    """df: index = năm, cột = 3 miền, giá trị = % dị thường."""
    fig, ax = plt.subplots(figsize=(9, 4))
    ax.axhline(0, color=AXIS, lw=0.9)
    for m in [c for c in MACRO_ORDER if c in df.columns]:
        ax.plot(df.index, df[m], color=MACRO_COLORS[m], lw=1.8, marker="o", ms=3.5)
        ax.text(df.index[-1] + 0.3, df[m].iloc[-1], m, color=INK_2, fontsize=8, va="center")
        i = df[m].abs().idxmax()
        ax.annotate(f"{df.loc[i, m]:+.0f}%", (i, df.loc[i, m]), xytext=(0, 6 if df.loc[i, m] > 0 else -12),
                    textcoords="offset points", ha="center", fontsize=7.2, color=INK_2)
    ax.set_ylabel(ylabel)
    ax.set_xlim(df.index.min() - 0.5, df.index.max() + 3.5)
    _macro_legend(ax, loc="upper left", ncol=3)
    headline(fig, title, subtitle, source, y=0.93)
    return fig


def wind_roses(rose: pd.DataFrame, order: dict[str, str], seasons: Sequence[str], title: str, source: str):
    """rose: station_id, season, sector (0..15), speed (nhãn cấp), hours."""
    from rwav_eda.data import WIND_BIN_LABELS, WIND_SECTORS
    from rwav_eda.stats import COMPASS_16

    ramp = [BLUE_RAMP[i] for i in (1, 2, 3, 5, 7)]
    fig, axes = plt.subplots(len(seasons), len(order), figsize=(2.9 * len(order), 3.0 * len(seasons)),
                             subplot_kw={"projection": "polar"}, squeeze=False)
    width = 2 * np.pi / WIND_SECTORS
    theta = np.arange(WIND_SECTORS) * width
    for r, season in enumerate(seasons):
        for c, (sid, name) in enumerate(order.items()):
            ax = axes[r, c]
            d = rose[(rose.station_id == sid) & (rose.season == season)]
            total = d.hours.sum()
            bottom = np.zeros(WIND_SECTORS)
            for b, lab in enumerate(WIND_BIN_LABELS):
                v = d[d.speed == lab].set_index("sector").hours.reindex(range(WIND_SECTORS)).fillna(0).to_numpy()
                v = v / total * 100 if total else v
                ax.bar(theta, v, width=width * 0.9, bottom=bottom, color=ramp[b], lw=0.6, edgecolor=SURFACE,
                       label=f"{lab} km/h")
                bottom += v
            ax.set_theta_zero_location("N")
            ax.set_theta_direction(-1)
            ax.set_xticks(np.deg2rad([0, 90, 180, 270]))
            ax.set_xticklabels(["B", "Đ", "N", "T"], fontsize=8, color=INK_2)
            ax.set_yticklabels([])
            ax.grid(color=GRID, lw=0.6)
            ax.spines["polar"].set_visible(False)
            if total:
                top = int(np.argmax(bottom))
                ax.set_title(f"{name}\nhướng chính {COMPASS_16[top]} ({bottom[top]:.0f}%)", fontsize=8.5, pad=10,
                             loc="center")
        axes[r, 0].text(-0.32, 0.5, season, transform=axes[r, 0].transAxes, rotation=90, va="center", ha="center",
                        fontsize=10, fontweight="semibold", color=INK)
    h, lb = axes[0, 0].get_legend_handles_labels()
    fig.tight_layout()
    fig.legend(h, lb, loc="upper center", ncol=5, bbox_to_anchor=(0.5, 0.0), title="Tốc độ gió")
    headline(fig, title, "Tần suất (%) theo 16 hướng gió thổi tới, chồng theo cấp tốc độ", source, y=0.97)
    return fig


def event_timeseries(series: dict[str, pd.DataFrame], panels: list[tuple[str, str, str]], window, title: str,
                     subtitle: str, source: str, highlight: str | None = None, refs: dict | None = None):
    """series: {tên trạm: DataFrame giờ (index giờ VN)}; panels: [(cột, nhãn trục, kiểu 'line'|'bar')].
    Một hàng / biến (không trục kép). Trạm `highlight` tô màu, còn lại xám ngữ cảnh."""
    fig, axes = plt.subplots(len(panels), 1, figsize=(10, 2.25 * len(panels)), sharex=True)
    axes = np.atleast_1d(axes)
    names = list(series)
    colors = {n: CAT[i] for i, n in enumerate(names)} if not highlight else {
        n: (CAT[0] if n == highlight else CONTEXT) for n in names}
    for ax, (col, ylabel, kind) in zip(axes, panels, strict=True):
        for n in sorted(names, key=lambda x: x == highlight):
            d = series[n]
            if col not in d:
                continue
            if kind == "bar":
                ax.bar(d.index, d[col], width=1 / 24 * 0.85, color=colors[n], alpha=0.9 if n == highlight else 0.6,
                       label=n)
            else:
                ax.plot(d.index, d[col], color=colors[n], lw=1.8 if (n == highlight or not highlight) else 1.1,
                        label=n)
        if refs and col in refs:
            v, txt = refs[col]
            ax.axhline(v, color=INK_2, lw=0.8)
            ax.text(1.0, v, f" {txt}", transform=ax.get_yaxis_transform(), fontsize=7, color=INK_2, va="center")
        ax.set_ylabel(ylabel)
        ax.axvspan(*window, color=NEUTRAL_CELL, alpha=0.5, lw=0, zorder=0)
    lines = [Line2D([], [], color=colors[n], lw=2) for n in names]
    axes[0].legend(lines, names, loc="upper left", ncol=min(4, len(names)))
    axes[-1].xaxis.set_major_formatter(plt.matplotlib.dates.DateFormatter("%d/%m\n%Hh"))
    fig.tight_layout()
    headline(fig, title, subtitle, source, y=0.97)
    return fig


# ============================================================== chất lượng không khí
def aqi_calendar(daily: pd.Series, title: str, subtitle: str, source: str):
    """daily: Series AQI theo ngày (index datetime). Mỗi năm một khối 7 × 53 ô."""
    from rwav_eda.aqi import level_index

    years = sorted(daily.index.year.unique())
    fig, axes = plt.subplots(len(years), 1, figsize=(11, 1.45 * len(years) + 0.8), squeeze=False)
    for ax, y in zip(axes[:, 0], years, strict=True):
        d = daily[daily.index.year == y]
        grid = np.full((7, 54), np.nan)
        jan1 = pd.Timestamp(f"{y}-01-01")
        offset = jan1.weekday()
        for t, v in d.items():
            k = (t - jan1).days + offset
            grid[k % 7, k // 7] = level_index([v])[0]
        ax.imshow(np.ma.masked_invalid(grid), cmap=CMAP_AQI, vmin=-0.5, vmax=5.5, aspect="equal",
                  interpolation="nearest")
        for j in range(55):
            ax.axvline(j - 0.5, color=SURFACE, lw=1.4)
        for i in range(8):
            ax.axhline(i - 0.5, color=SURFACE, lw=1.4)
        ax.set_yticks([0, 3, 6])
        ax.set_yticklabels(["T2", "T5", "CN"], fontsize=6.5)
        month_starts = [(pd.Timestamp(f"{y}-{m:02d}-01") - jan1).days + offset for m in range(1, 13)]
        ax.set_xticks([s // 7 for s in month_starts])
        ax.set_xticklabels(MONTHS_VN, fontsize=7)
        ax.set_ylabel(str(y), rotation=0, ha="right", va="center", fontsize=9, fontweight="semibold", color=INK)
        ax.grid(False)
        for s in ax.spines.values():
            s.set_visible(False)
        cnt = pd.Series(level_index(d.to_numpy())).value_counts()
        bad = int(cnt[cnt.index >= 3].sum())
        ax.text(1.005, 0.5, f"{bad} ngày\n≥ Xấu", transform=ax.transAxes, fontsize=7.2, color=INK_2, va="center")
    handles = [Patch(color=c, label=f"{lab} ({lo}–{hi})") for (hi, lab, c), lo in
               zip(AQI_LEVELS, [0, 51, 101, 151, 201, 301], strict=True)]
    fig.legend(handles=handles, loc="lower center", ncol=6, bbox_to_anchor=(0.5, -0.04), fontsize=7.5)
    headline(fig, title, subtitle, source, y=0.96)
    return fig


def aqi_month_shares(shares: dict[str, pd.DataFrame], title: str, subtitle: str, source: str):
    """shares: {tên: DataFrame index tháng 1..12, cột = nhãn mức AQI, giá trị = %}."""
    k = len(shares)
    fig, axes = plt.subplots(1, k, figsize=(3.6 * k, 3.9), sharey=True)
    axes = np.atleast_1d(axes)
    for ax, (name, d) in zip(axes, shares.items(), strict=True):
        bottom = np.zeros(12)
        for _, lab, c in AQI_LEVELS:
            v = d.reindex(range(1, 13))[lab].fillna(0).to_numpy() if lab in d else np.zeros(12)
            ax.bar(range(1, 13), v, bottom=bottom, color=c, width=0.8, edgecolor=SURFACE, lw=1.0, label=lab)
            bottom += v
        ax.set_title(name)
        ax.set_xticks([1, 4, 7, 10])
        ax.set_xticklabels(["T1", "T4", "T7", "T10"])
        ax.set_ylim(0, 100)
        ax.grid(axis="y", visible=False)
    axes[0].set_ylabel("% số ngày")
    h, lb = axes[0].get_legend_handles_labels()
    fig.legend(h, lb, loc="lower center", ncol=6, bbox_to_anchor=(0.5, -0.06), fontsize=7.5)
    fig.tight_layout()
    headline(fig, title, subtitle, source, y=0.96)
    return fig


def season_diurnal(curves: dict[str, pd.DataFrame], ylabel: str, title: str, subtitle: str, source: str):
    """curves: {tên trạm: DataFrame index giờ 0..23, cột = tên mùa}."""
    k = len(curves)
    fig, axes = plt.subplots(1, k, figsize=(4.5 * k, 3.8), sharey=True)
    axes = np.atleast_1d(axes)
    for ax, (name, d) in zip(axes, curves.items(), strict=True):
        for season, (color, _) in SEASONS.items():
            if season not in d:
                continue
            ax.plot(d.index, d[season], color=color, lw=1.8)
            ax.text(23.4, d[season].iloc[-1], season.split(" ")[0], color=INK_2, fontsize=7.5, va="center")
        ax.set_title(name)
        ax.set_xticks([0, 6, 12, 18, 23])
        ax.set_xticklabels(["0h", "6h", "12h", "18h", "23h"])
        ax.set_xlim(0, 26)
        ax.set_xlabel("Giờ Việt Nam")
    axes[0].set_ylabel(ylabel)
    handles = [Line2D([], [], color=c, lw=2, label=s) for s, (c, _) in SEASONS.items()]
    fig.legend(handles=handles, loc="upper right", ncol=4, bbox_to_anchor=(1.0, 1.04))
    fig.tight_layout()
    headline(fig, title, subtitle, source, y=0.97)
    return fig


def exceedance_dumbbell(df: pd.DataFrame, title: str, subtitle: str, source: str, labels=("QCVN", "WHO")):
    """df: name, a (% ngày vượt ngưỡng 1), b (% vượt ngưỡng 2, lớn hơn), sắp theo b."""
    d = df.sort_values("b")
    fig, ax = plt.subplots(figsize=(7.4, 0.2 * len(d) + 1.4))
    y = np.arange(len(d))
    ax.hlines(y, d.a, d.b, color=GRID, lw=2.4, zorder=1)
    ax.scatter(d.a, y, s=26, color=ORANGE_RAMP[5], zorder=3, label=labels[0], edgecolors=SURFACE, lw=0.8)
    ax.scatter(d.b, y, s=26, color=ORANGE_RAMP[2], zorder=3, label=labels[1], edgecolors=SURFACE, lw=0.8)
    for i, r in enumerate(d.itertuples()):
        if i >= len(d) - 5:
            ax.text(r.b, i, f"  {r.b:.0f}%", va="center", fontsize=7, color=INK_2)
    ax.set_yticks(y)
    ax.set_yticklabels(d.name, fontsize=6.5)
    ax.set_xlim(0, 100)
    ax.grid(axis="x")
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("% số ngày có PM2.5 trung bình 24h vượt ngưỡng")
    ax.legend(loc="lower right")
    headline(fig, title, subtitle, source, y=0.96)
    return fig


def binned_response(panels: dict[str, pd.DataFrame], ylabel: str, title: str, subtitle: str, source: str):
    """panels: {nhãn trục x: DataFrame index = tâm bin, cột median, q25, q75, n}."""
    k = len(panels)
    fig, axes = plt.subplots(1, k, figsize=(3.3 * k, 3.6), sharey=True)
    axes = np.atleast_1d(axes)
    for ax, (xlabel, d) in zip(axes, panels.items(), strict=True):
        d = d[d.n >= 15]
        ax.fill_between(d.index, d.q25, d.q75, color=ORANGE_RAMP[1], lw=0, alpha=0.8)
        ax.plot(d.index, d["median"], color=ORANGE_RAMP[4], lw=1.8, marker="o", ms=3)
        if len(d) > 1:
            drop = 1 - d["median"].iloc[-1] / d["median"].iloc[0]
            ax.text(0.97, 0.94, f"{'−' if drop > 0 else '+'}{abs(drop):.0%}", transform=ax.transAxes, ha="right",
                    va="top", fontsize=11, fontweight="bold", color=INK)
            ax.text(0.97, 0.82, "đầu → cuối thang", transform=ax.transAxes, ha="right", va="top", fontsize=7,
                    color=INK_2)
        ax.set_xlabel(xlabel)
        ax.grid(axis="both")
    axes[0].set_ylabel(ylabel)
    axes[0].legend(handles=[Line2D([], [], color=ORANGE_RAMP[4], lw=2, label="trung vị"),
                            Patch(color=ORANGE_RAMP[1], label="khoảng tứ phân vị")], loc="lower left")
    fig.tight_layout()
    headline(fig, title, subtitle, source, y=0.95)
    return fig


def corr_heatmap(mat: pd.DataFrame, title: str, subtitle: str, source: str):
    fig, ax = plt.subplots(figsize=(1.05 * mat.shape[1] + 2.6, 0.48 * mat.shape[0] + 1.6))
    im = ax.imshow(mat.values, cmap=CMAP_DIV, vmin=-1, vmax=1, aspect="auto")
    ax.set_xticks(range(mat.shape[1]))
    ax.set_xticklabels(mat.columns, rotation=0, fontsize=8)
    ax.set_yticks(range(mat.shape[0]))
    ax.set_yticklabels(mat.index, fontsize=8)
    ax.xaxis.tick_top()
    ax.grid(False)
    for i in range(mat.shape[0]):
        for j in range(mat.shape[1]):
            v = mat.values[i, j]
            if not np.isnan(v):
                ax.text(j, i, f"{v:+.2f}".replace(".", ","), ha="center", va="center", fontsize=7.5,
                        color=label_color_on(mcolors.to_hex(CMAP_DIV((v + 1) / 2))))
    for j in range(mat.shape[1] + 1):
        ax.axvline(j - 0.5, color=SURFACE, lw=2)
    for i in range(mat.shape[0] + 1):
        ax.axhline(i - 0.5, color=SURFACE, lw=2)
    _cbar(fig, im, ax, "hệ số tương quan Spearman", fraction=0.05, pad=0.04)
    headline(fig, title, subtitle, source, y=0.95)
    return fig


# ============================================================== climatology
def climatology_fans(clim: pd.DataFrame, months: Sequence[int], station_name: str, metric_label: str,
                     title: str, source: str):
    """clim: hàng của 1 trạm, 1 biến; cột month, hour, mean, std, p01..p99."""
    k = len(months)
    fig, axes = plt.subplots(1, k, figsize=(4.3 * k, 3.8), sharey=True)
    axes = np.atleast_1d(axes)
    for ax, m in zip(axes, months, strict=True):
        d = clim[clim.month == m].sort_values("hour")
        h = d.hour.to_numpy()
        ax.fill_between(h, d.p01, d.p99, color=BLUE_RAMP[0], lw=0, label="p01–p99")
        ax.fill_between(h, d.p05, d.p95, color=BLUE_RAMP[1], lw=0, label="p05–p95")
        ax.fill_between(h, d["mean"] - d["std"], d["mean"] + d["std"], color=BLUE_RAMP[3], lw=0, alpha=0.55,
                        label="mean ± 1σ")
        ax.plot(h, d["mean"], color=BLUE_RAMP[6], lw=1.8, label="mean")
        ax.plot(h, d.p50, color=INK, lw=0.9, ls=(0, (1.5, 2)), label="trung vị")
        ax.set_title(f"{station_name} · {MONTHS_VN[m - 1].replace('T', 'Tháng ')}")
        ax.set_xticks([0, 6, 12, 18, 23])
        ax.set_xticklabels(["0h", "6h", "12h", "18h", "23h"])
        ax.set_xlabel("Giờ Việt Nam")
    axes[0].set_ylabel(metric_label)
    h_, lb = axes[0].get_legend_handles_labels()
    fig.legend(h_, lb, loc="upper right", ncol=5, bbox_to_anchor=(1.0, 1.04))
    fig.tight_layout()
    headline(fig, title, "Dải khí hậu nền theo giờ: đây chính là 'kỳ vọng' mà detector so sánh", source, y=0.97)
    return fig


def baseline_overlay(df: pd.DataFrame, ylabel: str, title: str, subtitle: str, source: str, z_thr=3.0):
    """df: index giờ VN; cột value, mean, std, p05, p95, z."""
    fig, axes = plt.subplots(2, 1, figsize=(10, 5.4), sharex=True, gridspec_kw={"height_ratios": [2.2, 1]})
    ax = axes[0]
    ax.fill_between(df.index, df.p05, df.p95, color=BLUE_RAMP[0], lw=0, label="khí hậu nền p05–p95")
    ax.plot(df.index, df["mean"], color=BLUE_RAMP[3], lw=1, label="khí hậu nền (mean)")
    ax.plot(df.index, df.value, color=INK, lw=1.3, label="quan trắc")
    hit = df[df.z.abs() >= z_thr]
    ax.scatter(hit.index, hit.value, s=16, color=CAT[7], zorder=5, label=f"|z| ≥ {z_thr:g}", edgecolors=SURFACE,
               lw=0.6)
    ax.set_ylabel(ylabel)
    ax.legend(loc="upper left", ncol=4)
    ax2 = axes[1]
    ax2.fill_between(df.index, 0, df.z, where=df.z >= 0, color="#f4a7a6", lw=0)
    ax2.fill_between(df.index, 0, df.z, where=df.z < 0, color=BLUE_RAMP[1], lw=0)
    ax2.plot(df.index, df.z, color=INK_2, lw=0.8)
    for t in (z_thr, -z_thr):
        ax2.axhline(t, color=CAT[7], lw=0.8)
    ax2.text(1.0, z_thr, f" z = {z_thr:g}", transform=ax2.get_yaxis_transform(), fontsize=7, color=CAT[7],
             va="center")
    ax2.set_ylabel("z-score")
    ax2.xaxis.set_major_formatter(plt.matplotlib.dates.DateFormatter("%d/%m"))
    fig.tight_layout()
    headline(fig, title, subtitle, source, y=0.97)
    return fig


def z_diagnostics(zs: dict[str, np.ndarray], title: str, subtitle: str, source: str):
    from scipy import stats as sst

    k = len(zs)
    fig, axes = plt.subplots(2, k, figsize=(3.1 * k, 5.6), gridspec_kw={"height_ratios": [1.2, 1]})
    axes = np.atleast_2d(axes)
    xs = np.linspace(-6, 6, 200)
    for j, (name, z) in enumerate(zs.items()):
        z = z[np.isfinite(z)]
        ax = axes[0, j]
        ax.hist(np.clip(z, -6, 6), bins=60, range=(-6, 6), density=True, color=BLUE_RAMP[2], lw=0)
        ax.plot(xs, sst.norm.pdf(xs), color=INK, lw=1.2)
        ax.set_yscale("log")
        ax.set_ylim(1e-5, 1)
        tail = (np.abs(z) > 3).mean()
        ax.set_title(name, fontsize=9.5)
        ax.text(0.97, 0.95, f"|z|>3: {tail:.2%}\nchuẩn: 0,27%\nskew {sst.skew(z):+.1f}".replace(".", ","),
                transform=ax.transAxes, ha="right", va="top", fontsize=7.2, color=INK_2)
        ax.set_xlabel("z")
        q = np.linspace(0.001, 0.999, 200)
        bx = axes[1, j]
        bx.plot(sst.norm.ppf(q), np.quantile(z, q), color=BLUE_RAMP[5], lw=1.8)
        bx.plot([-3.5, 3.5], [-3.5, 3.5], color=AXIS, lw=0.9)
        bx.set_xlabel("phân vị chuẩn")
        bx.grid(axis="both")
    axes[0, 0].set_ylabel("mật độ (log)")
    axes[1, 0].set_ylabel("phân vị z thực tế")
    fig.tight_layout()
    headline(fig, title, subtitle, source, y=0.96)
    return fig

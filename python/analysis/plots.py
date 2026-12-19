"""Grafik hasil standar: palet, angka, sumbu, dan ukuran konsisten di semua plot."""
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from . import metrics as M  # noqa: E402
from . import plot_style as S  # noqa: E402

S.apply_style()
COLORS = S.COLORS
ORDER = S.ORDER
DISPLAY = S.DISPLAY
SCEN_DISPLAY = S.SCEN_DISPLAY

_XTICKS_60 = list(range(0, 61, 10))
_YLABEL_T = r"Waktu $t$ relatif $t_0$ (s)"


def _shade(ax):
    ax.axvspan(10, 40, color="#eceff4", zorder=0, label="Kapasitas 1,2 Mbit/s")


def _legend(ax, **kw):
    kw.setdefault("ncol", 4)
    kw.setdefault("loc", "upper right")
    ax.legend(frameon=True, **kw)


def _base_time_axes(ax, *, ylog=False, yticks=None, ylim=None, ylabel=None):
    S.apply_axis(ax, ylog=ylog, yticks=yticks, ylim=ylim, xticks=_XTICKS_60,
                 xlim=(0, 60), ylabel=ylabel)


def timeseries_m2(runs_dir, df, out):
    """Deret waktu satu blok M2: RTT transaksi, laju target, backlog uplink, AoI sesaat."""
    m2 = df[df["scenario"] == "M2"]
    if m2.empty:
        return
    blk = sorted(m2["block"].unique())[0]
    fig, axs = plt.subplots(3, 1, figsize=(9, 8.5), sharex=True)
    for cfg in ORDER:
        row = m2[(m2["block"] == blk) & (m2["config"] == cfg)]
        if row.empty:
            continue
        r = M.load_run(os.path.join(runs_dir, row["run_id"].iloc[0]))
        p = r.probes
        t = (p["t_sched_ns"] - r.t0) / 1e9
        axs[0].plot(t, M.bounded_rtt(p), linestyle="none", marker=S.MARKERS[cfg],
                    ms=2.4, alpha=0.75, color=COLORS[cfg], label=DISPLAY[cfg])
        if r.rate is not None:
            tr = (r.rate["pc_rx_ns"] - r.t0) / 1e9
            axs[1].step(tr, r.rate["target_bps"] / 1e6, where="post",
                        color=COLORS[cfg], ls=S.LINESTYLES[cfg], lw=1.1, label=DISPLAY[cfg])
        if r.tc is not None:
            ul = r.tc[r.tc["dir"] == "ul"]
            axs[2].plot((ul["t_ns"] - r.t0) / 1e9, ul["backlog_bytes"] / 1000,
                        color=COLORS[cfg], ls=S.LINESTYLES[cfg], lw=1.1, label=DISPLAY[cfg])
    axs[0].axhline(300, ls="--", color="#333333", lw=0.8)
    axs[1].plot([0, 10, 10, 40, 40, 60], [5, 5, 1.2, 1.2, 5, 5], color="#333333", lw=0.8,
                ls=":", label="Kapasitas UL")
    _base_time_axes(axs[0], ylog=True, yticks=[100, 300, 500, 1000, 2000],
                    ylim=(60, 3000), ylabel="RTT transaksi (ms)")
    _base_time_axes(axs[1], yticks=[0, 1, 2, 3, 4, 5], ylim=(0, 5),
                    ylabel="Target \u0062itrate (Mbit/s)")
    _base_time_axes(axs[2], yticks=[0, 50, 100, 150, 200, 250], ylim=(0, 270),
                    ylabel="Backlog uplink (kB)")
    axs[2].set_xlabel(_YLABEL_T)
    for ax in axs:
        _shade(ax)
    _legend(axs[0], ncol=3)
    fig.suptitle(f"Skenario Penurunan \u2014 blok {blk}")
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig_timeseries_M2.png"), dpi=S.DPI)
    plt.close(fig)


def traffic_timeseries(runs_dir, df, out):
    m2 = df[df["scenario"] == "M2"]
    if m2.empty:
        return
    blk = sorted(m2["block"].unique())[0]
    fig, axs = plt.subplots(3, 1, figsize=(9, 8.5), sharex=True)
    tt = np.arange(0, 60, 1.0)
    for cfg in ORDER:
        row = m2[(m2["block"] == blk) & (m2["config"] == cfg)]
        if row.empty:
            continue
        r = M.load_run(os.path.join(runs_dir, row["run_id"].iloc[0]))
        p = r.probes
        t = (p["t_sched_ns"] - r.t0) / 1e9
        axs[0].plot(t, M.bounded_rtt(p), linestyle="none", marker=S.MARKERS[cfg],
                    ms=2.4, alpha=0.75, color=COLORS[cfg], label=DISPLAY[cfg])
        if r.tel is not None:
            aoi = [M.mean_aoi_ms(r, max(0.0, x), min(60.0, x + 1.0)) for x in tt]
            axs[1].plot(tt + 0.5, aoi, color=COLORS[cfg], ls=S.LINESTYLES[cfg],
                        lw=1.1, label=DISPLAY[cfg])
        if r.decoded is not None:
            tdec = (r.decoded["t_complete_ns"] - r.t0) / 1e9
            cnt, edges = np.histogram(tdec, bins=np.arange(0, 61, 1))
            axs[2].step(edges[:-1], cnt, where="post", color=COLORS[cfg],
                        ls=S.LINESTYLES[cfg], lw=1.1, label=DISPLAY[cfg])
    axs[0].axhline(300, ls="--", color="#333333", lw=0.8)
    axs[1].axhline(250, ls="--", color="#333333", lw=0.8)
    axs[2].axhline(27, ls="--", color="#333333", lw=0.8)
    _base_time_axes(axs[0], ylog=True, yticks=[100, 300, 500, 1000, 2000],
                    ylim=(60, 3000), ylabel="RTT transaksi (ms)")
    _base_time_axes(axs[1], ylog=True, yticks=[100, 250, 500, 1000, 2500, 5000],
                    ylim=(100, 6000), ylabel="AoI telemetri (ms)")
    _base_time_axes(axs[2], yticks=[0, 5, 10, 15, 20, 25, 30], ylim=(0, 32),
                    ylabel="Laju dekode (fps)")
    axs[2].set_xlabel(_YLABEL_T)
    for ax in axs:
        _shade(ax)
    _legend(axs[0], ncol=4)
    fig.suptitle(f"Respons tiga trafik pada skenario Penurunan \u2014 blok {blk}")
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig_traffic_M2.png"), dpi=S.DPI)
    plt.close(fig)


def response_timeseries_band(runs_dir, df, out):
    m2 = df[df["scenario"] == "M2"]
    if m2.empty:
        return
    fig, axs = plt.subplots(5, 1, figsize=(9, 12), sharex=True)
    tt = np.arange(0, 60, 1.0)
    for cfg in ORDER:
        rows = m2[m2["config"] == cfg]
        if rows.empty:
            continue
        rtts, tgt, backlog, aoi, fps = [], [], [], [], []
        t_rtt = None
        for _, row in rows.iterrows():
            r = M.load_run(os.path.join(runs_dir, row["run_id"]))
            p = r.probes
            tr = (p["t_sched_ns"] - r.t0) / 1e9
            if t_rtt is None:
                t_rtt = tr.to_numpy()
            rtts.append(M.bounded_rtt(p))
            if r.rate is not None:
                rt = (r.rate["pc_rx_ns"] - r.t0) / 1e9
                tgt.append(np.interp(tt, rt, r.rate["target_bps"] / 1e6))
            if r.tc is not None:
                ul = r.tc[r.tc["dir"] == "ul"]
                backlog.append(np.interp(tt, (ul["t_ns"] - r.t0) / 1e9, ul["backlog_bytes"] / 1000))
            if r.tel is not None:
                aoi.append([M.mean_aoi_ms(r, max(0.0, x), min(60.0, x + 1.0)) for x in tt])
            if r.decoded is not None:
                tdec = (r.decoded["t_complete_ns"] - r.t0) / 1e9
                cnt, _ = np.histogram(tdec, bins=np.arange(0, 61, 1))
                fps.append(cnt)

        def band(ax, x, arr):
            a = np.asarray(arr, dtype=float)
            med = np.nanmedian(a, axis=0)
            lo = np.nanmin(a, axis=0)
            hi = np.nanmax(a, axis=0)
            ax.fill_between(x, lo, hi, color=COLORS[cfg], alpha=0.15)
            ax.plot(x, med, color=COLORS[cfg], lw=1.2, ls=S.LINESTYLES[cfg], label=DISPLAY[cfg])

        if rtts:
            band(axs[0], t_rtt, rtts)
        if tgt:
            band(axs[1], tt, tgt)
        if backlog:
            band(axs[2], tt, backlog)
        if aoi:
            band(axs[3], tt + 0.5, aoi)
        if fps:
            band(axs[4], tt + 0.5, fps)
    axs[0].axhline(300, ls="--", color="#333333", lw=0.8)
    axs[1].plot([0, 10, 10, 40, 40, 60], [5, 5, 1.2, 1.2, 5, 5], color="#333333", lw=0.8,
                ls=":", label="Kapasitas UL")
    axs[3].axhline(250, ls="--", color="#333333", lw=0.8)
    axs[4].axhline(27, ls="--", color="#333333", lw=0.8)
    _base_time_axes(axs[0], ylog=True, yticks=[100, 300, 500, 1000, 2000],
                    ylim=(60, 3000), ylabel="RTT transaksi (ms)")
    _base_time_axes(axs[1], yticks=[0, 1, 2, 3, 4, 5], ylim=(0, 5),
                    ylabel="Target \u0062itrate (Mbit/s)")
    _base_time_axes(axs[2], yticks=[0, 50, 100, 150, 200, 250], ylim=(0, 270),
                    ylabel="Backlog uplink (kB)")
    _base_time_axes(axs[3], ylog=True, yticks=[100, 250, 500, 1000, 2500, 5000],
                    ylim=(100, 6000), ylabel="AoI telemetri (ms)")
    _base_time_axes(axs[4], yticks=[0, 10, 20, 30, 40, 50, 60], ylim=(0, 60),
                    ylabel="Laju dekode (fps)")
    axs[4].set_xlabel(_YLABEL_T)
    for ax in axs:
        _shade(ax)
    _legend(axs[0], ncol=4)
    fig.suptitle("Respons skenario Penurunan \u2014 median dan rentang min\u2013maks (5 blok)")
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig_response_band_M2.png"), dpi=S.DPI)
    plt.close(fig)


def response_timeseries(runs_dir, df, out):
    m2 = df[df["scenario"] == "M2"]
    if m2.empty:
        return
    blk = sorted(m2["block"].unique())[0]
    fig, axs = plt.subplots(5, 1, figsize=(9, 12), sharex=True)
    tt = np.arange(0, 60, 1.0)
    for cfg in ORDER:
        row = m2[(m2["block"] == blk) & (m2["config"] == cfg)]
        if row.empty:
            continue
        r = M.load_run(os.path.join(runs_dir, row["run_id"].iloc[0]))
        p = r.probes
        t = (p["t_sched_ns"] - r.t0) / 1e9
        axs[0].plot(t, M.bounded_rtt(p), linestyle="none", marker=S.MARKERS[cfg],
                    ms=2.4, alpha=0.75, color=COLORS[cfg], label=DISPLAY[cfg])
        if r.rate is not None:
            tr = (r.rate["pc_rx_ns"] - r.t0) / 1e9
            axs[1].step(tr, r.rate["target_bps"] / 1e6, where="post",
                        color=COLORS[cfg], ls=S.LINESTYLES[cfg], lw=1.1, label=DISPLAY[cfg])
        if r.tc is not None:
            ul = r.tc[r.tc["dir"] == "ul"]
            axs[2].plot((ul["t_ns"] - r.t0) / 1e9, ul["backlog_bytes"] / 1000,
                        color=COLORS[cfg], ls=S.LINESTYLES[cfg], lw=1.1, label=DISPLAY[cfg])
        if r.tel is not None:
            aoi = [M.mean_aoi_ms(r, max(0.0, x), min(60.0, x + 1.0)) for x in tt]
            axs[3].plot(tt + 0.5, aoi, color=COLORS[cfg], ls=S.LINESTYLES[cfg], lw=1.1,
                        label=DISPLAY[cfg])
        if r.decoded is not None:
            tdec = (r.decoded["t_complete_ns"] - r.t0) / 1e9
            cnt, edges = np.histogram(tdec, bins=np.arange(0, 61, 1))
            axs[4].step(edges[:-1], cnt, where="post", color=COLORS[cfg],
                        ls=S.LINESTYLES[cfg], lw=1.1, label=DISPLAY[cfg])
    axs[0].axhline(300, ls="--", color="#333333", lw=0.8)
    axs[1].plot([0, 10, 10, 40, 40, 60], [5, 5, 1.2, 1.2, 5, 5], color="#333333", lw=0.8,
                ls=":", label="Kapasitas UL")
    axs[3].axhline(250, ls="--", color="#333333", lw=0.8)
    axs[4].axhline(27, ls="--", color="#333333", lw=0.8)
    _base_time_axes(axs[0], ylog=True, yticks=[100, 300, 500, 1000, 2000],
                    ylim=(60, 3000), ylabel="RTT transaksi (ms)")
    _base_time_axes(axs[1], yticks=[0, 1, 2, 3, 4, 5], ylim=(0, 5),
                    ylabel="Target \u0062itrate (Mbit/s)")
    _base_time_axes(axs[2], yticks=[0, 50, 100, 150, 200, 250], ylim=(0, 270),
                    ylabel="Backlog uplink (kB)")
    _base_time_axes(axs[3], ylog=True, yticks=[100, 250, 500, 1000, 2500, 5000],
                    ylim=(100, 6000), ylabel="AoI telemetri (ms)")
    _base_time_axes(axs[4], yticks=[0, 10, 20, 30, 40, 50, 60], ylim=(0, 60),
                    ylabel="Laju dekode (fps)")
    axs[4].set_xlabel(_YLABEL_T)
    for ax in axs:
        _shade(ax)
    _legend(axs[0], ncol=4)
    fig.suptitle(f"Respons skenario Penurunan \u2014 blok {blk}")
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig_response_M2.png"), dpi=S.DPI)
    plt.close(fig)


def stability_plot(runs_dir, out):
    d = os.path.join(runs_dir, "stability-B2-M1")
    if not os.path.isdir(d):
        return
    r = M.load_run(d)
    fig, axs = plt.subplots(4, 1, figsize=(9, 10), sharex=True)
    raw, roll = "#4D4D4D", "#D55E00"
    xt = list(range(0, 1801, 300))

    p = r.probes.sort_values("t_sched_ns")
    tp = (p["t_sched_ns"] - r.t0) / 1e9
    rtt = M.bounded_rtt(p)
    roll_p95 = pd.Series(rtt, index=pd.to_timedelta(tp, unit="s")).rolling(
        "180s", min_periods=30).quantile(0.95)
    axs[0].plot(tp, rtt, "-", lw=0.6, color=raw, alpha=0.55, label="RTT per probe")
    axs[0].plot(tp, roll_p95.to_numpy(), "-", color=roll, lw=1.0, label="P95 bergulir 180 s")
    axs[0].axhline(300, ls="--", color="#333333", lw=0.8)
    ymax0 = max(350, int(np.nanmax(rtt) * 1.08) + 10)
    S.apply_axis(axs[0], xticks=xt, xlim=(0, 1800), yticks=[0, 100, 200, 300],
                 ylim=(0, ymax0), ylabel="RTT (ms)")
    axs[0].legend(loc="upper right")

    aoi = np.array([M.mean_aoi_ms(r, t, t + 1) for t in range(1800)])
    t_aoi = np.arange(1800) + 0.5
    roll_aoi = pd.Series(aoi).rolling(60, center=True, min_periods=10).mean()
    axs[1].plot(t_aoi, aoi, "-", lw=0.6, color=raw, alpha=0.55, label="AoI rerata per detik")
    axs[1].plot(t_aoi, roll_aoi.to_numpy(), "-", color=roll, lw=1.0, label="Rerata bergulir 60 s")
    axs[1].axhline(250, ls="--", color="#333333", lw=0.8)
    S.apply_axis(axs[1], xticks=xt, xlim=(0, 1800), yticks=[0, 50, 100, 150, 200, 250],
                 ylim=(0, 260), ylabel="AoI telemetri (ms)")
    axs[1].legend(loc="upper right")

    tdec = (r.decoded["t_complete_ns"] - r.t0) / 1e9
    edges = np.arange(0, 1800 + 1, 1)
    cnt, _ = np.histogram(tdec, bins=edges)
    roll_fps = pd.Series(cnt, index=edges[:-1]).rolling(30, center=True, min_periods=10).mean()
    axs[2].step(edges[:-1], cnt, where="post", lw=0.5, color=raw, alpha=0.35,
                label="Frame/s per detik")
    axs[2].plot(edges[:-1], roll_fps.to_numpy(), "-", color=roll, lw=1.0,
                label="Rerata bergulir 30 s")
    axs[2].axhline(27, ls="--", color="#333333", lw=0.8)
    S.apply_axis(axs[2], xticks=xt, xlim=(0, 1800), yticks=[0, 10, 20, 30, 40],
                 ylim=(0, 40), ylabel="Laju dekode (fps)")
    axs[2].legend(loc="upper right")

    axs[3].set_ylabel("RSS encoder (MB)")
    if r.res is not None:
        t = (r.res["pc_rx_ns"] - r.t0) / 1e9
        axs[3].plot(t, r.res["rss_encoder_bytes"] / 1e6, color="#0072B2", lw=0.8,
                    label="RSS encoder")
        ax4 = axs[3].twinx()
        ax4.plot(t, r.res["temp_c"], color="#D55E00", lw=0.6, alpha=0.75, label="Suhu")
        ax4.axhline(80, ls="--", color="#333333", lw=0.8)
        ax4.set_ylabel("Suhu (\u00b0C)")
        ax4.yaxis.set_major_formatter(S.id_formatter())
        ax4.grid(False)
        ax4.set_yticks([60, 65, 70, 75, 80])
        thr = sorted(set(str(x) for x in r.res["throttled"].dropna()))
        axs[3].set_title("thr\u006fttled=" + ", ".join(thr), fontsize=9)
        S.apply_axis(axs[3], xticks=xt, xlim=(0, 1800), yticks=[0, 25, 50, 75, 100, 125, 150],
                     ylim=(0, 150), ylabel="RSS encoder (MB)")
    axs[3].set_xlabel(_YLABEL_T)
    for ax in axs:
        ax.set_xlim(0, 1800)
        ax.grid(True, alpha=0.6)
    fig.suptitle(r"Uji stabilitas $\mathrm{P}_1\mathrm{A}_1$ pada skenario Stabil (30 menit)")
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig_stability.png"), dpi=S.DPI)
    plt.close(fig)


def box(df, col, ylabel, fname, target=None, log=False, yticks=None, ylim=None):
    fig, axs = plt.subplots(1, 2, figsize=(9, 3.6), sharey=True)
    for ax, scn in zip(axs, ["M1", "M2"]):
        g = df[df["scenario"] == scn]
        for i, cfg in enumerate(ORDER):
            v = g[g["config"] == cfg][col].astype(float).dropna()
            if not len(v):
                continue
            ax.boxplot(
                [v], positions=[i], widths=0.5, patch_artist=True,
                showmeans=True, showfliers=False, manage_ticks=False,
                boxprops=dict(facecolor=COLORS[cfg], alpha=0.22, edgecolor=COLORS[cfg]),
                whiskerprops=dict(color=COLORS[cfg]),
                capprops=dict(color=COLORS[cfg]),
                medianprops=dict(color="#111111", linewidth=1.2),
                meanprops=dict(marker="D", markerfacecolor="white", markeredgecolor="#111111", markersize=4),
            )
            ax.plot(np.full(len(v), i) + np.linspace(-0.12, 0.12, max(len(v), 1))[: len(v)], v,
                    linestyle="none", marker=S.MARKERS[cfg], color=COLORS[cfg], alpha=0.75, ms=3)
        if target is not None:
            ax.axhline(target, ls="--", color="#333333", lw=0.8)
        ax.set_xticks(range(4), [DISPLAY[c] for c in ORDER])
        ax.set_title(SCEN_DISPLAY[scn])
        S.apply_axis(ax, ylog=log, yticks=yticks, ylim=ylim, grid_axis="y", format_x=False)
    axs[0].set_ylabel(ylabel)
    fig.tight_layout()
    fig.savefig(os.path.join(os.path.dirname(fname), os.path.basename(fname)), dpi=S.DPI)
    plt.close(fig)


def make_all(runs_dir, df, out):
    response_timeseries_band(runs_dir, df, out)
    stability_plot(runs_dir, out)
    box(df, "p95_bounded_ms", "P95 RTT (ms)", os.path.join(out, "fig_p95_per_run.png"),
        300, log=True, yticks=[100, 300, 500, 1000, 2000], ylim=(60, 3000))
    box(df, "aoi_mean_ms", "AoI rata-rata (ms)", os.path.join(out, "fig_aoi_per_run.png"),
        250, log=True, yticks=[100, 250, 500, 1000, 2500, 5000], ylim=(100, 6000))
    box(df, "fps_decoded", "Laju dekode (fps)", os.path.join(out, "fig_fps_per_run.png"),
        27, yticks=[0, 5, 10, 15, 20, 25, 30], ylim=(0, 32))
    box(df, "ack_ratio", "Rasio ACK", os.path.join(out, "fig_ack_ratio.png"),
        0.99, yticks=[0, 0.2, 0.4, 0.6, 0.8, 1.0], ylim=(0, 1.05))
    box(df, "res_cpu_mean", "CPU rata-rata (% 4 inti)", os.path.join(out, "fig_cpu.png"),
        70, yticks=[0, 10, 20, 30, 40, 50, 60, 70, 80], ylim=(0, 80))

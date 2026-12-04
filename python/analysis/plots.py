"""Grafik minimum Subbab 3.7.6. Satu warna per konfigurasi, konsisten di semua grafik."""
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from . import metrics as M  # noqa: E402

COLORS = {"B0": "#6b7280", "B1a": "#2563eb", "B1b": "#d97706", "B2": "#059669"}
ORDER = ["B0", "B1a", "B1b", "B2"]


def _shade(ax):
    ax.axvspan(10, 40, color="#f1f5f9", zorder=0, label="kapasitas 1,2 Mbit/s")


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
        axs[0].plot(t, M.bounded_rtt(p), ".", ms=3, color=COLORS[cfg], label=cfg)
        if r.rate is not None:
            tr = (r.rate["pc_rx_ns"] - r.t0) / 1e9
            axs[1].step(tr, r.rate["target_bps"] / 1e6, where="post", color=COLORS[cfg], label=cfg)
        if r.tc is not None:
            ul = r.tc[r.tc["dir"] == "ul"]
            axs[2].plot((ul["t_ns"] - r.t0) / 1e9, ul["backlog_bytes"] / 1000, color=COLORS[cfg], label=cfg)
    axs[0].axhline(150, ls="--", color="k", lw=0.8)
    axs[0].set_yscale("log")
    axs[0].set_ylabel("RTT transaksi (ms, tenggat 2000)")
    axs[1].plot([0, 10, 10, 40, 40, 60], [5, 5, 1.2, 1.2, 5, 5], color="k", lw=0.8, ls=":", label="kapasitas UL")
    axs[1].set_ylabel("target bitrate (Mbit/s)")
    axs[2].set_ylabel("backlog uplink (kB)")
    axs[2].set_xlabel("t (s) relatif t0")
    for ax in axs:
        _shade(ax)
        ax.set_xlim(0, 60)
        ax.grid(alpha=0.3)
    axs[0].legend(ncol=4, fontsize=8)
    fig.suptitle(f"Skenario M2 — blok {blk}")
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig_timeseries_M2.png"), dpi=150)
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
        axs[0].plot(t, M.bounded_rtt(p), ".", ms=3, color=COLORS[cfg], label=cfg)
        if r.tel is not None:
            aoi = [M.mean_aoi_ms(r, max(0.0, x), min(60.0, x + 1.0)) for x in tt]
            axs[1].plot(tt + 0.5, aoi, "-", color=COLORS[cfg], label=cfg)
        if r.decoded is not None:
            tdec = (r.decoded["t_complete_ns"] - r.t0) / 1e9
            cnt, edges = np.histogram(tdec, bins=np.arange(0, 61, 1))
            axs[2].step(edges[:-1], cnt, where="post", color=COLORS[cfg], label=cfg)
    axs[0].axhline(150, ls="--", color="k", lw=0.8)
    axs[0].set_yscale("log")
    axs[0].set_ylabel("RTT transaksi (ms)")
    axs[1].axhline(250, ls="--", color="k", lw=0.8)
    axs[1].set_yscale("log")
    axs[1].set_ylabel("AoI telemetri (ms)")
    axs[2].axhline(27, ls="--", color="k", lw=0.8)
    axs[2].set_ylabel("laju dekode (frame/s)")
    axs[2].set_xlabel("t (s) relatif t0")
    for ax in axs:
        _shade(ax)
        ax.set_xlim(0, 60)
        ax.grid(alpha=0.3)
    axs[0].legend(ncol=4, fontsize=8)
    fig.suptitle(f"Respons tiga trafik pada M2 — blok {blk}")
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig_traffic_M2.png"), dpi=150)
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
            ax.fill_between(x, lo, hi, color=COLORS[cfg], alpha=0.2)
            ax.plot(x, med, color=COLORS[cfg], lw=1.2, label=cfg)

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
    axs[0].axhline(150, ls="--", color="k", lw=0.8)
    axs[0].set_yscale("log")
    axs[0].set_ylabel("RTT transaksi (ms)")
    axs[1].plot([0, 10, 10, 40, 40, 60], [5, 5, 1.2, 1.2, 5, 5], color="k", lw=0.8, ls=":", label="kapasitas UL")
    axs[1].set_ylabel("target bitrate (Mbit/s)")
    axs[2].set_ylabel("backlog uplink (kB)")
    axs[3].axhline(250, ls="--", color="k", lw=0.8)
    axs[3].set_yscale("log")
    axs[3].set_ylabel("AoI telemetri (ms)")
    axs[4].axhline(27, ls="--", color="k", lw=0.8)
    axs[4].set_ylabel("laju dekode (frame/s)")
    axs[4].set_xlabel("t (s) relatif t0")
    for ax in axs:
        _shade(ax)
        ax.set_xlim(0, 60)
        ax.grid(alpha=0.3)
    axs[0].legend(ncol=4, fontsize=8)
    fig.suptitle("Respons M2 — median dan rentang min–maks dari 5 blok")
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig_response_band_M2.png"), dpi=150)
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
        axs[0].plot(t, M.bounded_rtt(p), ".", ms=3, color=COLORS[cfg], label=cfg)
        if r.rate is not None:
            tr = (r.rate["pc_rx_ns"] - r.t0) / 1e9
            axs[1].step(tr, r.rate["target_bps"] / 1e6, where="post", color=COLORS[cfg], label=cfg)
        if r.tc is not None:
            ul = r.tc[r.tc["dir"] == "ul"]
            axs[2].plot((ul["t_ns"] - r.t0) / 1e9, ul["backlog_bytes"] / 1000, color=COLORS[cfg], label=cfg)
        if r.tel is not None:
            aoi = [M.mean_aoi_ms(r, max(0.0, x), min(60.0, x + 1.0)) for x in tt]
            axs[3].plot(tt + 0.5, aoi, "-", color=COLORS[cfg], label=cfg)
        if r.decoded is not None:
            tdec = (r.decoded["t_complete_ns"] - r.t0) / 1e9
            cnt, edges = np.histogram(tdec, bins=np.arange(0, 61, 1))
            axs[4].step(edges[:-1], cnt, where="post", color=COLORS[cfg], label=cfg)
    axs[0].axhline(150, ls="--", color="k", lw=0.8)
    axs[0].set_yscale("log")
    axs[0].set_ylabel("RTT transaksi (ms)")
    axs[1].plot([0, 10, 10, 40, 40, 60], [5, 5, 1.2, 1.2, 5, 5], color="k", lw=0.8, ls=":", label="kapasitas UL")
    axs[1].set_ylabel("target bitrate (Mbit/s)")
    axs[2].set_ylabel("backlog uplink (kB)")
    axs[3].axhline(250, ls="--", color="k", lw=0.8)
    axs[3].set_yscale("log")
    axs[3].set_ylabel("AoI telemetri (ms)")
    axs[4].axhline(27, ls="--", color="k", lw=0.8)
    axs[4].set_ylabel("laju dekode (frame/s)")
    axs[4].set_xlabel("t (s) relatif t0")
    for ax in axs:
        _shade(ax)
        ax.set_xlim(0, 60)
        ax.grid(alpha=0.3)
    axs[0].legend(ncol=4, fontsize=8)
    fig.suptitle(f"Respons M2 — blok {blk}")
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig_response_M2.png"), dpi=150)
    plt.close(fig)


def stability_plot(runs_dir, out):
    d = os.path.join(runs_dir, "stability-B2-M1")
    if not os.path.isdir(d):
        return
    r = M.load_run(d)
    fig, axs = plt.subplots(4, 1, figsize=(9, 10), sharex=True)

    p = r.probes.sort_values("t_sched_ns")
    tp = (p["t_sched_ns"] - r.t0) / 1e9
    rtt = M.bounded_rtt(p)
    roll_p95 = pd.Series(rtt, index=pd.to_timedelta(tp, unit="s")).rolling(
        "180s", min_periods=30
    ).quantile(0.95)
    axs[0].plot(tp, rtt, ".", ms=2.5, color="#111827", alpha=0.45, label="RTT per probe")
    axs[0].plot(tp, roll_p95.to_numpy(), "-", color="#dc2626", lw=0.9, label="P95 bergulir 180 s")
    axs[0].axhline(150, ls="--", color="k", lw=0.8)
    axs[0].set_ylabel("RTT (ms)")
    axs[0].set_ylim(0, max(160, np.nanmax(rtt) * 1.08))
    axs[0].legend(fontsize=7, loc="upper right")

    aoi = np.array([M.mean_aoi_ms(r, t, t + 1) for t in range(1800)])
    t_aoi = np.arange(1800) + 0.5
    roll_aoi = pd.Series(aoi).rolling(60, center=True, min_periods=10).mean()
    axs[1].plot(t_aoi, aoi, "-", lw=0.6, color="#111827", alpha=0.55, label="AoI rerata per detik")
    axs[1].plot(t_aoi, roll_aoi.to_numpy(), "-", color="#dc2626", lw=0.9, label="rerata bergulir 60 s")
    axs[1].axhline(250, ls="--", color="k", lw=0.8)
    axs[1].set_ylabel("AoI telemetri (ms)")
    axs[1].set_ylim(0, 260)
    axs[1].legend(fontsize=7, loc="upper right")

    tdec = (r.decoded["t_complete_ns"] - r.t0) / 1e9
    edges = np.arange(0, 1800 + 1, 1)
    cnt, _ = np.histogram(tdec, bins=edges)
    roll_fps = pd.Series(cnt, index=edges[:-1]).rolling(
        30, center=True, min_periods=10
    ).mean()
    axs[2].step(edges[:-1], cnt, where="post", lw=0.5, color="#111827", alpha=0.35, label="frame/s per detik")
    axs[2].plot(edges[:-1], roll_fps.to_numpy(), "-", color="#dc2626", lw=0.9, label="rerata bergulir 30 s")
    axs[2].axhline(27, ls="--", color="k", lw=0.8)
    axs[2].set_ylabel("laju dekode (frame/s)")
    axs[2].set_ylim(0, max(35, int(np.nanmax(cnt)) + 2))
    axs[2].legend(fontsize=7, loc="upper right")

    axs[3].set_ylabel("RSS encoder (MB)")
    if r.res is not None:
        t = (r.res["pc_rx_ns"] - r.t0) / 1e9
        axs[3].plot(t, r.res["rss_encoder_bytes"] / 1e6, color="#059669", lw=0.8, label="RSS encoder")
        ax4 = axs[3].twinx()
        ax4.plot(t, r.res["temp_c"], color="#d97706", lw=0.6, alpha=0.7, label="suhu")
        ax4.axhline(80, ls="--", color="k", lw=0.8)
        ax4.set_ylabel("suhu (°C)")
        thr = sorted(set(str(x) for x in r.res["throttled"].dropna()))
        axs[3].set_title("throttled=" + ", ".join(thr), fontsize=9)
    axs[3].set_xlabel("t (s)")

    for ax in axs:
        ax.set_xlim(0, 1800)
        ax.grid(alpha=0.3)
    fig.suptitle("Uji stabilitas B2–M1 (30 menit)")
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig_stability.png"), dpi=150)
    plt.close(fig)


def box(df, col, ylabel, fname, target=None, log=False):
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
                boxprops=dict(facecolor=COLORS[cfg], alpha=0.25, edgecolor=COLORS[cfg]),
                whiskerprops=dict(color=COLORS[cfg]),
                capprops=dict(color=COLORS[cfg]),
                medianprops=dict(color="black", linewidth=1.2),
                meanprops=dict(marker="D", markerfacecolor="white", markeredgecolor="black", markersize=4),
            )
            ax.plot(np.full(len(v), i) + np.linspace(-0.12, 0.12, max(len(v), 1))[: len(v)], v,
                    "o", color=COLORS[cfg], alpha=0.65, ms=3)
        if target is not None:
            ax.axhline(target, ls="--", color="k", lw=0.8)
        ax.set_xticks(range(4), ORDER)
        ax.set_title(scn)
        ax.grid(alpha=0.3, axis="y")
        if log:
            ax.set_yscale("log")
    axs[0].set_ylabel(ylabel)
    fig.tight_layout()
    fig.savefig(os.path.join(os.path.dirname(fname), os.path.basename(fname)), dpi=150)
    plt.close(fig)


def make_all(runs_dir, df, out):
    response_timeseries_band(runs_dir, df, out)
    stability_plot(runs_dir, out)
    box(df, "p95_bounded_ms", "P95 RTT terbatas tenggat (ms)", os.path.join(out, "fig_p95_per_run.png"), 150, log=True)
    box(df, "aoi_mean_ms", "rata-rata AoI (ms)", os.path.join(out, "fig_aoi_per_run.png"), 250, log=True)
    box(df, "fps_decoded", "frame unik/s", os.path.join(out, "fig_fps_per_run.png"), 27)
    box(df, "ack_ratio", "rasio respons", os.path.join(out, "fig_ack_ratio.png"), 0.99)
    box(df, "res_cpu_mean", "CPU rata-rata (% 4 inti)", os.path.join(out, "fig_cpu.png"), 70)

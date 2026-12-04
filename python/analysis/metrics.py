"""Metrik per run sesuai Subbab 3.7 proposal (revisi-1).

Semua waktu jendela dihitung relatif t0 (t0.json dari GCS) dengan jam PC.
Data Pi diselaraskan memakai waktu TERIMA PC dari jalur instrumentasi
(rate_pc.csv, resources_pc.csv), bukan jam Pi.

Fungsi utama: `run_metrics(run_dir) -> dict`.
"""
import json
import math
import os
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

NS = 1_000_000_000
D_MS = 2000.0                       # tenggat transaksi (Persamaan 3.5)
P95_TARGET_MS = 150.0
ACK_RATIO_TARGET = 0.99
AOI_TARGET_MS = 250.0
FPS_RATIO_TARGET = 0.90
CPU_MAX_PCT, RSS_MAX_B, TEMP_MAX_C = 70.0, 1 << 30, 80.0
LOW_CAP_BPS = 1.2e6
OFFERED_FRAC = 0.80                 # 0,96 Mbit/s pada fase rendah
OVERHEAD_B = 66                     # perkiraan IP+UDP+QUIC+frame per unit — kalibrasi dengan capture
BACKLOG_SLOPE_TOL_BPS = 1500.0      # toleransi kemiringan backlog (B/s) — bekukan saat pilot

# Jendela indikator (Tabel 3.5). Keputusan K1 (2026-11-04): I1/I3 tetap 10–40 s; 15–40 s hanya deskriptif.
WINDOWS = {
    "M2": {"I1": (10, 40), "I2": (10, 40), "I3": (10, 40), "I4": (15, 40), "I5": (0, 60)},
    "M1": {"I1": (0, 60), "I2": (0, 60), "I3": (0, 60), "I4": (0, 60), "I5": (0, 60)},
}
PHASES_M2 = {"awal": (0, 10), "transien": (10, 15), "rendah_lanjut": (15, 40), "pulih": (40, 60)}


def p95_nearest_rank(x):
    """P95 metode nearest-rank: urutkan n nilai, ambil indeks ceil(0,95 n)."""
    x = np.sort(np.asarray(x, dtype=float))
    if len(x) == 0:
        return float("nan")
    return float(x[int(math.ceil(0.95 * len(x))) - 1])


def _read(path, **kw):
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return pd.read_csv(path, **kw)
    gz = path + ".gz"
    if os.path.exists(gz) and os.path.getsize(gz) > 0:
        return pd.read_csv(gz, **kw)
    return None


def _instr(path, header_src):
    """rate_pc.csv / resources_pc.csv: pc_rx_ns + payload berkolom seperti berkas Pi."""
    df = _read(path)
    hdr = _read(header_src, nrows=0)
    if df is None or hdr is None:
        return None
    cols = list(hdr.columns)
    vals = df["payload"].str.split(",", expand=True)
    vals.columns = cols[: vals.shape[1]]
    out = vals.apply(pd.to_numeric, errors="coerce")
    if "action" in vals:
        out["action"] = vals["action"]
    if "throttled" in vals:
        out["throttled"] = vals["throttled"]
    out.insert(0, "pc_rx_ns", df["pc_rx_ns"].astype("int64"))
    return out


@dataclass
class Run:
    d: str
    manifest: dict
    t0: int
    config: str
    scenario: str
    block: str
    probes: pd.DataFrame
    tel: pd.DataFrame
    decoded: pd.DataFrame = None
    video_rx: pd.DataFrame = None
    rate: pd.DataFrame = None
    res: pd.DataFrame = None
    tc: pd.DataFrame = None
    cap: pd.DataFrame = None
    queues: pd.DataFrame = None
    comp_summary: dict = field(default_factory=dict)
    fps_src: float = 30.0


def load_run(d):
    man = json.load(open(os.path.join(d, "manifest.json"))) if os.path.exists(os.path.join(d, "manifest.json")) else {}
    t0 = json.load(open(os.path.join(d, "t0.json")))["t0_ns"]
    pi = os.path.join(d, "pi") if os.path.isdir(os.path.join(d, "pi")) else d
    rid = os.path.basename(d.rstrip("/"))
    parts = rid.split("-")
    cfg = man.get("config", parts[-2])
    scn = man.get("scenario", parts[-1])
    cs = os.path.join(pi, "companion_summary.json")
    return Run(
        d=d, manifest=man, t0=t0, config=cfg, scenario=scn, block=parts[0],
        probes=_read(os.path.join(d, "probes.csv")), tel=_read(os.path.join(d, "telemetry.csv")),
        decoded=_read(os.path.join(d, "decoded.csv")), video_rx=_read(os.path.join(d, "video_rx.csv")),
        rate=_instr(os.path.join(d, "rate_pc.csv"), os.path.join(pi, "rate.csv")),
        res=_instr(os.path.join(d, "resources_pc.csv"), os.path.join(pi, "resources.csv")),
        tc=_read(os.path.join(d, "tc_stats.csv")), cap=_read(os.path.join(d, "capacity_events.csv")),
        queues=_read(os.path.join(pi, "queues.csv")),
        comp_summary=json.load(open(cs)) if os.path.exists(cs) else {},
        fps_src=float(man.get("experiment", {}).get("video", {}).get("fps", 30)),
    )


# ------------------------------------------------------------------ RTT & respons
def bounded_rtt(p):
    """Persamaan 3.5: RTT teramati bila status ok, selain itu penalti D."""
    rtt = pd.to_numeric(p["rtt_ms"], errors="coerce")
    return np.where(p["status"] == "ok", rtt, D_MS)


def probe_window(r, lo, hi):
    t = (r.probes["t_sched_ns"] - r.t0) / NS
    return r.probes[(t >= lo - 1e-9) & (t < hi - 1e-9)]


def rtt_stats(r, lo, hi):
    w = probe_window(r, lo, hi)
    if len(w) == 0:
        return {}
    b = bounded_rtt(w)
    ok = w["status"] == "ok"
    rtt_ok = pd.to_numeric(w.loc[ok, "rtt_ms"], errors="coerce")
    fwd = (pd.to_numeric(w["adapter_ns"], errors="coerce") - pd.to_numeric(w["t_release_ns"], errors="coerce")) / 1e6
    ret = (pd.to_numeric(w["t_ack_ns"], errors="coerce") - pd.to_numeric(w["adapter_ns"], errors="coerce")) / 1e6
    return {
        "n_sched": len(w), "n_ok": int(ok.sum()),
        "ack_ratio": ok.mean(),
        "p95_bounded_ms": p95_nearest_rank(b),
        "p95_received_ms": p95_nearest_rank(rtt_ok) if len(rtt_ok) else float("nan"),
        "frac_le_150": float((np.asarray(b) <= P95_TARGET_MS).mean()),
        "frac_timeout": float((w["status"] != "ok").mean()),
        "median_forward_ms": float(np.nanmedian(fwd)) if fwd.notna().any() else float("nan"),
        "median_return_ms": float(np.nanmedian(ret)) if ret.notna().any() else float("nan"),
        "release_lag_ms_max": float(((w["t_release_ns"] - w["t_sched_ns"]) / 1e6).max()),
    }


def ack_app_wait(r, lo, hi):
    """Waktu tunggu COMMAND_ACK di antrean aplikasi Pi (durasi jam Pi), untuk probe
    yang dijadwalkan pada jendela [lo, hi) — uji langsung mekanisme P."""
    q = r.queues
    if q is None:
        return float("nan")
    w = probe_window(r, lo, hi)
    acks = q[(q["class"] == "ack") & (q["event"] == "deq")]
    acks = acks[acks["key"].isin(w["txid"])]
    if len(acks) == 0:
        return float("nan")
    return p95_nearest_rank((acks["t_ns"] - acks["enq_ns"]) / 1e6)


# ------------------------------------------------------------------ AoI (Persamaan 3.7)
def mean_aoi_ms(r, lo, hi):
    tel = r.tel.sort_values("rx_ns")
    a, b = r.t0 + int(lo * NS), r.t0 + int(hi * NS)
    rx = tel["rx_ns"].to_numpy(np.int64)
    ing = tel["ingress_ns"].to_numpy(np.int64)
    before = rx < a
    if not before.any():
        return float("nan")  # tidak dapat ditentukan → I3 gagal
    u = ing[before].max()
    area, t_prev = 0.0, a
    for t_rx, t_in in zip(rx[(rx >= a) & (rx < b)], ing[(rx >= a) & (rx < b)]):
        area += (t_rx - t_prev) * ((t_rx + t_prev) / 2 - u)
        t_prev = t_rx
        u = max(u, t_in)  # hanya cap yang lebih baru memperbarui u(t)
    area += (b - t_prev) * ((b + t_prev) / 2 - u)
    return area / (b - a) / 1e6


# ------------------------------------------------------------------ video (Persamaan 3.8)
def fps_decoded(r, lo, hi):
    a, b = r.t0 + lo * NS, r.t0 + hi * NS
    if r.decoded is not None:
        d = r.decoded[(r.decoded["t_decode_ns"] >= a) & (r.decoded["t_decode_ns"] < b)]
        return d["frame_id"].nunique() / (hi - lo), "decoded"
    if r.video_rx is not None:  # cadangan: frame terakit (tanpa decoder) — ditandai
        v = r.video_rx[(r.video_rx["status"] == "complete") & (r.video_rx["event_ns"] >= a) & (r.video_rx["event_ns"] < b)]
        return v["frame_id"].nunique() / (hi - lo), "reassembled_only"
    return float("nan"), "none"


def max_video_gap_ms(r, lo, hi):
    src = r.decoded if r.decoded is not None else r.video_rx
    col = "t_decode_ns" if r.decoded is not None else "event_ns"
    if src is None:
        return float("nan"), float("nan")
    if r.decoded is None:
        src = src[src["status"] == "complete"]
    a, b = r.t0 + lo * NS, r.t0 + hi * NS
    t = np.sort(src[(src[col] >= a) & (src[col] < b)][col].to_numpy(np.int64))
    t = np.concatenate([[a], t, [b]])
    gaps = np.diff(t) / 1e6
    return float(gaps.max()), float(gaps[gaps > 300].sum())


# ------------------------------------------------------------------ sumber daya (I5)
def resources(r, lo, hi):
    if r.res is None:
        return {"cpu_mean": float("nan"), "rss_max": float("nan"), "temp_max": float("nan"), "new_throttle": None}
    a, b = r.t0 + lo * NS, r.t0 + hi * NS
    w = r.res[(r.res["pc_rx_ns"] >= a) & (r.res["pc_rx_ns"] < b)]
    core_cols = [c for c in w.columns if c.startswith("cpu") and c.endswith("_pct") and c != "cpu_total_pct"]
    thr = w["throttled"].dropna().astype(str)
    bits = [int(x, 16) for x in thr if x.startswith("0x")]
    pre = r.manifest.get("preflight", {}).get("throttled")
    sticky0 = (int(pre, 16) >> 16) & 0xF if pre else 0
    new = any((v & 0xF) or (((v >> 16) & 0xF) & ~sticky0) for v in bits) if bits else None
    return {
        "cpu_mean": float(w["cpu_total_pct"].mean()),
        "cpu_p95": p95_nearest_rank(w["cpu_total_pct"]),
        "cpu_core_max": float(w[core_cols].max().max()) if core_cols else float("nan"),
        "rss_max": float(w["rss_bytes"].max()),
        "temp_max": float(w["temp_c"].max()),
        "new_throttle": new,
    }


def crashed(r):
    s = r.comp_summary
    if not s:
        return True
    errs = [e for e in s.get("errors", []) if "max-duration" not in e]
    return bool(errs) or not s.get("established", False)


# ------------------------------------------------------------------ adaptasi (Subbab 3.7.3)
def _change_time(r, t_rel):
    if r.cap is None:
        return None
    c = r.cap[np.isclose(r.cap["t_rel_s"], t_rel)]
    return int(c["t_after_ns"].iloc[0]) if len(c) else None


def offered_bps(rate):
    return (rate["enc_bytes"] + rate["handed_ack_bytes"] + rate["handed_tel_bytes"] + rate["enq_units"] * OVERHEAD_B) * 8 / 0.2


FIXED = {"B0", "B1a"}


def t_adapt_s(r):
    """Waktu dari perubahan kapasitas aktual sampai awal jendela 1 s pertama
    (grid 200 ms) dengan beban sumber ≤ 0,96 Mbit/s DAN kemiringan backlog ≤ toleransi."""
    tc_ = _change_time(r, 10.0)
    if r.scenario != "M2" or tc_ is None or r.rate is None or r.tc is None or r.config in FIXED:
        return float("nan")  # tidak berlaku untuk encoder tanpa adaptasi (Subbab 3.7.3)
    rate = r.rate.assign(off=offered_bps(r.rate))
    ul = r.tc[r.tc["dir"] == "ul"]
    end = r.t0 + 40 * NS
    s = tc_
    while s + NS <= end:
        rw = rate[(rate["pc_rx_ns"] >= s) & (rate["pc_rx_ns"] < s + NS)]
        bw = ul[(ul["t_ns"] >= s) & (ul["t_ns"] < s + NS)]
        if len(rw) >= 4 and (rw["off"] <= OFFERED_FRAC * LOW_CAP_BPS).all() and len(bw) >= 5:
            slope = np.polyfit((bw["t_ns"] - s) / NS, bw["backlog_bytes"], 1)[0]
            if slope <= BACKLOG_SLOPE_TOL_BPS:
                return (s - tc_) / NS
        s += NS // 5
    return float("inf")  # "tidak tercapai dalam 30 s"


def drain_time_s(r):
    """Waktu menuju backlog setara tunda ≤ 20 ms yang bertahan 1 s (semua konfigurasi)."""
    tc_ = _change_time(r, 10.0)
    if r.scenario != "M2" or tc_ is None or r.tc is None:
        return float("nan")
    ul = r.tc[(r.tc["dir"] == "ul") & (r.tc["t_ns"] >= tc_) & (r.tc["t_ns"] < r.t0 + 40 * NS)]
    ok = (ul["backlog_bytes"] * 8 / LOW_CAP_BPS) <= 0.020
    t = ul["t_ns"].to_numpy()
    okv = ok.to_numpy()
    for i in range(len(t)):
        j = np.searchsorted(t, t[i] + NS)
        if j < len(t) and okv[i:j].all() and t[i] > tc_ + NS // 5:
            return (t[i] - tc_) / NS
    return float("inf")


def video_recovery_s(r):
    t40 = _change_time(r, 40.0)
    if r.scenario != "M2" or t40 is None or r.rate is None or r.config in FIXED:
        return float("nan")
    rate = r.rate[r.rate["pc_rx_ns"] >= t40]
    bps = (rate["enc_bytes"] * 8 / 0.2).to_numpy()
    t = rate["pc_rx_ns"].to_numpy()
    for i in range(len(t)):
        j = np.searchsorted(t, t[i] + NS)
        if j <= len(t) and j - i >= 4 and (bps[i:j] >= 2.0e6).all():
            return (t[i] - t40) / NS
    return float("inf")


def m1_target_share(r):
    if r.rate is None:
        return float("nan")
    a, b = r.t0, r.t0 + 60 * NS
    w = r.rate[(r.rate["pc_rx_ns"] >= a) & (r.rate["pc_rx_ns"] < b)]
    return float((w["target_bps"] >= 2.0e6).mean()) if len(w) else float("nan")


# ------------------------------------------------------------------ indikator per run
def run_metrics(d):
    r = load_run(d)
    W = WINDOWS[r.scenario]
    out = {"run_id": os.path.basename(d.rstrip("/")), "block": r.block, "config": r.config, "scenario": r.scenario}
    s1 = rtt_stats(r, *W["I1"])
    s2 = rtt_stats(r, *W["I2"])
    aoi = mean_aoi_ms(r, *W["I3"])
    fps, fps_src_kind = fps_decoded(r, *W["I4"])
    gap_max, gap_tot = max_video_gap_ms(r, *W["I4"])
    res = resources(r, *W["I5"])
    out.update({
        "p95_bounded_ms": s1.get("p95_bounded_ms"), "p95_received_ms": s1.get("p95_received_ms"),
        "frac_le_150": s1.get("frac_le_150"), "frac_timeout": s1.get("frac_timeout"),
        "ack_ok": s2.get("n_ok"), "ack_sched": s2.get("n_sched"), "ack_ratio": s2.get("ack_ratio"),
        "aoi_mean_ms": aoi, "fps_decoded": fps, "fps_source": fps_src_kind, "fps_ratio": fps / r.fps_src,
        "video_gap_max_ms": gap_max, "video_gap_gt300_total_ms": gap_tot,
        **{f"res_{k}": v for k, v in res.items()}, "crash": crashed(r),
        "median_forward_ms": s1.get("median_forward_ms"), "median_return_ms": s1.get("median_return_ms"),
        "ack_app_wait_p95_ms": ack_app_wait(r, *W["I1"]),
    })
    # Indikator biner (Tabel 3.5)
    out["I1"] = int(s1.get("p95_bounded_ms", math.inf) <= P95_TARGET_MS)
    need = math.ceil(ACK_RATIO_TARGET * s2.get("n_sched", 0))
    out["I2"] = int(s2.get("n_ok", 0) >= need)
    out["I3"] = int(not math.isnan(aoi) and aoi < AOI_TARGET_MS)
    out["I4"] = int(not math.isnan(fps) and fps >= FPS_RATIO_TARGET * r.fps_src)
    out["I5"] = int(res["cpu_mean"] <= CPU_MAX_PCT and res["rss_max"] <= RSS_MAX_B and res["temp_max"] < TEMP_MAX_C
                    and res["new_throttle"] is False and not out["crash"])
    out["S"] = int(all(out[k] for k in ("I1", "I2", "I3", "I4", "I5")))
    out["n_indicators"] = sum(out[k] for k in ("I1", "I2", "I3", "I4", "I5"))
    # Lonjakan (Persamaan 3.13–3.15)
    if r.scenario == "M2":
        qn = rtt_stats(r, 0, 10).get("p95_bounded_ms")
        ql = rtt_stats(r, 10, 40).get("p95_bounded_ms")
        out.update({"Q_normal_ms": qn, "Q_low_ms": ql, "E_ms": max(0.0, ql - qn),
                    "T_adapt_s": t_adapt_s(r), "drain_s": drain_time_s(r), "video_recovery_s": video_recovery_s(r)})
        for ph, (lo, hi) in PHASES_M2.items():
            st = rtt_stats(r, lo, hi)
            out[f"{ph}_p95_ms"] = st.get("p95_bounded_ms")
            out[f"{ph}_ack_ratio"] = st.get("ack_ratio")
            out[f"{ph}_aoi_ms"] = mean_aoi_ms(r, lo, hi)
            out[f"{ph}_fps"] = fps_decoded(r, lo, hi)[0]
            out[f"{ph}_ack_wait_p95_ms"] = ack_app_wait(r, lo, hi)
        # Analisis tambahan deskriptif (keputusan K1, 2026-11-04): I1/I3 pada 15–40 s.
        # Tidak masuk S; jendela utama tetap WINDOWS.
        out["I1_15_40_desc"] = int(out["rendah_lanjut_p95_ms"] <= P95_TARGET_MS)
        out["I3_15_40_desc"] = int(not math.isnan(out["rendah_lanjut_aoi_ms"]) and out["rendah_lanjut_aoi_ms"] < AOI_TARGET_MS)
    else:
        out["target_ge_2M_share"] = m1_target_share(r)
    return out

"""Validasi PROSEDURAL satu run (Subbab 3.6). Run dikeluarkan/diulang HANYA bila
gagal prosedur (konfigurasi salah, log rusak, bypass emulator, transisi di
luar toleransi). Kegagalan KINERJA (ACK hilang, crash sistem yang diteliti,
decoder gagal) TIDAK membuat run tidak sah.

    python3 -m analysis.validity runs/b1-B2-M2
"""
import json
import os
import sys

import pandas as pd

TOL_NS = 20_000_000


def check(d):
    reasons = []
    j = lambda p: json.load(open(os.path.join(d, p))) if os.path.exists(os.path.join(d, p)) else None  # noqa: E731
    man, t0, gs = j("manifest.json"), j("t0.json"), j("gcs_summary.json")
    pi = os.path.join(d, "pi") if os.path.isdir(os.path.join(d, "pi")) else d
    cs = json.load(open(os.path.join(pi, "companion_summary.json"))) if os.path.exists(os.path.join(pi, "companion_summary.json")) else None
    if os.path.exists(os.path.join(d, "INTERRUPTED")):
        return False, ["dihentikan operator (Ctrl-C)"]
    if not man or not t0:
        return False, ["manifest/t0 tidak ada"]
    p = pd.read_csv(os.path.join(d, "probes.csv")) if os.path.exists(os.path.join(d, "probes.csv")) else None
    if p is None or len(p) == 0:
        reasons.append("probes.csv kosong")
    else:
        if p["txid"].duplicated().any() or p["command_id"].duplicated().any():
            reasons.append("ID transaksi/command_id ganda")
        if list(p["idx"]) != list(range(len(p))):
            reasons.append("jadwal probe tidak lengkap")
    if cs and man and cs.get("treatment") != man.get("config"):
        reasons.append(f"konfigurasi companion {cs.get('treatment')} ≠ manifest {man.get('config')}")
    cap = os.path.join(d, "capacity_events.csv")
    if man.get("scenario") == "M2":
        if not os.path.exists(cap):
            reasons.append("capacity_events.csv tidak ada")
        else:
            c = pd.read_csv(cap)
            if len(c) != 2:
                reasons.append(f"jumlah perubahan kapasitas {len(c)} ≠ 2")
            for _, r in c.iterrows():
                if abs(r["t_before_ns"] - r["t_planned_ns"]) > TOL_NS or (r["t_after_ns"] - r["t_before_ns"]) > TOL_NS:
                    reasons.append(f"transisi t={r['t_rel_s']} di luar toleransi 20 ms")
    tcs = os.path.join(d, "tc_stats.csv")
    if os.path.exists(tcs) and cs:
        t = pd.read_csv(tcs)
        ul = t[t["dir"] == "ul"]
        if len(ul) < 2:
            reasons.append("tc_stats uplink kosong")
        else:
            through = (ul["sent_pkts"].iloc[-1] - ul["sent_pkts"].iloc[0]) + (ul["drops"].iloc[-1] - ul["drops"].iloc[0])
            if cs.get("udp_pkts", 0) and through < 0.5 * cs["udp_pkts"]:
                reasons.append(f"indikasi bypass emulator: {through} paket lewat tc vs {cs['udp_pkts']} dikirim")
    else:
        reasons.append("tc_stats.csv atau companion_summary.json tidak ada")
    tel = os.path.join(d, "telemetry.csv")
    if os.path.exists(tel):
        tt = pd.read_csv(tel)
        if len(tt) == 0:
            reasons.append("telemetri tidak diterima sama sekali (periksa instrumen)")
    # Decoder PC = instrumen eksternal (bukan sistem yang diteliti): bila tidak tersambung, I4 hanya dapat
    # dihitung dari frame terakit, sehingga run gagal prosedur dan diulang (Subbab 3.6).
    video_mode = ((man.get("experiment") or {}).get("video") or {}).get("mode")
    if video_mode == "encoder" and gs is not None and not gs.get("decoder_connected", False):
        reasons.append("decoder PC tidak tersambung (instrumen I4)")
    for f in ("rate_pc.csv", "resources_pc.csv"):
        if not os.path.exists(os.path.join(d, f)):
            reasons.append(f"{f} tidak ada (jalur instrumentasi)")
    return len(reasons) == 0, reasons


def main():
    d = sys.argv[1]
    ok, reasons = check(d)
    line = f"{os.path.basename(d.rstrip('/'))},{'SAH' if ok else 'GAGAL_PROSEDUR'},\"{'; '.join(reasons)}\""
    root = os.path.dirname(d.rstrip("/"))
    path = os.path.join(root, "validity.csv")
    new = not os.path.exists(path)
    with open(path, "a") as f:
        if new:
            f.write("run_id,verdict,reasons\n")
        f.write(line + "\n")
    print(line)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

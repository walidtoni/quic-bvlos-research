#!/usr/bin/env python3
"""Penjadwal kapasitas `tc` dan pencatat statistik antrean (PC, root).

* `--reset`: membangun ulang qdisc keempat antarmuka ke kondisi dasar sebelum
  run (antrean kosong) — BUKAN saat kapasitas berubah di tengah run.
* Menunggu `t0.json` dari GCS, lalu pada M2 mengubah kelas HTB uplink ke
  1,2 Mbit/s pada t0+10 s dan kembali ke 5 Mbit/s pada t0+40 s dengan
  `tc class change` (isi bfifo TIDAK di-reset). Waktu sebelum/sesudah
  perintah dicatat untuk ketidakpastian penerapan (≤ 20 ms, Tabel 3.4).
* Merekam backlog byte/paket, drop, dan byte terkirim setiap 100 ms.

* `--backend netns` (data utama, root): namespace emu_edge/emu_core dari netns_setup.sh.
  `--backend clab` (pengembangan, tanpa root): container clab-bvlos-edge/core dari emu/clab.py,
  dengan nama antarmuka yang sama.
* Perubahan kapasitas dan polling statistik memakai shell persisten di dalam
  namespace/container, sehingga tidak ada biaya start proses (`ip netns exec`,
  `docker exec`) di jalur waktu kritis.

Keluaran: tc_stats.csv, capacity_events.csv, tc_manifest.txt

    sudo python3 emu/tc_scheduler.py --scenario M2 --t0-file runs/x/t0.json --out runs/x --reset
    python3 emu/tc_scheduler.py --backend clab --scenario M2 --t0-file runs/x/t0.json --out runs/x --reset
"""
import argparse
import csv
import json
import os
import shlex
import subprocess
import threading
import time

SCEN = {"M1": [(0.0, 5_000_000)], "M2": [(0.0, 5_000_000), (10.0, 1_200_000), (40.0, 5_000_000)]}
UL = ("emu_edge", "e2c")
DL = ("emu_core", "c2e")
BACKEND = "netns"
CLAB_NODE = {"emu_edge": "clab-bvlos-edge", "emu_core": "clab-bvlos-core", "gcs": "clab-bvlos-gcs"}


def set_backend(b):
    global BACKEND
    BACKEND = b


def prefix(ns, interactive=False):
    if BACKEND == "clab":
        return ["docker", "exec"] + (["-i"] if interactive else []) + [CLAB_NODE[ns]]
    return ["ip", "netns", "exec", ns]


def sh(ns, cmd, check=True):
    return subprocess.run(prefix(ns) + cmd, check=check, capture_output=True, text=True)


class Shell:
    """Satu proses `sh` yang tetap hidup di dalam namespace/container."""

    def __init__(self, ns):
        self.p = subprocess.Popen(prefix(ns, interactive=True) + ["sh"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True, bufsize=1)

    def run(self, cmd):
        self.p.stdin.write(f"{shlex.join(cmd)}; rc=$?; echo; echo __END_$rc\n")
        self.p.stdin.flush()
        out = []
        while True:
            line = self.p.stdout.readline()
            if not line:
                return 1, "".join(out)
            if line.startswith("__END_"):
                return int(line[6:].strip() or 1), "".join(out)
            out.append(line)

    def close(self):
        if self.p.poll() is None:
            self.p.stdin.close()
            self.p.wait(timeout=5)


def reset(a):
    lim, burst = str(a.limit), str(a.burst)
    for (ns, dev), rate in ((UL, SCEN[a.scenario][0][1]), (DL, a.dl_rate)):
        sh(ns, ["tc", "qdisc", "del", "dev", dev, "root"], check=False)
        sh(ns, ["tc", "qdisc", "add", "dev", dev, "root", "handle", "1:", "htb", "default", "10"])
        sh(ns, ["tc", "class", "add", "dev", dev, "parent", "1:", "classid", "1:10", "htb",
                "rate", f"{rate}bit", "ceil", f"{rate}bit", "burst", burst, "cburst", burst])
        sh(ns, ["tc", "qdisc", "add", "dev", dev, "parent", "1:10", "handle", "10:", "bfifo", "limit", lim])
    for ns, dev, d in (("emu_core", "c2g", a.ul_delay_ms), ("emu_edge", "mv0", a.dl_delay_ms)):
        sh(ns, ["tc", "qdisc", "del", "dev", dev, "root"], check=False)
        sh(ns, ["tc", "qdisc", "add", "dev", dev, "root", "handle", "1:", "netem", "delay", f"{d}ms", "limit", "100000"])


def set_rate(shell, rate, burst):
    _, dev = UL
    rc, out = shell.run(["tc", "class", "change", "dev", dev, "parent", "1:", "classid", "1:10", "htb",
                         "rate", f"{rate}bit", "ceil", f"{rate}bit", "burst", str(burst), "cburst", str(burst)])
    if rc:
        raise RuntimeError(f"tc class change gagal: {out}")


def leaf_stats(shell, dev):
    _, out = shell.run(["tc", "-s", "-j", "qdisc", "show", "dev", dev])
    try:
        for q in json.loads(out.strip() or "[]"):
            if q.get("kind") == "bfifo":
                return q.get("backlog", 0), q.get("qlen", 0), q.get("drops", 0), q.get("bytes", 0), q.get("packets", 0)
    except json.JSONDecodeError:
        pass
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", choices=list(SCEN), required=True)
    ap.add_argument("--t0-file", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--limit", type=int, default=256000)
    ap.add_argument("--burst", type=int, default=1600)
    ap.add_argument("--dl-rate", type=int, default=10_000_000)
    ap.add_argument("--ul-delay-ms", type=float, default=50)
    ap.add_argument("--dl-delay-ms", type=float, default=15)
    ap.add_argument("--post-s", type=float, default=64, help="lama merekam setelah t0")
    ap.add_argument("--wait-t0-s", type=float, default=120)
    ap.add_argument("--backend", choices=["netns", "clab"], default="netns")
    a = ap.parse_args()
    set_backend(a.backend)
    os.makedirs(a.out, exist_ok=True)
    if a.reset:
        reset(a)
    with open(os.path.join(a.out, "tc_manifest.txt"), "w") as f:
        for ns, dev in (UL, DL, ("emu_core", "c2g"), ("emu_edge", "mv0")):
            f.write(f"## {ns} {dev}\n{sh(ns, ['tc', '-d', 'qdisc', 'show', 'dev', dev], check=False).stdout}")
            f.write(sh(ns, ["tc", "-d", "class", "show", "dev", dev], check=False).stdout)
    fs = open(os.path.join(a.out, "tc_stats.csv"), "w", newline="")
    ws = csv.writer(fs)
    ws.writerow(["t_ns", "dir", "rate_bps", "backlog_bytes", "backlog_pkts", "drops", "sent_bytes", "sent_pkts"])
    fe = open(os.path.join(a.out, "capacity_events.csv"), "w", newline="")
    we = csv.writer(fe)
    we.writerow(["t_rel_s", "t_planned_ns", "t_before_ns", "t_after_ns", "rate_bps", "tool"])

    state = {"rate": SCEN[a.scenario][0][1], "stop": False}
    ctl = Shell(UL[0])  # shell kendali dibuka sebelum t0 (hangat)
    stat_sh = {UL[0]: Shell(UL[0]), DL[0]: Shell(DL[0])}

    def stats_loop():
        # Thread + shell terpisah agar polling statistik tidak menunda perubahan kapasitas.
        nxt = time.monotonic_ns()
        while not state["stop"]:
            for name, (ns, dev), rate in (("ul", UL, state["rate"]), ("dl", DL, a.dl_rate)):
                s = leaf_stats(stat_sh[ns], dev)
                if s:
                    ws.writerow([time.monotonic_ns(), name, rate] + list(s))
            nxt += 100_000_000
            time.sleep(max(0, (nxt - time.monotonic_ns()) / 1e9))

    th = threading.Thread(target=stats_loop, daemon=True)
    th.start()
    t0 = None
    t_wait_end = time.monotonic() + a.wait_t0_s
    while t0 is None:
        if os.path.exists(a.t0_file):
            t0 = json.load(open(a.t0_file))["t0_ns"]
        elif time.monotonic() > t_wait_end:
            print("t0.json tidak muncul; berhenti")
            break
        else:
            time.sleep(0.01)
    if t0 is not None:
        for trel, r in SCEN[a.scenario][1:]:
            tp = t0 + int(trel * 1e9)
            while time.monotonic_ns() < tp - 2_000_000:
                time.sleep(0.001)
            while time.monotonic_ns() < tp:
                pass  # spin singkat untuk presisi sub-milidetik
            tb = time.monotonic_ns()
            set_rate(ctl, r, a.burst)
            ta = time.monotonic_ns()
            state["rate"] = r
            we.writerow([trel, tp, tb, ta, r, "tc class change"])
            fe.flush()
        while time.monotonic_ns() < t0 + int(a.post_s * 1e9):
            time.sleep(0.05)
    state["stop"] = True
    th.join(timeout=1)
    for x in [ctl, *stat_sh.values()]:
        x.close()
    fs.close()
    fe.close()


if __name__ == "__main__":
    main()

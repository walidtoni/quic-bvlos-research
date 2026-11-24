#!/usr/bin/env python3
"""Pemeriksaan kesiapan sebelum kalibrasi, pilot, atau data utama. Tidak mengubah apa pun.

    python3 python/check_setup.py --config config/experiment_clab.toml           # PC, mode clab
    sudo -E ~/venv-ardupilot/bin/python3 python/check_setup.py                   # lab, mode hwil (Pi)

Setiap baris: OK / PERINGATAN / GAGAL. Kode keluar 1 bila ada GAGAL.
"""
import argparse
import glob
import hashlib
import importlib
import json
import os
import shutil
import subprocess
import sys

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
N = {"OK": 0, "PERINGATAN": 0, "GAGAL": 0}


def say(level, msg):
    N[level] += 1
    print(f"[{level:10s}] {msg}", flush=True)


def check(cond, msg, fail="GAGAL"):
    say("OK" if cond else fail, msg)
    return cond


def run(argv, timeout=15):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout + r.stderr).strip()
    except (FileNotFoundError, subprocess.TimeoutExpired) as e:
        return -1, str(e)


def sha256(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def count_ids(p):
    return sum(1 for ln in open(p) if ln.strip() and not ln.startswith("#")) if os.path.exists(p) else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config/experiment.toml")
    a = ap.parse_args()
    os.chdir(ROOT)
    c = tomllib.load(open(a.config, "rb"))
    mode, n, v = c["experiment"]["mode"], c["net"], c["video"]
    print(f"== {a.config} (mode {mode})")

    # ---------------------------------------------------------------- PC: Python dan biner
    for mod in ["pymavlink", "pandas", "numpy", "matplotlib", "gi"]:
        try:
            importlib.import_module(mod)
            say("OK", f"modul Python {mod}")
        except ImportError:
            say("GAGAL", f"modul Python {mod} tidak ada di {sys.executable} (pakai ~/venv-ardupilot/bin/python3)")
    for p in [c["paths"]["gcs_bin"], "certs/ca.pem", "certs/gcs.pem", "certs/gcs.key", "certs/bad-ca.pem"]:
        check(os.path.exists(p), f"berkas {p}")
    comp = c["paths"]["companion_bin"]
    if mode == "hwil":
        check(os.path.exists(comp), f"salinan biner Pi {comp} (untuk checksum manifest; dibuat scripts/build_on_pi.sh)",
              fail="PERINGATAN")
    else:
        check(os.path.exists(comp), f"biner companion {comp}")
    s = c["sitl"]
    ap_dir = os.path.normpath(os.path.join(ROOT, s["ardupilot_dir"]))
    check(os.path.exists(os.path.join(ap_dir, s["binary"])), f"ArduPlane SITL {os.path.join(ap_dir, s['binary'])}")
    for p in [s["mission"], s["extra_params"]]:
        check(os.path.exists(p), f"berkas {p}")
    k = count_ids(c["probe"]["ids_file"])
    check(k >= c["probe"]["n"], f"ID probe {c['probe']['ids_file']}: {k} (perlu ≥ {c['probe']['n']})")
    k = count_ids(c["stability"]["ids_file"])
    need = int(c["stability"]["duration_s"] * c["stability"]["probe_hz"])
    check(k >= need, f"ID probe stabilitas {c['stability']['ids_file']}: {k} (perlu ≥ {need})")
    if "local" in c["probe"]["ids_file"] and not s.get("stub", mode == "local"):
        say("GAGAL", "probe_ids_local.txt berasal dari sitl_stub dan tidak boleh dipakai pada SITL nyata")
    if v["mode"] == "encoder" and not v.get("testsrc"):
        clip = v["clip"]
        if check(os.path.exists(clip), f"klip {clip}"):
            ref = json.load(open("data/clip.json"))["sha256"] if os.path.exists("data/clip.json") else None
            check(ref is None or sha256(clip) == ref, "SHA-256 klip sama dengan data/clip.json")
    rr = c["rate"]["rtt_ref_ms"]
    check(rr > 0, f"rtt_ref_ms = {rr} (isi dengan calib/calib_rttref.py --write sebelum pilot B1b/B2)",
          fail="PERINGATAN")
    rc, out = run(["git", "-c", "safe.directory=*", "-C", ROOT, "status", "--porcelain", "--", "."])
    check(rc == 0 and not out, "kode testbed sudah dikomit (wajib saat data utama; boleh kotor saat pilot)",
          fail="PERINGATAN")
    du = shutil.disk_usage(ROOT)
    check(du.free > 5e9, f"ruang disk bebas {du.free / 1e9:.0f} GB (± 15 MB per run)")

    # ---------------------------------------------------------------- emulator
    if mode == "clab":
        sys.path.insert(0, os.path.join(ROOT, "emu"))
        import clab
        check(clab.healthy(), "topologi Containerlab lengkap (bila gagal: python3 emu/clab.py up)")
    elif mode == "hwil":
        if not check(os.geteuid() == 0, "berjalan sebagai root (sudo -E ...): ip netns exec memerlukan root"):
            print("   jalankan ulang dengan sudo; pemeriksaan namespace dan SSH root dilewati")
            return summary()
        rc, out = run(["ip", "netns", "list"])
        for ns in ["emu_edge", "emu_core", "gcs"]:
            check(ns in out, f"namespace {ns} (bila gagal: sudo emu/netns_setup.sh {n['pc_if']})")
        rc, out = run(["ip", "-br", "addr", "show", "dev", n["pc_if"]])
        check(rc == 0 and n["pc_local_ip"] in out and "UP" in out,
              f"NIC {n['pc_if']} UP dengan {n['pc_local_ip']} ({out or 'tidak ada'})")
        rc, out = run(["ip", "netns", "exec", "emu_edge", "tc", "qdisc", "show", "dev", "e2c"])
        check("htb" in out and "bfifo" in out, "qdisc uplink HTB + bfifo pada e2c")
        rc, out = run(["ip", "netns", "exec", "emu_core", "tc", "qdisc", "show", "dev", "c2g"])
        check("netem" in out, "netem uplink pada c2g")

        # ------------------------------------------------------------ Raspberry Pi lewat SSH (kunci root)
        ssh = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", n["pi_ssh"]]
        rc, out = run(ssh + ["true"])
        if not check(rc == 0, f"SSH tanpa kata sandi ke {n['pi_ssh']} sebagai root "
                     "(sudo ssh-copy-id; lihat panduan)"):
            return summary()
        d = n["pi_dir"]
        rc, out = run(ssh + [f"cd {d} && bin/companion --treatment B0 --max-duration-s 0 2>&1 | head -3"])
        check("GLIBC" not in out and "not found" not in out and "No such file" not in out,
              f"bin/companion berjalan di Pi ({out[:120] or 'tanpa keluaran'})")
        # Elemen GStreamer yang wajib ada bergantung pada [video].backend: Pi 5 tidak punya encoder
        # H.264 perangkat keras, jadi backend x264 (x264enc) yang dipakai di sana.
        enc_el = "v4l2h264enc" if v["backend"] == "v4l2" else "x264enc"
        for el in [enc_el, "h264parse", "decodebin"]:
            rc, out = run(ssh + [f"gst-inspect-1.0 {el} >/dev/null 2>&1 && echo ada || echo tidak"])
            check(out == "ada", f"GStreamer Pi: elemen {el} (backend {v['backend']})")
        if v["mode"] == "encoder" and os.path.exists(v["clip"]):
            rc, out = run(ssh + [f"sha256sum {d}/{v['clip']}"], timeout=60)
            check(out.split()[:1] == [sha256(v["clip"])], "klip di Pi identik dengan klip PC")
        rc, out = run(ssh + ["vcgencmd measure_temp; vcgencmd get_throttled"])
        check(rc == 0 and "temp=" in out, f"vcgencmd di Pi ({out.replace(chr(10), ', ')})")
        if "throttled=" in out:
            check(int(out.split("throttled=")[1].split()[0], 16) == 0,
                  "get_throttled = 0x0 (bit lain: catu daya/suhu bermasalah)", fail="PERINGATAN")
        # Nama antarmuka Ethernet bergantung model: eth0 (Pi 4) atau end0 (Pi 5) — periksa semuanya
        rc, out = run(ssh + ["ip -br addr; ip route get 10.20.0.2"])
        check(n["pi_test_ip"] in out and n["pi_local_ip"] in out and "via 10.30.0.1" in out,
              f"alamat Pi {n['pi_local_ip']} dan {n['pi_test_ip']}, rute 10.20.0.0/24 via 10.30.0.1")
        rc, out = run(["ip", "netns", "exec", "gcs", "ping", "-c", "3", "-i", "0.3", n["pi_test_ip"]])
        check(rc == 0, f"ping GCS (ns gcs) → Pi {n['pi_test_ip']} melalui emulator")
        rc, out = run(ssh + ["ping -c 3 -i 0.3 -I 10.30.0.2 10.20.0.2"])
        check(rc == 0, "ping Pi → GCS 10.20.0.2 melalui emulator")
        rc, out = run(ssh + ["cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor"])
        check(out == "performance", f"governor CPU Pi = {out} (performance)", fail="PERINGATAN")
    return summary()


def summary():
    print(f"== OK {N['OK']}, PERINGATAN {N['PERINGATAN']}, GAGAL {N['GAGAL']}")
    sys.exit(1 if N["GAGAL"] else 0)


if __name__ == "__main__":
    main()

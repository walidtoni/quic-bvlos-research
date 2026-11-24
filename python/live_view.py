#!/usr/bin/env python3
"""Tampilan langsung opsional untuk operator: peta wahana (MAVProxy) dan video yang diterima GCS.

    python3 python/live_view.py                 # peta + video, mengikuti run terbaru di semua runs*/
    python3 python/live_view.py --no-map        # hanya video
    python3 python/live_view.py runs_pilot      # hanya mengikuti folder tertentu

Jalankan di terminal terpisah sebagai pengguna biasa (tanpa sudo), sebelum atau selama `orchestrator.py`.
Tutup kapan saja dengan Ctrl-C; run tidak terpengaruh. Setiap run memulai SITL baru, sehingga jendela
peta dan video dibuka ulang otomatis untuk run berikutnya.

Yang TIDAK disentuh: decoder pengukuran, decoded.csv, dan port SITL yang dipakai run. Peta tersambung ke
SERIAL2 SITL (tcp:5763) yang tidak dipakai run; video dibaca dari received.h264 yang sedang ditulis
decoder ([video].save_received = true). Penampil memakai CPU PC, jadi untuk 40 run utama pakai secara
konsisten (selalu mati, atau selalu hidup) dan catat pilihan itu. Riwayat pemakaian: live_view_log.csv.
"""
import argparse
import csv
import glob
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
VENV_PY = os.path.expanduser("~/venv-ardupilot/bin/python3")


def latest_run(dirs):
    """Run terbaru = folder dengan sitl.log paling baru (sitl.log dibuat saat run dimulai)."""
    c = [p for d in dirs for p in glob.glob(os.path.join(ROOT, d, "*", "sitl.log")) if ".failed-" not in p]
    return os.path.dirname(max(c, key=os.path.getmtime)) if c else None


def port_open(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return True
    except OSError:
        return False


def log(event, run_dir):
    p = os.path.join(ROOT, "live_view_log.csv")
    new = not os.path.exists(p)
    with open(p, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["wall_time", "event", "run"])
        w.writerow([time.strftime("%Y-%m-%dT%H:%M:%S%z"), event, os.path.relpath(run_dir, ROOT)])
    print(f"{time.strftime('%H:%M:%S')} {event}: {os.path.relpath(run_dir, ROOT)}", flush=True)


def play(path, run_dir):
    """Putar received.h264 yang masih tumbuh. Berhenti setelah run selesai (manifest.json) dan berkas habis."""
    import gi
    gi.require_version("Gst", "1.0")
    from gi.repository import Gst
    Gst.init(None)
    name = os.path.basename(run_dir)
    pipe = Gst.parse_launch(
        "appsrc name=src is-live=true format=bytes caps=video/x-h264,stream-format=byte-stream "
        "! h264parse ! avdec_h264 ! videoconvert "
        f"! textoverlay text=\"{name} (diterima GCS)\" valignment=top halignment=left font-desc=\"Sans 18\" "
        "! autovideosink sync=false")
    src = pipe.get_by_name("src")
    pipe.set_state(Gst.State.PLAYING)
    bus = pipe.get_bus()
    with open(path, "rb") as f:
        idle = 0.0
        while True:
            data = f.read(65536)
            if data:
                idle = 0.0
                src.emit("push-buffer", Gst.Buffer.new_wrapped(data))
                continue
            if bus.timed_pop_filtered(0, Gst.MessageType.ERROR | Gst.MessageType.EOS):
                break  # jendela ditutup atau galat
            done = os.path.exists(os.path.join(run_dir, "manifest.json"))
            if done or idle > 120:
                break
            time.sleep(0.05)
            idle += 0.05
    src.emit("end-of-stream")
    time.sleep(1.0)
    pipe.set_state(Gst.State.NULL)


def stop(p):
    if p and p.poll() is None:
        p.terminate()
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dirs", nargs="*", help="folder run yang diikuti (default: semua runs* di root testbed)")
    ap.add_argument("--no-map", action="store_true")
    ap.add_argument("--no-video", action="store_true")
    ap.add_argument("--map-port", type=int, default=5763, help="SERIAL2 SITL (tidak dipakai run)")
    ap.add_argument("--play", nargs=2, metavar=("H264", "RUN_DIR"), help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.play:
        play(*a.play)
        return
    dirs = a.dirs or sorted(os.path.basename(p) for p in glob.glob(os.path.join(ROOT, "runs*")) if os.path.isdir(p))
    py = VENV_PY if os.path.exists(VENV_PY) else sys.executable
    mavproxy = shutil.which("mavproxy.py") or os.path.join(os.path.dirname(VENV_PY), "mavproxy.py")
    state_dir = tempfile.mkdtemp(prefix="live_view_")  # log MAVProxy (tlog) di luar folder run
    cur, pmap, pvid = None, None, None
    print(f"mengikuti {', '.join(dirs)} — Ctrl-C untuk keluar (run tidak terpengaruh)", flush=True)
    try:
        while True:
            d = latest_run(dirs)
            if d != cur:
                stop(pmap)
                stop(pvid)
                pmap = pvid = None
                cur = d
            if d and not os.path.exists(os.path.join(d, "manifest.json")):
                if not a.no_map and pmap is None and os.path.exists(os.path.join(d, "sitl_ready.json")) \
                        and port_open(a.map_port):
                    # --streamrate meminta data hanya di SERIAL2; sysid 254 agar tidak sama dengan adapter
                    pmap = subprocess.Popen([py, mavproxy, f"--master=tcp:127.0.0.1:{a.map_port}", "--map", "--console",
                                             "--source-system=254", "--streamrate=4", "--non-interactive"],
                                            cwd=state_dir, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    log("peta dibuka", d)
                h264 = os.path.join(d, "received.h264")
                if not a.no_video and pvid is None and os.path.exists(h264):
                    pvid = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--play", h264, d])
                    log("video dibuka", d)
            elif d and (pmap or pvid):
                time.sleep(2)  # biarkan frame terakhir tampil sebentar
                stop(pmap)
                pmap = None
                if pvid and pvid.poll() is not None:
                    pvid = None
                log("run selesai", d)
                cur = d  # tetap di run ini sampai run baru muncul
                while latest_run(dirs) == d:
                    time.sleep(1)
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        stop(pmap)
        stop(pvid)
        shutil.rmtree(state_dir, ignore_errors=True)


if __name__ == "__main__":
    main()

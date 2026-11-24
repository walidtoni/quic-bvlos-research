#!/usr/bin/env python3
"""Layanan encoder H.264 pada Raspberry Pi 4/5 (GStreamer + PyGObject).

Sumber: klip rekaman tetap yang diputar berulang (Batasan 1.3 butir 7),
didekode lalu dikodekan ulang secara waktu nyata (appsink sync=true).
Keluaran tiap access unit dikirim ke companion lewat Unix socket:

    b"AU" | key(u8) | len(u32) | pts_ns(u64, jam Pi) | data(H.264 Annex-B)

Companion mengirim baris "BITRATE <bps>\\n" untuk mengubah target (mekanisme A).

Backend:
  x264 : x264enc (perangkat lunak) — properti `bitrate` (kbit/s) dapat diubah saat berjalan.
  v4l2 : v4l2h264enc (perangkat keras Pi 4) — `extra-controls video_bitrate`;
         dukungan perubahan saat berjalan WAJIB diverifikasi (Tabel 3.4 "Encoder").
         Pi 5 tidak punya encoder H.264 perangkat keras, jadi di Pi 5 selalu pakai x264.
  Bila tidak didukung → gunakan profil/backend yang lolos kalibrasi dan
  bekukan sebelum data utama (Subbab 3.5).

Mode kalibrasi (tanpa companion):
  python3 encoder.py --selftest --clip clip.mp4 --out calib/enc --backend v4l2
"""
import argparse
import csv
import os
import socket
import struct
import sys
import threading
import time

import gi

gi.require_version("Gst", "1.0")
from gi.repository import GLib, Gst  # noqa: E402


def build_pipeline(a):
    caps = f"video/x-raw,format=I420,width={a.width},height={a.height},framerate={a.fps}/1"
    if a.backend == "x264":
        enc = (f"x264enc name=enc tune=zerolatency speed-preset=ultrafast bitrate={a.bitrate // 1000} "
               f"key-int-max={a.gop} bframes=0 b-adapt=false byte-stream=true threads={a.threads}")
        post = ""
    else:
        enc = (f'v4l2h264enc name=enc extra-controls="controls,video_bitrate={a.bitrate},video_bitrate_mode=1,'
               f'h264_i_frame_period={a.gop},repeat_sequence_header=1"')
        post = " ! video/x-h264,level=(string)4"
    # videotestsrc hanya untuk pengembangan; pola bergerak agar x264 benar-benar mencapai target bitrate
    src = f"filesrc location={a.clip} ! decodebin" if not a.testsrc else f"videotestsrc is-live=true {a.testsrc_props}"
    return (f"{src} ! videoconvert ! videoscale ! videorate ! {caps} ! {enc}{post} ! "
            f"h264parse config-interval=-1 ! video/x-h264,stream-format=byte-stream,alignment=au ! "
            f"appsink name=sink emit-signals=true sync=true max-buffers=8 drop=false")


class Service:
    def __init__(self, a):
        self.a = a
        Gst.init(None)
        self.pipe = Gst.parse_launch(build_pipeline(a))
        self.enc = self.pipe.get_by_name("enc")
        self.sink = self.pipe.get_by_name("sink")
        self.sink.connect("new-sample", self.on_sample)
        bus = self.pipe.get_bus()
        bus.add_signal_watch()
        bus.connect("message", self.on_msg)
        self.loop = GLib.MainLoop()
        self.sock = None
        self.lock = threading.Lock()
        self.target = a.bitrate
        os.makedirs(a.out, exist_ok=True)
        self.f_frames = open(os.path.join(a.out, "encoder_frames.csv"), "w", newline="")
        self.w_frames = csv.writer(self.f_frames)
        self.w_frames.writerow(["t_ns", "bytes", "key", "target_bps"])
        self.f_ctl = open(os.path.join(a.out, "encoder_control.csv"), "w", newline="")
        self.w_ctl = csv.writer(self.f_ctl)
        self.w_ctl.writerow(["t_ns", "target_bps", "applied"])

    # -------------------------------------------------- kontrol bitrate
    def set_bitrate(self, bps):
        bps = int(bps)
        ok = True
        try:
            if self.a.backend == "x264":
                self.enc.set_property("bitrate", max(1, bps // 1000))
            else:
                st = Gst.Structure.new_from_string(f"controls,video_bitrate={bps}")
                self.enc.set_property("extra-controls", st)
        except Exception as e:  # noqa: BLE001
            ok = False
            print(f"gagal ubah bitrate: {e}", file=sys.stderr)
        self.target = bps
        self.w_ctl.writerow([time.monotonic_ns(), bps, int(ok)])
        return False

    # -------------------------------------------------- keluaran
    def on_sample(self, sink):
        s = sink.emit("pull-sample")
        buf = s.get_buffer()
        ok, info = buf.map(Gst.MapFlags.READ)
        if not ok:
            return Gst.FlowReturn.OK
        data = bytes(info.data)
        buf.unmap(info)
        key = not buf.has_flags(Gst.BufferFlags.DELTA_UNIT)
        t = time.monotonic_ns()
        self.w_frames.writerow([t, len(data), int(key), self.target])
        if self.sock:
            try:
                self.sock.sendall(b"AU" + struct.pack("<BIQ", int(key), len(data), t) + data)
            except OSError:
                self.sock = None
                GLib.idle_add(self.loop.quit)
        return Gst.FlowReturn.OK

    def on_msg(self, bus, m):
        if m.type == Gst.MessageType.EOS:  # putar ulang klip
            self.pipe.seek_simple(Gst.Format.TIME, Gst.SeekFlags.FLUSH | Gst.SeekFlags.KEY_UNIT, 0)
        elif m.type == Gst.MessageType.ERROR:
            err, dbg = m.parse_error()
            print(f"GStreamer error: {err} {dbg}", file=sys.stderr)
            self.loop.quit()

    def control_reader(self):
        f = self.sock.makefile("rb")
        for line in f:
            p = line.decode().split()
            if len(p) == 2 and p[0] == "BITRATE":
                GLib.idle_add(self.set_bitrate, int(p[1]))
        GLib.idle_add(self.loop.quit)

    def run_service(self):
        t_end = time.time() + 60
        while True:
            try:
                s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                s.connect(self.a.sock)
                break
            except OSError:
                if time.time() > t_end:
                    raise
                time.sleep(0.2)
        self.sock = s
        threading.Thread(target=self.control_reader, daemon=True).start()
        self.pipe.set_state(Gst.State.PLAYING)
        GLib.timeout_add(int(self.a.duration_s * 1000), self.loop.quit)
        self.loop.run()
        self.pipe.set_state(Gst.State.NULL)

    def run_selftest(self):
        """Tabel 3.4: keluaran 0,5–2,5 Mbit/s, fps ≥ 99% sumber, respons perubahan."""
        steps = [float(x) * 1e6 for x in self.a.selftest_steps.split(",")]
        self.pipe.set_state(Gst.State.PLAYING)
        t = 1000
        for b in steps:
            GLib.timeout_add(t, self.set_bitrate, b)
            t += int(self.a.selftest_step_s * 1000)
        GLib.timeout_add(t, self.loop.quit)
        self.loop.run()
        self.pipe.set_state(Gst.State.NULL)

    def close(self):
        self.f_frames.close()
        self.f_ctl.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sock", default="/run/tb/enc.sock")
    ap.add_argument("--clip", default="data/clip.mp4")
    ap.add_argument("--testsrc", action="store_true", help="videotestsrc (hanya uji pipa)")
    ap.add_argument("--testsrc-props", default="pattern=smpte horizontal-speed=8")
    ap.add_argument("--backend", choices=["x264", "v4l2"], default="v4l2")
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=720)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--gop", type=int, default=30)
    ap.add_argument("--bitrate", type=int, default=2_500_000)
    ap.add_argument("--threads", type=int, default=3)
    ap.add_argument("--duration-s", type=float, default=200)
    ap.add_argument("--out", default=".")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--selftest-steps", default="2.5,0.5,1.0,1.5,2.0,2.5,0.6,2.5")
    ap.add_argument("--selftest-step-s", type=float, default=30)
    a = ap.parse_args()
    svc = Service(a)
    try:
        svc.run_selftest() if a.selftest else svc.run_service()
    finally:
        svc.close()


if __name__ == "__main__":
    main()

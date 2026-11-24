#!/usr/bin/env python3
"""Decoder video di PC (namespace gcs). Menghitung frame UNIK yang benar-benar
terdekode (Persamaan 3.8): frame rusak tidak dikeluarkan (`output-corrupt=false`),
pengulangan frame terakhir tidak dihitung.

Masukan dari gcs (Unix socket, gcs = client):
    frame_id(u32) | key(u8) | len(u32) | t_complete_ns(u64, jam PC) | data
Keluaran: decoded.csv (frame_id, t_complete_ns, t_decode_ns)
Opsional --save-h264: received.h264 (bitstream yang diterima GCS apa adanya, tanpa kode ulang) dan
received_index.csv (frame_id, key, offset, len, t_complete_ns) — dokumentasi visual, bukan metrik.
Ubah ke MP4 dengan python3 python/render_received.py <run_dir>.

    python3 decoder.py --sock /run/tb/dec.sock --out runs/x --fps 30
"""
import argparse
import csv
import os
import socket
import struct
import threading
import time

import gi

gi.require_version("Gst", "1.0")
from gi.repository import GLib, Gst  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sock", default="/run/tb/dec.sock")
    ap.add_argument("--out", required=True)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--duration-s", type=float, default=200)
    ap.add_argument("--save-h264", action="store_true")
    a = ap.parse_args()
    Gst.init(None)
    period = Gst.SECOND // a.fps
    pipe = Gst.parse_launch(
        "appsrc name=src is-live=true format=time do-timestamp=false "
        "caps=video/x-h264,stream-format=byte-stream,alignment=au ! h264parse ! "
        "avdec_h264 output-corrupt=false ! appsink name=sink emit-signals=true sync=false")
    src, sink = pipe.get_by_name("src"), pipe.get_by_name("sink")
    os.makedirs(a.out, exist_ok=True)
    f = open(os.path.join(a.out, "decoded.csv"), "w", newline="")
    w = csv.writer(f)
    w.writerow(["frame_id", "t_complete_ns", "t_decode_ns"])
    tcomp = {}
    raw = idx = None
    if a.save_h264:
        raw = open(os.path.join(a.out, "received.h264"), "wb")
        idxf = open(os.path.join(a.out, "received_index.csv"), "w", newline="")
        idx = csv.writer(idxf)
        idx.writerow(["frame_id", "key", "offset", "len", "t_complete_ns"])
    seen = set()

    def on_sample(s):
        b = s.emit("pull-sample").get_buffer()
        fid = int(b.pts // period)
        if fid not in seen:  # hanya frame unik
            seen.add(fid)
            w.writerow([fid, tcomp.pop(fid, ""), time.monotonic_ns()])
        return Gst.FlowReturn.OK

    sink.connect("new-sample", on_sample)
    pipe.set_state(Gst.State.PLAYING)

    try:
        os.unlink(a.sock)
    except FileNotFoundError:
        pass
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(a.sock)
    srv.listen(1)
    loop = GLib.MainLoop()

    def reader():
        c, _ = srv.accept()
        rf = c.makefile("rb")
        while True:
            h = rf.read(17)
            if len(h) < 17:
                break
            fid, key, n, tc = struct.unpack("<IBIQ", h)
            data = rf.read(n)
            if raw:
                idx.writerow([fid, key, raw.tell(), n, tc])
                raw.write(data)
            buf = Gst.Buffer.new_wrapped(data)
            buf.pts = fid * period
            buf.dts = buf.pts
            buf.duration = period
            if not key:
                buf.set_flags(Gst.BufferFlags.DELTA_UNIT)
            tcomp[fid] = tc
            src.emit("push-buffer", buf)
        src.emit("end-of-stream")
        time.sleep(0.5)
        GLib.idle_add(loop.quit)

    threading.Thread(target=reader, daemon=True).start()
    GLib.timeout_add(int(a.duration_s * 1000), loop.quit)
    loop.run()
    pipe.set_state(Gst.State.NULL)
    f.close()
    if raw:
        raw.close()
        idxf.close()


if __name__ == "__main__":
    main()

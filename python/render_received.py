#!/usr/bin/env python3
"""Ubah video yang diterima GCS (received.h264 + received_index.csv dari decoder.py --save-h264)
menjadi MP4 tanpa kode ulang, untuk dokumentasi visual (bukan metrik).

    python3 python/render_received.py runs_clab/b1-B2-M2 [--lo -10 --hi 62] [--timing arrival|source]

--timing arrival (default): PTS = waktu frame lengkap di GCS, sehingga jeda/freeze terlihat seperti yang
dialami operator. --timing source: PTS = frame_id / fps (urutan konten, jeda tidak terlihat).
--lo/--hi: jendela relatif t0 (s), memakai waktu lengkap di GCS. Keluaran: <run_dir>/received_<timing>.mp4
"""
import argparse
import csv
import json
import os

import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("--lo", type=float, default=-10.0)
    ap.add_argument("--hi", type=float, default=62.0)
    ap.add_argument("--timing", choices=["arrival", "source"], default="arrival")
    ap.add_argument("--fps", type=int, default=30)
    a = ap.parse_args()
    d = a.run_dir
    t0 = json.load(open(os.path.join(d, "t0.json")))["t0_ns"]
    rows = [r for r in csv.DictReader(open(os.path.join(d, "received_index.csv")))
            if r["t_complete_ns"] and a.lo <= (int(r["t_complete_ns"]) - t0) / 1e9 < a.hi]
    while rows and rows[0]["key"] != "1":  # decoder perlu mulai dari IDR
        rows.pop(0)
    if not rows:
        raise SystemExit("tidak ada frame (IDR) dalam jendela")
    Gst.init(None)
    out = os.path.join(d, f"received_{a.timing}.mp4")
    pipe = Gst.parse_launch(
        "appsrc name=src format=time caps=video/x-h264,stream-format=byte-stream,alignment=au "
        f"! h264parse ! mp4mux ! filesink location={out}")
    src = pipe.get_by_name("src")
    pipe.set_state(Gst.State.PLAYING)
    period = Gst.SECOND // a.fps
    base_t, base_f, last = int(rows[0]["t_complete_ns"]), int(rows[0]["frame_id"]), -1
    with open(os.path.join(d, "received.h264"), "rb") as raw:
        for r in rows:
            raw.seek(int(r["offset"]))
            buf = Gst.Buffer.new_wrapped(raw.read(int(r["len"])))
            pts = (int(r["t_complete_ns"]) - base_t if a.timing == "arrival"
                   else (int(r["frame_id"]) - base_f) * period)
            pts = max(pts, last + 1)  # PTS harus naik
            buf.pts = buf.dts = last = pts
            if r["key"] != "1":
                buf.set_flags(Gst.BufferFlags.DELTA_UNIT)
            src.emit("push-buffer", buf)
    src.emit("end-of-stream")
    msg = pipe.get_bus().timed_pop_filtered(30 * Gst.SECOND, Gst.MessageType.EOS | Gst.MessageType.ERROR)
    pipe.set_state(Gst.State.NULL)
    if msg and msg.type == Gst.MessageType.ERROR:
        raise SystemExit(f"gagal: {msg.parse_error()}")
    print(f"{out}: {len(rows)} frame, jendela {a.lo}–{a.hi} s relatif t0 ({a.timing})")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Adapter timestamp + MAVLink lokal (PC, namespace root, TANPA tc).

Fungsi (Subbab 3.2.2–3.2.3):
1. Terhubung ke ArduPlane SITL (TCP, mis. SERIAL1 = tcp:127.0.0.1:5762) dan
   meminta GLOBAL_POSITION_INT 4 Hz (MAV_CMD_SET_MESSAGE_INTERVAL).
2. Setiap GLOBAL_POSITION_INT diberi nomor sampel dan cap ingress
   CLOCK_MONOTONIC PC, lalu dikirim ke companion Pi sebagai local frame TEL.
3. Perintah probe dari companion (local frame CMD) didaftarkan dulu
   (run_hash, command_id, endpoint) → transaction_id, BARU diteruskan ke SITL.
4. COMMAND_ACK dari SITL dipasangkan kembali dengan transaction_id dan
   dikirim ke companion (local frame ACK). ACK tanpa pasangan atau endpoint
   salah dicatat sebagai anomali dan tidak dipasangkan ke transaksi baru.

Keluaran: adapter_tel.csv, adapter_cmd.csv, adapter_anomalies.csv

    python3 adapter.py --sitl tcp:127.0.0.1:5762 --bind 10.10.0.1:14601 \
        --companion 10.10.0.2:14600 --run-id blk1-B2-M2 --out runs/blk1-B2-M2
"""
import argparse
import csv
import os
import selectors
import socket
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tb import localframe as lf  # noqa: E402
from tb import mavlite as mv  # noqa: E402
from tb.clock import graceful_signals, mono_ns  # noqa: E402


def connect_sitl(spec: str, timeout_s: float) -> socket.socket:
    assert spec.startswith("tcp:"), "format --sitl tcp:HOST:PORT"
    host, port = spec[4:].rsplit(":", 1)
    t_end = time.time() + timeout_s
    while True:
        try:
            s = socket.create_connection((host, int(port)), timeout=2)
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            s.setblocking(False)
            return s
        except OSError:
            if time.time() > t_end:
                raise
            time.sleep(0.5)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sitl", default="tcp:127.0.0.1:5762")
    ap.add_argument("--bind", default="0.0.0.0:14601")
    ap.add_argument("--companion", required=True, help="alamat UDP companion, mis. 10.10.0.2:14600")
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--gpi-hz", type=float, default=4.0)
    ap.add_argument("--sysid", type=int, default=255, help="sysid GCS (target ACK yang sah)")
    ap.add_argument("--vehicle-sysid", type=int, default=1)
    ap.add_argument("--duration-s", type=float, default=600)
    ap.add_argument("--stop-file", default="")
    a = ap.parse_args()
    graceful_signals()

    os.makedirs(a.out, exist_ok=True)
    rh = lf.run_hash(a.run_id)
    bh, bp = a.bind.rsplit(":", 1)
    ch, cp = a.companion.rsplit(":", 1)
    comp_addr = (ch, int(cp))
    usock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    usock.bind((bh, int(bp)))
    usock.setblocking(False)
    tsock = connect_sitl(a.sitl, 60)

    # Minta GLOBAL_POSITION_INT pada laju tetap (interval dalam mikrodetik).
    seq = 0
    req = mv.pack(seq, a.sysid, 191, mv.MSG_COMMAND_LONG,
                  mv.command_long(mv.MAV_CMD_SET_MESSAGE_INTERVAL, a.vehicle_sysid, 1,
                                  (float(mv.MSG_GPI), 1e6 / a.gpi_hz, 0, 0, 0, 0, 0)))
    tsock.sendall(req)

    ftel = open(os.path.join(a.out, "adapter_tel.csv"), "w", newline="")
    wtel = csv.writer(ftel)
    wtel.writerow(["sample_no", "ingress_ns", "time_boot_ms"])
    fcmd = open(os.path.join(a.out, "adapter_cmd.csv"), "w", newline="")
    wcmd = csv.writer(fcmd)
    wcmd.writerow(["event", "txid", "command_id", "t_ns", "result", "note"])
    fan = open(os.path.join(a.out, "adapter_anomalies.csv"), "w", newline="")
    wan = csv.writer(fan)
    wan.writerow(["t_ns", "kind", "detail"])

    parser = mv.Parser()
    pending = {}  # (run_hash, command_id) -> txid
    sample_no = 0
    sel = selectors.DefaultSelector()
    sel.register(tsock, selectors.EVENT_READ, "sitl")
    sel.register(usock, selectors.EVENT_READ, "udp")
    t_end = time.time() + a.duration_s
    n_tel = n_cmd = n_ack = 0

    try:
        while time.time() < t_end:
            if a.stop_file and os.path.exists(a.stop_file):
                break
            for key, _ in sel.select(timeout=0.05):
                if key.data == "sitl":
                    try:
                        data = tsock.recv(65536)
                    except BlockingIOError:
                        continue
                    if not data:
                        wan.writerow([mono_ns(), "sitl_closed", ""])
                        t_end = 0
                        break
                    now = mono_ns()  # cap ingress diambil sekali per pembacaan socket
                    for f in parser.feed(data):
                        if f.msgid == mv.MSG_GPI and f.sysid == a.vehicle_sysid:
                            sample_no += 1
                            tb = int.from_bytes(f.payload[0:4], "little")
                            usock.sendto(lf.enc_tel(sample_no, now, f.raw), comp_addr)
                            wtel.writerow([sample_no, now, tb])
                            n_tel += 1
                        elif f.msgid == mv.MSG_COMMAND_ACK:
                            ack = f.ack()
                            if ack["command"] == mv.MAV_CMD_SET_MESSAGE_INTERVAL:
                                wcmd.writerow(["setup_ack", "", ack["command"], now, ack["result"], "SET_MESSAGE_INTERVAL"])
                                continue
                            ok_ep = f.sysid == a.vehicle_sysid and ack["target_system"] in (0, a.sysid)
                            txid = pending.get((rh, ack["command"]))
                            if txid is None or not ok_ep:
                                wan.writerow([now, "ack_unmatched" if txid is None else "ack_wrong_endpoint",
                                              f"cmd={ack['command']} res={ack['result']} sys={f.sysid} tgt={ack['target_system']}"])
                                continue
                            usock.sendto(lf.enc_ack(txid, ack["command"], ack["result"], now, f.raw), comp_addr)
                            wcmd.writerow(["ack", txid, ack["command"], now, ack["result"], ""])
                            n_ack += 1
                else:
                    while True:
                        try:
                            data, _src = usock.recvfrom(65536)
                        except BlockingIOError:
                            break
                        now = mono_ns()
                        d = lf.decode(data)
                        if d is None:
                            wan.writerow([now, "bad_local_frame", len(data)])
                            continue
                        t, v = d
                        if t == lf.CMD:
                            key2 = (v["run_hash"], v["command_id"])
                            if v["run_hash"] != rh:
                                wan.writerow([now, "cmd_other_run", v["txid"]])
                                continue
                            if key2 in pending and pending[key2] != v["txid"]:
                                wan.writerow([now, "command_id_reused", v["command_id"]])
                                continue
                            pending[key2] = v["txid"]  # daftar DULU, baru teruskan
                            tsock.sendall(v["mav"])
                            wcmd.writerow(["cmd", v["txid"], v["command_id"], now, "", ""])
                            n_cmd += 1
                        elif t == lf.HB:
                            tsock.sendall(v["mav"])
    finally:
        for f in (ftel, fcmd, fan):
            f.close()
    print(f"adapter selesai: tel={n_tel} cmd={n_cmd} ack={n_ack} crc_err={parser.crc_errors}", file=sys.stderr)


if __name__ == "__main__":
    main()

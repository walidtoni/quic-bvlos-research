#!/usr/bin/env python3
"""Emulator bottleneck ruang-pengguna untuk PENGEMBANGAN tanpa hak root/tc.

BUKAN pengganti `tc` pada data utama (Subbab 3.5 mewajibkan HTB + bfifo +
netem). Dipakai untuk: uji fungsional di laptop, latihan pipeline analisis,
dan pembuktian bahwa B0/B1a/B1b/B2 berperilaku berbeda sebelum masuk lab.

Model per arah: antrean FIFO terbatas byte → server laju C(t) → tunda tetap.
Paket yang tidak muat di antrean dibuang (setara bfifo penuh).

    python3 emu/udp_emu.py --listen 127.0.0.1:4500 --upstream 127.0.0.1:4433 \
        --scenario M2 --t0-file runs/x/t0.json --out runs/x
"""
import argparse
import collections
import csv
import heapq
import json
import os
import selectors
import socket
import time

SCEN = {"M1": [(0.0, 5e6)], "M2": [(0.0, 5e6), (10.0, 1.2e6), (40.0, 5e6)]}


class Dir:
    def __init__(self, name, rate, delay_s, limit):
        self.name, self.rate, self.delay, self.limit = name, rate, delay_s, limit
        self.q = collections.deque()
        self.backlog = 0
        self.busy_until = 0.0
        self.in_service = None
        self.drops = self.sent_b = self.sent_p = 0

    def enqueue(self, pkt, dst):
        if self.backlog + len(pkt) > self.limit:
            self.drops += 1
            return
        self.q.append((pkt, dst))
        self.backlog += len(pkt)

    def step(self, now, deliver_heap, seqc):
        # selesaikan layanan yang sedang berjalan
        if self.in_service and now >= self.busy_until:
            pkt, dst = self.in_service
            self.in_service = None
            self.backlog -= len(pkt)
            self.sent_b += len(pkt)
            self.sent_p += 1
            heapq.heappush(deliver_heap, (self.busy_until + self.delay, next(seqc), pkt, dst))
        if not self.in_service and self.q:
            pkt, dst = self.q.popleft()
            start = max(now, self.busy_until)
            self.busy_until = start + len(pkt) * 8 / self.rate
            self.in_service = (pkt, dst)

    def next_event(self):
        return self.busy_until if self.in_service else None


def main():
    import signal, sys as _sys
    signal.signal(signal.SIGINT, lambda *_: _sys.exit(0))
    signal.signal(signal.SIGTERM, lambda *_: _sys.exit(0))
    ap = argparse.ArgumentParser()
    ap.add_argument("--listen", default="127.0.0.1:4500")
    ap.add_argument("--upstream", default="127.0.0.1:4433")
    ap.add_argument("--scenario", default="M1", choices=list(SCEN))
    ap.add_argument("--dl-rate", type=float, default=10e6)
    ap.add_argument("--ul-delay-ms", type=float, default=50)
    ap.add_argument("--dl-delay-ms", type=float, default=15)
    ap.add_argument("--ul-limit-bytes", type=int, default=256000)
    ap.add_argument("--dl-limit-bytes", type=int, default=256000)
    ap.add_argument("--t0-file", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--duration-s", type=float, default=200)
    a = ap.parse_args()

    lh, lp = a.listen.rsplit(":", 1)
    uh, up = a.upstream.rsplit(":", 1)
    down_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)  # sisi UAV
    down_sock.bind((lh, int(lp)))
    up_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)  # sisi GCS
    up_sock.bind((lh, 0))
    for s in (down_sock, up_sock):
        s.setblocking(False)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 << 20)
    gcs_addr = (uh, int(up))
    uav_addr = None
    sched = SCEN[a.scenario]
    ul = Dir("ul", sched[0][1], a.ul_delay_ms / 1e3, a.ul_limit_bytes)
    dl = Dir("dl", a.dl_rate, a.dl_delay_ms / 1e3, a.dl_limit_bytes)
    heap = []
    seqc = iter(range(1 << 62))
    sel = selectors.DefaultSelector()
    sel.register(down_sock, selectors.EVENT_READ, "down")
    sel.register(up_sock, selectors.EVENT_READ, "up")
    os.makedirs(a.out, exist_ok=True)
    fs = open(os.path.join(a.out, "tc_stats.csv"), "w", newline="")
    ws = csv.writer(fs)
    ws.writerow(["t_ns", "dir", "rate_bps", "backlog_bytes", "backlog_pkts", "drops", "sent_bytes", "sent_pkts"])
    fe = open(os.path.join(a.out, "capacity_events.csv"), "w", newline="")
    we = csv.writer(fe)
    we.writerow(["t_rel_s", "t_planned_ns", "t_before_ns", "t_after_ns", "rate_bps", "tool"])
    t0 = None
    pending_changes = []
    next_stat = time.monotonic()
    t_end = time.monotonic() + a.duration_s
    try:
        while time.monotonic() < t_end:
            now = time.monotonic()
            if t0 is None and os.path.exists(a.t0_file):
                t0 = json.load(open(a.t0_file))["t0_ns"] / 1e9
                pending_changes = [(t0 + t, r, t) for t, r in sched[1:]]
            cands = [x for x in (ul.next_event(), dl.next_event()) if x] + ([heap[0][0]] if heap else [])
            if pending_changes:
                cands.append(pending_changes[0][0])
            tmo = max(0.0, min([0.005] + [c - now for c in cands]))
            for key, _ in sel.select(timeout=tmo):
                sock = key.fileobj
                while True:
                    try:
                        pkt, src = sock.recvfrom(65535)
                    except BlockingIOError:
                        break
                    if key.data == "down":
                        uav_addr = src
                        ul.enqueue(pkt, ("up", gcs_addr))
                    elif uav_addr:
                        dl.enqueue(pkt, ("down", uav_addr))
            now = time.monotonic()
            while pending_changes and now >= pending_changes[0][0]:
                tp, r, trel = pending_changes.pop(0)
                tb = time.monotonic_ns()
                ul.rate = r  # antrean TIDAK di-reset
                we.writerow([trel, int(tp * 1e9), tb, time.monotonic_ns(), r, "udp_emu"])
            for d in (ul, dl):
                d.step(now, heap, seqc)
                d.step(now, heap, seqc)
            while heap and heap[0][0] <= now:
                _, _, pkt, (side, dst) = heapq.heappop(heap)
                try:
                    (up_sock if side == "up" else down_sock).sendto(pkt, dst)
                except OSError:
                    pass
            if now >= next_stat:
                next_stat += 0.1
                tn = time.monotonic_ns()
                for d in (ul, dl):
                    ws.writerow([tn, d.name, d.rate, d.backlog, len(d.q) + (1 if d.in_service else 0), d.drops, d.sent_b, d.sent_p])
    finally:
        fs.close()
        fe.close()


if __name__ == "__main__":
    main()

#!/usr/bin/env bash
# Uji mandiri jalur tc backend netns (root, tanpa Pi, tanpa SITL/GCS):
#   1) netns_setup.sh membangun emu_edge/emu_core/gcs + qdisc
#   2) t0.json palsu = sekarang + 3 s (pengganti GCS)
#   3) tc_scheduler.py --backend netns --scenario M2 --reset (perubahan pada t0+10 dan t0+40 s)
#   4) ping uplink lewat emulator selama uji agar counter qdisc bergerak
#   5) memeriksa: transisi ≤ 20 ms, kapasitas kembali 5 Mbit/s, statistik ±100 ms, antrean tidak di-reset
#
#   sudo emu/test_netns_scheduler.sh enp1s0        (± 50 s)
# Antarmuka hanya dipakai sebagai induk macvlan; kabel ke Pi tidak diperlukan untuk uji ini.
set -euo pipefail
cd "$(dirname "$0")/.."
PC_IF=${1:?antarmuka Ethernet PC, mis. enp1s0}
OUT=${OUT:-/tmp/tb-netns-test}
rm -rf "$OUT"; mkdir -p "$OUT"

echo "== 1) topologi"
emu/netns_setup.sh "$PC_IF" > "$OUT/netns_setup.log"
# Pengganti Pi: alamat uji di ns emu_edge sendiri tidak melewati e2c, jadi lalu lintas uji
# dibangkitkan dari gcs (downlink c2e) dan dari emu_edge ke gcs (uplink e2c).

echo "== 2) t0 palsu (sekarang + 3 s)"
python3 -c 'import json,sys,time; json.dump({"t0_ns": time.monotonic_ns() + 3_000_000_000}, open(sys.argv[1], "w"))' "$OUT/t0.json"

echo "== 3) penjadwal M2 (± 47 s)"
ip netns exec emu_edge ping -q -i 0.2 -c 230 -I 10.40.0.1 10.20.0.2 > "$OUT/ping_ul.txt" 2>&1 &
python3 emu/tc_scheduler.py --backend netns --scenario M2 --t0-file "$OUT/t0.json" --out "$OUT" --reset --post-s 44 --wait-t0-s 10
wait || true

echo "== 4) pemeriksaan"
python3 - "$OUT" <<'EOF'
import csv, json, os, subprocess, sys
d = sys.argv[1]
t0 = json.load(open(os.path.join(d, "t0.json")))["t0_ns"]
ok = True
ev = list(csv.DictReader(open(os.path.join(d, "capacity_events.csv"))))
for e in ev:
    late = (int(e["t_after_ns"]) - int(e["t_planned_ns"])) / 1e6
    cmd = (int(e["t_after_ns"]) - int(e["t_before_ns"])) / 1e6
    good = late <= 20
    ok &= good
    print(f"transisi t={e['t_rel_s']} s → {int(e['rate_bps'])/1e6} Mbit/s: {late:.2f} ms setelah jadwal "
          f"(perintah {cmd:.2f} ms) {'LULUS' if good else 'GAGAL'}")
if len(ev) != 2:
    ok = False
    print(f"GAGAL: {len(ev)} transisi, harus 2")
st = [r for r in csv.DictReader(open(os.path.join(d, "tc_stats.csv"))) if r["dir"] == "ul"]
iv = sorted((int(b["t_ns"]) - int(a["t_ns"])) / 1e6 for a, b in zip(st, st[1:]))
med, p95 = iv[len(iv) // 2], iv[int(0.95 * (len(iv) - 1))]
good = 90 <= med <= 110
ok &= good
print(f"statistik uplink: {len(st)} sampel, interval median {med:.1f} ms, P95 {p95:.1f} ms {'LULUS' if good else 'GAGAL'}")
sent = [int(r["sent_pkts"]) for r in st]
good = sent[-1] > 0 and all(b >= a for a, b in zip(sent, sent[1:]))
ok &= good
print(f"counter paket bfifo naik monoton (antrean tidak di-reset saat transisi): {sent[0]} → {sent[-1]} "
      f"{'LULUS' if good else 'GAGAL'}")
cls = subprocess.run(["ip", "netns", "exec", "emu_edge", "tc", "class", "show", "dev", "e2c"],
                     capture_output=True, text=True).stdout.strip()
good = "rate 5Mbit" in cls
ok &= good
print(f"kelas akhir: {cls} {'LULUS' if good else 'GAGAL'}")
print("HASIL:", "SEMUA LULUS" if ok else "ADA YANG GAGAL")
sys.exit(0 if ok else 1)
EOF
echo "berkas: $OUT ; hapus topologi: sudo emu/netns_teardown.sh"

#!/usr/bin/env bash
# Kalibrasi emulator (Tabel 3.4): kapasitas tc, delay tetap, batas bfifo, tunda penuh.
# Jalankan di PC (root) setelah emu/netns_setup.sh; Pi harus dapat diakses lewat SSH.
#   EMU=clab calib/calib_tc.sh   → pengembangan tanpa root/Pi: container emu/clab.py (uav = pengganti Pi),
#                                  hasil ke calib/out_tc_clab (BUKAN kalibrasi lab).
# Hasil: calib/out_tc/*.json|txt  → ringkas dengan calib/summarize_tc.py [direktori]
set -euo pipefail
cd "$(dirname "$0")/.."
EMU=${EMU:-netns}
PI=${PI:-haydar@10.10.0.2}
if [ "$EMU" = clab ]; then
  OUT=${OUT:-calib/out_tc_clab}
  G="docker exec clab-bvlos-gcs"; E="docker exec clab-bvlos-edge"; C="docker exec clab-bvlos-core"
  pix() { docker exec clab-bvlos-uav sh -c "$1"; }
else
  OUT=${OUT:-calib/out_tc}
  G="ip netns exec gcs"; E="ip netns exec emu_edge"; C="ip netns exec emu_core"
  pix() { ssh "$PI" "$1"; }
fi
mkdir -p $OUT
setrate() { $E tc class change dev e2c parent 1: classid 1:10 htb rate ${1}bit ceil ${1}bit burst 1600 cburst 1600; }
# Server persisten: menghindari balapan bind pada server one-off (-1 -D) antar uji berurutan.
stop_servers() { $G pkill -x iperf3 >/dev/null 2>&1 || true; pix "pkill -x iperf3" >/dev/null 2>&1 || true; }
start_g_server() { $G pkill -x iperf3 >/dev/null 2>&1 || true; sleep 0.5; $G iperf3 -s -D >/dev/null 2>&1; sleep 1; }
start_pi_server() { pix "pkill -x iperf3" >/dev/null 2>&1 || true; sleep 0.5; pix "iperf3 -s -D" >/dev/null 2>&1; sleep 1; }
trap stop_servers EXIT
start_g_server

echo "== 1) Kapasitas uplink (UDP 120% target, 30 s × 3)"
for R in 5000000 1200000; do
  setrate $R
  for k in 1 2 3; do
    pix "iperf3 -c 10.20.0.2 -u -b $((R*12/10)) -t 30 -l 1200 -J" > $OUT/ul_${R}_$k.json
    $E tc -s -j qdisc show dev e2c > $OUT/ul_${R}_${k}_qdisc.json
    sleep 0.5
  done
done
setrate 5000000
echo "== 2) Kapasitas downlink 10 Mbit/s"
start_pi_server
for k in 1 2 3; do
  $G iperf3 -c 10.30.0.2 -u -b 12000000 -t 30 -l 1200 -J > $OUT/dl_$k.json
  sleep 0.5
done
echo "== 3) Delay tetap: ping 100× tanpa beban (dengan dan tanpa netem)"
pix "ping -c 100 -i 0.2 -I 10.30.0.2 10.20.0.2" > $OUT/ping_with_delay.txt
$E tc qdisc change dev mv0 root handle 1: netem delay 0ms limit 100000
$C tc qdisc change dev c2g root handle 1: netem delay 0ms limit 100000
pix "ping -c 100 -i 0.2 -I 10.30.0.2 10.20.0.2" > $OUT/ping_no_delay.txt
$E tc qdisc change dev mv0 root handle 1: netem delay 15ms limit 100000
$C tc qdisc change dev c2g root handle 1: netem delay 50ms limit 100000
echo "== 4) Batas FIFO + tunda penuh: jenuhkan 1,2 Mbit/s dengan 2 Mbit/s selama 10 s sambil ping"
setrate 1200000
pix "iperf3 -c 10.20.0.2 -u -b 2000000 -t 12 -l 1200" > /dev/null &
( for i in $(seq 1 120); do echo "$(date +%s%N) $($E tc -s -j qdisc show dev e2c)"; sleep 0.1; done ) > $OUT/fifo_backlog.txt &
sleep 2; pix "ping -c 40 -i 0.25 -I 10.30.0.2 10.20.0.2" > $OUT/ping_saturated.txt
wait
setrate 5000000
echo "selesai → python3 calib/summarize_tc.py"

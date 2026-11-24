#!/usr/bin/env bash
# Topologi emulator Tahap B (HWIL) — satu kabel Ethernet Pi–PC, tiga jalur logis.
#
#  Raspberry Pi 4                    PC Linux
#  eth0 10.10.0.2/24 ──── kabel ──── $PC_IF 10.10.0.1/24   (root ns: MAVLink lokal + instrumentasi + SSH, TANPA tc)
#  eth0:alias 10.30.0.2/24 ─────────── mv0 10.30.0.1/24     (ns emu_edge, macvlan di $PC_IF)
#                                       e2c 10.40.0.1/30 ── c2e 10.40.0.2/30 (ns emu_core)
#                                                           c2g 10.20.0.1/24 ── g2c 10.20.0.2/24 (ns gcs: server GCS)
#
#  Uplink  (Pi→GCS): emu_edge egress e2c = HTB(rate=ceil) + bfifo 256000 B ; emu_core egress c2g = netem delay 50 ms
#  Downlink(GCS→Pi): emu_core egress c2e = HTB 10 Mbit + bfifo 256000 B    ; emu_edge egress mv0 = netem delay 15 ms
#  Pembatas laju/antrean dan delay berada pada antarmuka berbeda (Subbab 3.5).
#
# Penggunaan:  sudo emu/netns_setup.sh <PC_IF> [UL_bps] [DL_bps]
#   Lalu di Pi: sudo ip addr add 10.30.0.2/24 dev eth0 && sudo ip route add 10.20.0.0/24 via 10.30.0.1
set -euo pipefail
PC_IF=${1:?antarmuka Ethernet PC ke Pi, mis. enp3s0}
UL=${2:-5000000}
DL=${3:-10000000}
LIMIT=${QLIMIT_BYTES:-256000}
UL_DELAY=${UL_DELAY_MS:-50}
DL_DELAY=${DL_DELAY_MS:-15}
BURST=${HTB_BURST:-1600}

for ns in emu_edge emu_core gcs; do ip netns del $ns 2>/dev/null || true; ip netns add $ns; done
ip addr replace 10.10.0.1/24 dev "$PC_IF"
ip link set "$PC_IF" up

# macvlan untuk subnet uji di emu_edge
ip link add mv0 link "$PC_IF" type macvlan mode bridge
ip link set mv0 netns emu_edge
ip link add e2c type veth peer name c2e
ip link set e2c netns emu_edge
ip link set c2e netns emu_core
ip link add c2g type veth peer name g2c
ip link set c2g netns emu_core
ip link set g2c netns gcs

E="ip netns exec emu_edge"; C="ip netns exec emu_core"; G="ip netns exec gcs"
$E ip addr add 10.30.0.1/24 dev mv0;  $E ip addr add 10.40.0.1/30 dev e2c
$C ip addr add 10.40.0.2/30 dev c2e;  $C ip addr add 10.20.0.1/24 dev c2g
$G ip addr add 10.20.0.2/24 dev g2c
for ns in emu_edge emu_core gcs; do ip netns exec $ns ip link set lo up; done
$E ip link set mv0 up; $E ip link set e2c up
$C ip link set c2e up; $C ip link set c2g up
$G ip link set g2c up
$E sysctl -qw net.ipv4.ip_forward=1; $C sysctl -qw net.ipv4.ip_forward=1
$E ip route add 10.20.0.0/24 via 10.40.0.2
$C ip route add 10.30.0.0/24 via 10.40.0.1
$G ip route add default via 10.20.0.1
# rp_filter longgar agar rute simetris lewat emulator tidak ditolak
for ns in emu_edge emu_core gcs; do ip netns exec $ns sysctl -qw net.ipv4.conf.all.rp_filter=0; done

# Matikan offload agregasi yang memengaruhi akuntansi qdisc/burst (jika didukung)
for pair in "emu_edge mv0" "emu_edge e2c" "emu_core c2e" "emu_core c2g" "gcs g2c"; do
  set -- $pair; ip netns exec $1 ethtool -K $2 gro off gso off tso off 2>/dev/null || true
done
ethtool -K "$PC_IF" gro off gso off tso off 2>/dev/null || true

# Uplink: HTB + bfifo pada e2c, netem pada c2g
$E tc qdisc add dev e2c root handle 1: htb default 10
$E tc class add dev e2c parent 1: classid 1:10 htb rate ${UL}bit ceil ${UL}bit burst $BURST cburst $BURST
$E tc qdisc add dev e2c parent 1:10 handle 10: bfifo limit $LIMIT
$C tc qdisc add dev c2g root handle 1: netem delay ${UL_DELAY}ms limit 100000
# Downlink: HTB + bfifo pada c2e, netem pada mv0
$C tc qdisc add dev c2e root handle 1: htb default 10
$C tc class add dev c2e parent 1: classid 1:10 htb rate ${DL}bit ceil ${DL}bit burst $BURST cburst $BURST
$C tc qdisc add dev c2e parent 1:10 handle 10: bfifo limit $LIMIT
$E tc qdisc add dev mv0 root handle 1: netem delay ${DL_DELAY}ms limit 100000

echo "== manifest topologi =="
for ns in emu_edge emu_core gcs; do echo "--- $ns"; ip netns exec $ns ip -br addr; ip netns exec $ns ip route; ip netns exec $ns tc qdisc show; ip netns exec $ns tc class show dev e2c 2>/dev/null || true; done

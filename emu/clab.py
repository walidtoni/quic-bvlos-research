#!/usr/bin/env python3
"""Topologi emulator Containerlab (mode "clab") — validasi jalur tc di PC SEBELUM Pi tersedia.

Cermin satu-satu dari emu/netns_setup.sh: nama node, antarmuka, alamat, dan susunan qdisc
sama; hanya macvlan ke Pi diganti container `uav` di ujung veth. Tidak memerlukan sudo
(pengguna di grup docker dan clab_admins), berbeda dengan netns_setup.sh.

  uav  u2e 10.30.0.2/24 ── mv0 10.30.0.1/24  edge  e2c 10.40.0.1/30 ── c2e 10.40.0.2/30  core  c2g 10.20.0.1/24 ── g2c 10.20.0.2/24  gcs
  Uplink : edge e2c = HTB(rate=ceil) + bfifo 256000 B ; core c2g = netem 50 ms
  Downlink: core c2e = HTB 10 Mbit + bfifo 256000 B   ; edge mv0 = netem 15 ms

Jaringan manajemen 172.30.31.0/24 (gateway 172.30.31.1 = PC) membawa MAVLink lokal
(adapter ⇄ companion) dan instrumentasi TANPA melewati tc, setara root ns pada mode hwil.
SITL, adapter, instr_logger, dan tc_scheduler berjalan di PC; companion/encoder/monitor di
`uav`, gcs/decoder di `gcs`. Semua container berbagi kernel PC → CLOCK_MONOTONIC sama.

HASIL MODE INI BUKAN DATA UTAMA: companion berjalan di PC x86, bukan Raspberry Pi 4.

    docker build -t bvlos-node:24.04 emu/clab     # sekali
    python3 emu/clab.py up | status | down
"""
import argparse
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "emu"))
import tc_scheduler as T  # noqa: E402

LAB = "bvlos"
IMAGE = "bvlos-node:24.04"
TOPO = os.path.join(ROOT, "emu", "clab", f"{LAB}.clab.yml")  # dihasilkan (path bind absolut)
MGMT_SUBNET = "172.30.31.0/24"
MGMT = {"uav": "172.30.31.10", "edge": "172.30.31.11", "core": "172.30.31.12", "gcs": "172.30.31.13"}

ADDR = {  # (node, antarmuka, alamat)
    "uav": [("u2e", "10.30.0.2/24")],
    "edge": [("mv0", "10.30.0.1/24"), ("e2c", "10.40.0.1/30")],
    "core": [("c2e", "10.40.0.2/30"), ("c2g", "10.20.0.1/24")],
    "gcs": [("g2c", "10.20.0.2/24")],
}
ROUTES = {
    "uav": ["10.20.0.0/24 via 10.30.0.1"],
    "edge": ["10.20.0.0/24 via 10.40.0.2"],
    "core": ["10.30.0.0/24 via 10.40.0.1"],
    "gcs": ["10.30.0.0/24 via 10.20.0.1"],
}


def container(node):
    return f"clab-{LAB}-{node}"


def sh(node, cmd, check=True):
    r = subprocess.run(["docker", "exec", container(node), "sh", "-c", cmd], capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(f"{node}: {cmd}\n{r.stderr.strip()}")
    return r.stdout


def topology():
    return f"""# dihasilkan oleh emu/clab.py — jangan diubah
name: {LAB}
mgmt:
  network: clab-{LAB}
  ipv4-subnet: {MGMT_SUBNET}
  ipv6-subnet: ""
topology:
  defaults:
    kind: linux
    image: {IMAGE}
    binds:
      - {ROOT}:{ROOT}
  nodes:
""" + "".join(f"    {n}: {{mgmt-ipv4: {ip}}}\n" for n, ip in MGMT.items()) + """  links:
    - endpoints: ["uav:u2e", "edge:mv0"]
    - endpoints: ["edge:e2c", "core:c2e"]
    - endpoints: ["core:c2g", "gcs:g2c"]
"""


def running():
    r = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}"] + [container(n) for n in MGMT],
                       capture_output=True, text=True)
    return r.returncode == 0 and r.stdout.split() == ["true"] * len(MGMT)


def healthy():
    """Container berjalan DAN seluruh antarmuka emulator ada dengan alamatnya. Docker menyalakan ulang
    container setelah PC reboot, tetapi veth Containerlab tidak ikut pulih (hanya eth0 dan lo)."""
    if not running():
        return False
    for node, ifs in ADDR.items():
        for dev, ip in ifs:
            r = subprocess.run(["docker", "exec", container(node), "ip", "-br", "addr", "show", "dev", dev],
                               capture_output=True, text=True)
            if r.returncode or ip.split("/")[0] not in r.stdout:
                return False
    return True


def deploy():
    with open(TOPO, "w") as f:
        f.write(topology())
    r = subprocess.run(["containerlab", "deploy", "-t", TOPO, "--reconfigure"], capture_output=True, text=True,
                       cwd=os.path.dirname(TOPO))
    if r.returncode:
        raise RuntimeError(f"containerlab deploy gagal:\n{r.stderr[-2000:]}")


def configure(dl=10_000_000, limit=256000, burst=1600, ul_delay_ms=50, dl_delay_ms=15):
    for node, ifs in ADDR.items():
        for dev, ip in ifs:
            sh(node, f"ip addr replace {ip} dev {dev} && ip link set {dev} up && "
                     f"ethtool -K {dev} gro off gso off tso off 2>/dev/null || true")
        for rt in ROUTES[node]:
            sh(node, f"ip route replace {rt}")
        sh(node, "sysctl -qw net.ipv4.conf.all.rp_filter=0 || true", check=False)
    for node in ("edge", "core"):
        sh(node, "sysctl -qw net.ipv4.ip_forward=1")
    # qdisc dibangun oleh fungsi yang sama dengan yang dipakai setiap run (tc_scheduler --reset)
    T.set_backend("clab")
    T.reset(argparse.Namespace(scenario="M1", limit=limit, burst=burst, dl_rate=dl, ul_delay_ms=ul_delay_ms,
                               dl_delay_ms=dl_delay_ms))


def status():
    out = []
    for node in MGMT:
        out.append(f"===== {node}")
        out.append(sh(node, "ip -br addr; ip route; for d in $(ls /sys/class/net | grep -v -e lo -e eth0); do "
                            "echo \"-- $d\"; tc -s qdisc show dev $d; tc -s class show dev $d; done", check=False))
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["up", "down", "status", "topology"])
    a = ap.parse_args()
    if a.action == "up":
        if not healthy():
            deploy()  # --reconfigure: membuat ulang container beserta veth
        configure()
        print(f"{LAB} up: uav 10.30.0.2 — edge — core — gcs 10.20.0.2; mgmt {MGMT_SUBNET}")
    elif a.action == "down":
        if os.path.exists(TOPO):
            subprocess.run(["containerlab", "destroy", "-t", TOPO, "--cleanup"], cwd=os.path.dirname(TOPO))
    elif a.action == "status":
        print(status())
    elif a.action == "topology":
        print(topology())


if __name__ == "__main__":
    main()

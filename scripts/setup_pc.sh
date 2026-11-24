#!/usr/bin/env bash
# Instalasi PC Linux (Ubuntu 22.04/24.04). Jalankan sekali, lalu catat versi di manifest.
set -euo pipefail
sudo apt-get update
sudo apt-get install -y build-essential cmake pkg-config git curl rsync openssh-client \
  iproute2 ethtool iperf3 tcpdump wireshark-common jq \
  python3 python3-pip python3-venv python3-gi gir1.2-gstreamer-1.0 \
  gstreamer1.0-tools gstreamer1.0-plugins-base gstreamer1.0-plugins-good \
  gstreamer1.0-plugins-bad gstreamer1.0-plugins-ugly gstreamer1.0-libav \
  gcc-aarch64-linux-gnu g++-aarch64-linux-gnu
# Rust (toolchain dikunci oleh rust-toolchain.toml di repositori)
command -v rustup >/dev/null || curl https://sh.rustup.rs -sSf | sh -s -- -y
source "$HOME/.cargo/env"
rustup target add aarch64-unknown-linux-gnu
python3 -m pip install --user -r requirements.txt
# ArduPilot SITL: ikuti https://ardupilot.org/dev/docs/building-setup-linux.html,
# checkout tag stabil ArduPlane (mis. Plane-4.5.x) lalu: ./waf configure --board sitl && ./waf plane
echo "Selesai. Lanjut: certs/gen_certs.sh, scripts/build_pi.sh, emu/netns_setup.sh"

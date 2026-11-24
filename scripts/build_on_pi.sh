#!/usr/bin/env bash
# Kompilasi companion LANGSUNG di Raspberry Pi 4 (alternatif build_pi.sh yang disarankan).
# Alasan: biner hasil kompilasi silang di Ubuntu 24.04 (glibc 2.39) dapat menolak berjalan di
# Raspberry Pi OS Bookworm (glibc 2.36) dengan galat "GLIBC_2.3x not found". Kompilasi di Pi
# selalu cocok dengan pustaka Pi. Sekali jalan ± 20–40 menit (quiche + BoringSSL), berikutnya cepat.
# Prasyarat di Pi: scripts/setup_pi.sh (memasang build-essential, cmake, rustup).
# Hasil: $DIR/bin/companion di Pi, dan salinannya di target/aarch64-unknown-linux-gnu/release/companion
# di PC (dipakai checksum manifest; deploy_pi.sh juga menyalin berkas ini ke Pi).
set -euo pipefail
cd "$(dirname "$0")/.."
PI=${PI:-haydar@10.10.0.2}
DIR=${DIR:-/home/haydar/bvlos-testbed}
ssh "$PI" "mkdir -p $DIR/src $DIR/bin"
rsync -a --delete Cargo.toml Cargo.lock rust-toolchain.toml crates "$PI:$DIR/src/"
ssh "$PI" "source \$HOME/.cargo/env && cd $DIR/src && cargo build --release --locked -p companion \
  && install -m 755 target/release/companion $DIR/bin/companion && file $DIR/bin/companion"
mkdir -p target/aarch64-unknown-linux-gnu/release
rsync -a "$PI:$DIR/bin/companion" target/aarch64-unknown-linux-gnu/release/companion
sha256sum target/aarch64-unknown-linux-gnu/release/companion

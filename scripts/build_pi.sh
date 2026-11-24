#!/usr/bin/env bash
# Kompilasi silang companion untuk Raspberry Pi 4 (aarch64) di PC, lalu kirim ke Pi.
# BoringSSL ikut dikompilasi silang oleh crate quiche (memerlukan cmake + gcc-aarch64-linux-gnu).
set -euo pipefail
cd "$(dirname "$0")/.."
export CARGO_TARGET_AARCH64_UNKNOWN_LINUX_GNU_LINKER=aarch64-linux-gnu-gcc
export CC_aarch64_unknown_linux_gnu=aarch64-linux-gnu-gcc
export CXX_aarch64_unknown_linux_gnu=aarch64-linux-gnu-g++
cargo build --release --locked -p gcs
cargo build --release --locked -p companion --target aarch64-unknown-linux-gnu
file target/aarch64-unknown-linux-gnu/release/companion

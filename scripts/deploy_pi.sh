#!/usr/bin/env bash
# Menyalin biner companion, skrip Python, sertifikat CA, dan klip video ke Pi.
set -euo pipefail
cd "$(dirname "$0")/.."
PI=${PI:-haydar@10.10.0.2}
DIR=${DIR:-/home/haydar/bvlos-testbed}
ssh "$PI" "mkdir -p $DIR/bin $DIR/certs $DIR/data $DIR/runs"
rsync -a target/aarch64-unknown-linux-gnu/release/companion "$PI:$DIR/bin/"
rsync -a --delete python/ "$PI:$DIR/python/"
rsync -a certs/ca.pem certs/bad-ca.pem "$PI:$DIR/certs/"
rsync -a data/clip.mp4 "$PI:$DIR/data/" 2>/dev/null || echo "PERINGATAN: data/clip.mp4 belum ada"
ssh "$PI" "sha256sum $DIR/bin/companion $DIR/data/clip.mp4" | tee calib/deployed_checksums.txt

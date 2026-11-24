#!/usr/bin/env bash
# Uji wajib TLS (Tabel 3.7 "Fungsi wajib"): companion HARUS menolak server bila
# CA tidak dipercaya. Jalankan di PC (mode lokal) atau sesuaikan alamat untuk HWIL.
set -u
cd "$(dirname "$0")/.."
mkdir -p calib/out_tls; echo 50000 > calib/out_tls/ids.txt
target/release/gcs --listen 127.0.0.1:4499 --cert certs/gcs.pem --key certs/gcs.key \
  --probe-ids calib/out_tls/ids.txt --n-probes 1 --warmup-s 1 --measure-s 1 --drain-s 0 \
  --wait-conn-s 8 --run-id tls-neg --out calib/out_tls/gcs >/dev/null 2>&1 &
sleep 0.5
target/release/companion --treatment B0 --server 127.0.0.1:4499 --ca certs/bad-ca.pem \
  --adapter 127.0.0.1:9 --local-bind 127.0.0.1:0 --video none --run-id tls-neg \
  --out calib/out_tls/comp --max-duration-s 6 >/dev/null 2>&1
rc=$?
wait
if [ $rc -ne 0 ] && grep -q '"established":false' calib/out_tls/comp/companion_summary.json; then
  echo "LULUS: sertifikat dari CA tak dipercaya ditolak (exit $rc)"; grep -o '"local_error":"[^"]*"' calib/out_tls/comp/companion_summary.json
else
  echo "GAGAL: koneksi terbentuk dengan CA salah"; exit 1
fi

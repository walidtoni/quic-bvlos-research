#!/usr/bin/env bash
# Membuat CA lokal + sertifikat server GCS (SAN DNS:gcs.testbed) untuk TLS 1.3 QUIC.
# Companion memverifikasi sertifikat server dengan ca.pem (verify_peer=true).
# Sertifikat tandingan (bad-ca.pem) dipakai untuk uji penolakan (calib/tls_negative_test.sh).
set -euo pipefail
cd "$(dirname "$0")"
DAYS=${DAYS:-825}
openssl req -x509 -newkey rsa:2048 -nodes -keyout ca.key -out ca.pem -days $DAYS -subj "/CN=TB Testbed CA" 2>/dev/null
openssl req -newkey rsa:2048 -nodes -keyout gcs.key -out gcs.csr -subj "/CN=gcs.testbed" 2>/dev/null
printf "subjectAltName=DNS:gcs.testbed\nextendedKeyUsage=serverAuth\n" > gcs.ext
openssl x509 -req -in gcs.csr -CA ca.pem -CAkey ca.key -CAcreateserial -out gcs.pem -days $DAYS -extfile gcs.ext 2>/dev/null
# CA lain yang TIDAK menandatangani gcs.pem → koneksi harus ditolak
openssl req -x509 -newkey rsa:2048 -nodes -keyout bad-ca.key -out bad-ca.pem -days $DAYS -subj "/CN=Untrusted CA" 2>/dev/null
rm -f gcs.csr gcs.ext ca.srl
openssl verify -CAfile ca.pem gcs.pem
echo "salin ca.pem ke Raspberry Pi (certs/ca.pem); gcs.pem + gcs.key tetap di PC"

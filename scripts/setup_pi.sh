#!/usr/bin/env bash
# Instalasi Raspberry Pi 4/5 (Raspberry Pi OS 64-bit Bookworm). Jalankan di Pi.
set -euo pipefail
[ "$(uname -m)" = aarch64 ] || echo "PERINGATAN: OS bukan 64-bit ($(uname -m)); companion butuh aarch64"
sudo apt-get update
sudo apt-get install -y python3 python3-gi gir1.2-gstreamer-1.0 gstreamer1.0-tools \
  gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-plugins-bad \
  gstreamer1.0-plugins-ugly gstreamer1.0-libav rsync iperf3 \
  build-essential cmake pkg-config git file curl
# vcgencmd (I5): paket bernama raspi-utils pada image baru, libraspberrypi-bin pada image lama
command -v vcgencmd >/dev/null || sudo apt-get install -y raspi-utils || sudo apt-get install -y libraspberrypi-bin
# Rust untuk scripts/build_on_pi.sh (kompilasi companion di Pi; versi dikunci rust-toolchain.toml)
command -v rustup >/dev/null || curl https://sh.rustup.rs -sSf | sh -s -- -y --profile minimal
# Alamat uji (jalur QUIC) dan rute ke subnet GCS lewat emulator. Perintah ip di bawah hilang
# setelah reboot; versi permanen (nmcli) ada di RUN-GUIDE.md bagian Raspberry Pi.
# Nama antarmuka Ethernet bergantung model: eth0 pada Pi 4, end0 pada Pi 5 — jangan dianggap eth0.
ETH=""
for c in eth0 end0 enp1s0 eno1; do
  if [ -d "/sys/class/net/$c" ]; then ETH=$c; break; fi
done
if [ -z "$ETH" ]; then
  ETH=$(ip -o link show | sed -E 's/^[0-9]+: ([^:@]+).*/\1/' \
        | grep -Ev '^(lo|wlan[0-9]+|docker.*|br-.*|veth.*|zt.*)$' | head -1 || true)
fi
echo "antarmuka Ethernet terdeteksi: ${ETH:-tidak ada}"
if [ -n "$ETH" ]; then
  sudo ip addr add 10.10.0.2/24 dev "$ETH" 2>/dev/null || true
  sudo ip addr add 10.30.0.2/24 dev "$ETH" 2>/dev/null || true
  sudo ip route replace 10.20.0.0/24 via 10.30.0.1
fi
# Governor CPU tetap agar beban sebanding antarrun; matikan layanan berat yang tidak perlu.
echo performance | sudo tee /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor >/dev/null || true
# vcgencmd (indikator I5) dipanggil lewat SSH sebagai pengguna biasa, bukan root: /dev/vcio_gencmd
# milik grup video. Tanpa keanggotaan itu vcgencmd gagal dengan "Can't open device file" (Pi 5).
sudo usermod -aG video "$(id -un)"
if vcgencmd get_throttled >/dev/null 2>&1; then
  vcgencmd get_throttled; vcgencmd measure_temp
else
  echo "PERINGATAN: vcgencmd belum bisa membuka /dev/vcio_gencmd; keluar-masuk SSH sekali agar"
  echo "             grup video aktif. Suhu dari sysfs: $(awk '{printf "%.1f", $1/1000}' /sys/class/thermal/thermal_zone0/temp) C"
fi
if gst-inspect-1.0 v4l2h264enc >/dev/null 2>&1; then
  echo "encoder HW v4l2h264enc tersedia (Pi 4): boleh dipakai setelah kalibrasi"
else
  echo "v4l2h264enc tidak tersedia (NORMAL di Pi 5: tidak ada encoder H.264 HW) -> backend x264"
fi
gst-inspect-1.0 x264enc >/dev/null 2>&1 \
  || echo "PERINGATAN: x264enc tidak ada; pasang gstreamer1.0-plugins-ugly"

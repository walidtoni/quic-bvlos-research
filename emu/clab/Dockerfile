# Citra node emulator Containerlab (mode "clab": validasi jalur tc di PC sebelum Pi tersedia).
# Basis: citra Stage A project/emulator/clab (skripsi-node:24.04 = Ubuntu 24.04 + iproute2, iperf3,
# ethtool, GStreamer + x264/libav; dibangun dengan `docker build -t skripsi-node:24.04 ../../emulator/clab`),
# ditambah Python 3 + PyGObject untuk encoder.py, decoder.py, dan monitor.py.
# Basis sama dengan PC build sehingga biner target/release berjalan tanpa diubah.
#   docker build -t bvlos-node:24.04 emu/clab
FROM skripsi-node:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 python3-gi gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0 \
    && rm -rf /var/lib/apt/lists/*
CMD ["sleep", "infinity"]

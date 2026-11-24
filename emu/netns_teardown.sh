#!/usr/bin/env bash
# Menghapus namespace emulator (macvlan dan veth ikut terhapus).
for ns in emu_edge emu_core gcs; do ip netns del $ns 2>/dev/null || true; done
echo "namespace emulator dihapus"

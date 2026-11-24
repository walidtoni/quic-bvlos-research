# Lab bring-up status (continuation of the Wi-Fi-phase note)

Last updated 2026-11-24. The Wi-Fi phase note is superseded: the cable phase, lab calibration,
and the 8-run pilot are now done.

## Host and network

| Item | State |
|---|---|
| Pi | Raspberry Pi 5 Model B, 8 GB, Debian 13 (trixie), kernel 6.18.39, hostname `raspberry-pi`, user `haydar`, sshd port 26 |
| Cable | PC `enp1s0` (1 Gb/s) ↔ Pi `eth0`. Pi: `10.10.0.2/24`, `10.30.0.2/24`, route `10.20.0.0/24 via 10.30.0.1`; PC: `10.10.0.1/24` from `netns_setup.sh` |
| Pi Wi-Fi | `WIFI_5G`, `192.168.1.10` (default route, management/internet). Tailscale also up (`100.99.96.15`) |
| PC Wi-Fi | now `192.168.1.x` (different from the old `192.168.2.x`) |
| `pi_ssh` | `haydar@10.10.0.2` (local cable path, no emulator). `~/.ssh/config` and `/root/.ssh/config` pin port 26 |
| Root SSH | PC root reuses `/home/tony/.ssh/id_ed25519` via `/root/.ssh/config`; no separate Pi key needed |
| Governor | `performance` on all 4 cores (set by hand; **not persistent across reboot**). Idle ~60–65 °C, `throttled=0x0` |

`check_setup.py` (hwil, as root): **OK 39 / PERINGATAN 1 / GAGAL 0**. The only warning is
"code not committed", which the freeze clears.

## Calibration (Tabel 3.4)

| Item | Result |
|---|---|
| 7.1 `calib_tc.sh` | UL 5.0 → 4.821, UL 1.2 → 1.157, DL 10 → 9.641 Mbit/s (3.6 % low, within ±5 %); fixed delay **64.99 ms**; bfifo max **255 380 B**; saturated RTT **1 766 ms**. All pass |
| 7.3 instrumentation | 0/600 lost; RTT median **0.270 ms**, P95 **2.639 ms** → one-way ≈ 0.135 ms |
| 7.6 RTT_ref | **65.31 ms**, spread **0.01 ms** → LULUS, written to `config/experiment.toml` |
| 7.4 encoder | `x264`, 1280×720, 30 fps, GOP 30 (Pi 5 has no `v4l2h264enc`). Previous session's self-test: all 8 steps within ±1.6 %, ~30 fps, `applied=1` → **profile stands, no fallback** |

## Pilot: 8/8 SAH (`runs_pilot/`), ~3.2 min/run

Development data (1 run per cell), not thesis data.

| cfg | scn | I1 | I2 | I3 | I4 | I5 | P95 (ms) | ΔRTT |
|---|---|---|---|---|---|---|---|---|
| B0 | M1 | 0 | 1 | 1 | 1 | 1 | 157.4 | — |
| B0 | M2 | 0 | 0 | 0 | 0 | 1 | 2000.0 | — |
| B1a | M1 | 0 | 1 | 1 | 1 | 1 | 153.3 | — |
| B1a | M2 | 0 | 0 | 0 | 0 | 1 | 1971.7 | 0.7 % |
| B1b | M1 | 0 | 1 | 1 | 1 | 1 | 157.7 | — |
| B1b | M2 | 0 | 1 | 0 | 1 | 1 | 1105.5 | 48.2 % |
| B2 | M1 | 0 | 1 | 1 | 1 | 1 | 158.2 | — |
| B2 | M2 | 0 | 1 | 0 | 1 | 1 | 1131.7 | 47.1 % |

I5: CPU mean ~18 %, RSS max ~135 MB, temp max 68.3 °C, no throttling → H4 resources comfortable.

**New finding (M1).** I1 fails at P95 ~153–158 ms (limit 150) in every configuration. The tail is in the
uplink: slow probes have up-delay ~133 ms vs ~50 ms baseline — exactly one ~50 kB I-frame (80 ms at
5 Mbit/s) ahead of the ACK. The down path is unchanged. The encoder workload matches the clab run
byte-for-byte, but clab's M1 P95 was ~89 ms. P and A cannot reach the network FIFO, consistent with H3.
This is an indicator result, not a procedural fault, so nothing was changed.

**M2** matches the clab projection: B1b/B2 pass I2/I4/I5 and fail I1/I3; B0/B1a also fail I2/I4.
ΔRTT(B2) = 47.1 % (E = 985.7 ms) on this run, below the 60 % H2 target; the 5 main runs decide it
(CUBIC bimodality). The 15–40 s descriptive window: B1b/B2 I3 passes (196.7/200.3 ms), I1 still fails
(230/263 ms).

## Decisions before freeze

- Encoder `x264`, 1280×720, 30 fps, GOP 30 stands.
- `temp_start_max_c = 70 °C` stands (pilot max 68.3 °C; no run waited).
- Criteria unchanged; the M1 I1 failure is reported, not tuned away.

## Next

1. Freeze: commit everything + `git tag freeze-1`; re-run `check_setup` so `git_dirty` is false.
2. `plan`, then 5 × `block` (40 runs), then `stability`.
3. `analysis.analyze ../runs --out ../results`; write Bab 5.

## Housekeeping

- `calib/calib_tc.sh` now uses one persistent iperf3 server per direction; the previous one-off
  `-1 -D` pair raced on rebind and aborted after the first 30 s test.
- `scripts/pi_watch.sh` added: live Pi CPU/RAM/temp/throttle/process view over SSH (read-only).
- `calib/*.log` added to `.gitignore`.
- `calib_tc`/`calib_instr` outputs and `runs_pilot/`/`results_pilot/` stay gitignored; raw data stays
  on this PC.
- The testbed repo has remote `origin` (github.com/walidtoni/quic-bvlos-research); no push since `Init`.
- Pi passwordless sudo did **not** survive (sudo now asks for a password); the Pi-side privileged steps
  were run interactively. `passwd` on the Pi is still worth doing if the old password is in any transcript.

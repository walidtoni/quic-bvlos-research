# Testbed run guide: PC, Raspberry Pi, calibration, data collection

Step-by-step operator guide for `new-project/bvlos-testbed`. Every command assumes you are in
that folder unless a step says otherwise:

```bash
cd ~/Documents/TA/Skripsi/main/new-project/bvlos-testbed
```

Written 2026-11-04. Script messages are in Indonesian; this guide explains what they mean.

---

## 0. What actually runs during one run

You never start the pieces by hand. `python/orchestrator.py` starts them in order, waits about 72 s of
measurement, stops them all with Ctrl-C-style signals so the logs are flushed, and writes `manifest.json`.

| Piece | Where it runs | What it is | Has a window? |
|---|---|---|---|
| ArduPlane SITL | PC | Simulated plane flying the corridor mission | No (headless) |
| `sitl_prepare.py` | PC | Uploads the mission, arms, switches to AUTO, waits for E = 2 km | No |
| `adapter.py` | PC | MAVLink bridge between SITL and the companion; timestamps telemetry | No |
| `gcs` (Rust) | PC, namespace `gcs` | QUIC server: sends 300 probe commands, receives ACK, telemetry, video | No |
| `decoder.py` | PC, namespace `gcs` | Decodes received video, writes `decoded.csv` and `received.h264` | No |
| `instr_logger.py` | PC | Receives instrumentation lines from the Pi | No |
| `tc_scheduler.py` | PC, namespaces `emu_*` | The network emulator; switches 5 → 1.2 → 5 Mbit/s in M2 | No |
| `companion` (Rust) | Pi (or container `uav` in clab) | QUIC client with mechanisms P and A | No |
| `encoder.py` | Pi | GStreamer: plays the clip and encodes H.264 | No |
| `monitor.py` | Pi | CPU, memory, temperature, throttling (indicator I5) | No |

None of these have a GUI. To watch a run you open extra viewers from a second terminal (Section 4). They
connect to spare ports or read files, and the run doesn't depend on them.

Execution modes (set by `[experiment].mode` in the config file):

| Mode | Config | Needs Pi | Needs sudo | Purpose |
|---|---|---|---|---|
| `clab` | `config/experiment_clab.toml` | no | no | Practice and validation on the PC (container `uav` replaces the Pi) |
| `clab` | `config/experiment_clab_dev.toml` | no | no | Scratch runs; writes to `runs_clab_dev/` |
| `hwil` | `config/experiment.toml` | yes | yes | **The only mode that produces thesis data** |

---

## 1. Readiness: what is verified and what is not

**Verified on the PC (clab mode)**
- All emulator calibration criteria (Tabel 4.6 in Bab 4)
- Pilot 8/8, block 1 8/8, the 12 increase-rule comparison runs, the 30-minute stability test
- Video recording
- 28 Rust tests and 13 Python tests
- On 2026-11-04 a clab run (`runs_clab_dev/v2-B2-M2`) ran with the live viewer attached: it was
  procedurally valid and `adapter_anomalies.csv` stayed empty

**Not yet tested, because there is no Pi yet**
- The `hwil` path end to end: SSH, the namespace emulator with a real cable, and Pi-side processes. The code
  for it exists and follows the same flow as clab, but expect a few problems during the first Pi pilot.
  That is what the pilot is for.
- The encoder on the Pi: `x264` software encoding at 1280×720/30 while it also decodes the clip — bitrate
  accuracy, fps and CPU load (Section 7.4). The `v4l2h264enc` question is moot for this lab: the Pi is a
  **Pi 5**, which has no H.264 encoder, so the backend is `x264`.
- Cross-compiling `companion` on Ubuntu 24.04 may produce a binary that refuses to run on Raspberry Pi OS
  Bookworm (`GLIBC_2.38 not found`, because Ubuntu has glibc 2.39 and Bookworm has 2.36). Build on the Pi
  instead with `scripts/build_on_pi.sh` (Section 5.5).

**Changes made today to get ready for the Pi**

| File | Change |
|---|---|
| `python/check_setup.py` | New. Checks every prerequisite and prints OK / PERINGATAN (warning) / GAGAL (failure). Changes nothing. |
| `python/live_view.py` | New. Optional live map plus received video (Section 4). |
| `scripts/build_on_pi.sh` | New. Compiles `companion` natively on the Pi. |
| `scripts/setup_pi.sh` | Now also installs the build tools, Rust and `vcgencmd`. |
| `python/orchestrator.py` | When run as root, git info in the manifest is now recorded correctly (before, git refused to read the user-owned repo under sudo, and `git_dirty` silently became false). |

**Two rules that catch everyone**
1. In `hwil` mode, always start Python as
   `sudo -E ~/venv-ardupilot/bin/python3 ...`. Plain `sudo python3` uses the system Python, which has no
   pymavlink or pandas.
2. Under sudo, SSH to the Pi uses **root's** key, not yours. You set up both keys in Section 5.4.

---

## 2. One-time PC setup

Most of this is already installed: Rust, Docker, Containerlab, `~/venv-ardupilot` with pymavlink, pandas
and MAVProxy, and ArduPlane SITL V4.4.0 in `project/tools/ardupilot-sitl`. Still missing are `iperf3`
(needed for emulator calibration) and `ethtool`:

```bash
sudo apt install iperf3 ethtool
# optional, only if you want to try cross-compiling instead of building on the Pi:
sudo apt install gcc-aarch64-linux-gnu g++-aarch64-linux-gnu
```

If you're on a fresh PC, `scripts/setup_pc.sh` installs everything.

Build the PC binaries (needed again after any Rust change):

```bash
cargo build --release -p gcs -p companion
cargo test --release -p tbcore          # 28 tests must pass
```

The certificates already exist in `certs/`. Don't regenerate them, because the Pi needs the same CA.

The PC's Ethernet port for the Pi cable is `enp1s0` (`[net].pc_if` in `config/experiment.toml`). Check
with `ip -br link`.

---

## 3. Practice on the PC (clab mode, no Pi, no sudo)

Use this to learn the workflow. Data from here is development data only.

### 3.1 Start of each session

```bash
python3 emu/clab.py up            # needed after every PC reboot (Docker restarts the containers without their links)
python3 python/check_setup.py --config config/experiment_clab.toml   # expect GAGAL 0
```

### 3.2 One single run (about 3.2 minutes)

```bash
python3 python/orchestrator.py --config config/experiment_clab_dev.toml one v3-B2-M2
```

- The run ID format is `<label>-<config>-<scenario>`. The config is B0, B1a, B1b or B2 and the scenario is
  M1 or M2. For example, `one v4-B0-M2` runs the baseline under the capacity drop.
- About half the time is SITL preparation (boot, mission upload, flying to E = 2 km), then 10 s warm-up,
  60 s measurement and 2 s drain.
- Output goes to `runs_clab_dev/v3-B2-M2/`. Check it with:

```bash
cd python && python3 -m analysis.validity ../runs_clab_dev/v3-B2-M2 && cd ..
```

`SAH` means procedurally valid. `GAGAL` lists the reasons.

### 3.3 A block of 8 runs (about 30 minutes)

`runs_clab/` already holds block 1, so `block` continues with the next unfinished block:

```bash
python3 python/orchestrator.py --config config/experiment_clab.toml status    # what is done and what is left
python3 python/orchestrator.py --config config/experiment_clab.toml block     # next unfinished block
```

Ctrl-C is safe. The current run is marked `INTERRUPTED`, kept as `<id>.failed-N`, and redone the next time
you run `block`.

### 3.4 Analysis and the comparison video

```bash
cd python && python3 -m analysis.analyze ../runs_clab --out ../results_clab && cd ..
# results_clab/summary.md = tables; fig_*.png = figures
python3 python/render_received.py runs_clab_dev/v3-B2-M2 --lo -10 --hi 62    # → received_arrival.mp4
```

### 3.5 End of session

```bash
python3 emu/clab.py down          # optional; leaving it up is fine
```

---

## 4. Watching runs live (optional)

Open a **second terminal** as your normal user (no sudo), in the testbed folder.

| What | Command | Shows |
|---|---|---|
| Progress and time left | `python3 python/progress.py` | Run ID, phase (warm-up, measurement, drain), %, remaining time, block progress |
| Map and video | `python3 python/live_view.py` | MAVProxy map and console with the plane on the corridor, plus the video the GCS receives, labelled with the run ID |
| Video only | `python3 python/live_view.py --no-map` | |
| Map only | `python3 python/live_view.py --no-video` | |
| Raw logs | `tail -f runs/<run_id>/gcs.log` (or `adapter.log`, `tc.log`) | Process output |

How `live_view.py` behaves:
- It follows the newest run in every `runs*` folder, or the folder you name, e.g.
  `python3 python/live_view.py runs_pilot`.
- Each run starts a fresh SITL, so the map and video windows reopen automatically for every run.
- The map connects to SITL port 5763 (SERIAL2), which the run doesn't use. The video is read from
  `received.h264` while the decoder writes it. Neither touches the measurement processes.
- Close it any time with Ctrl-C. Every open and close is logged in `live_view_log.csv`.

**Rule for the 40 main runs.** The viewers use PC CPU, and the PC also hosts the emulator and the GCS.
Pick one policy and use it for every main run: either always off, or always on (map plus video). Write the
choice in your lab notes. My recommendation: on during pilot and practice, off during the 5 main blocks
and the stability test. Watch with `progress.py` only; it costs nothing.

**QGroundControl instead of MAVProxy.** QGC is in `project/tools/qgc`. Add a TCP comm link to
`127.0.0.1:5763` in QGC settings. You must reconnect it by hand for every run, because SITL restarts. Only
one program can use port 5763 at a time, so run `live_view.py --no-map` alongside QGC.

**Just fly the SITL, without a run** (for example, to look at the corridor):

```bash
python3 python/orchestrator.py --config config/experiment_clab.toml sitl
# then in another terminal:
~/venv-ardupilot/bin/mavproxy.py --master=tcp:127.0.0.1:5763 --map --console
```

---

## 5. Raspberry Pi preparation (one time)

### 5.1 What you need

- Raspberry Pi 5, 4 GB or more (this lab; a Pi 4 also works), with the official supply — 5 V / 5 A (27 W)
  USB-C PD for a Pi 5, 5.1 V / 3 A for a Pi 4; a weak supply sets throttling bits and fails I5. Plus an
  active cooler and a microSD card of 32 GB or more
- One Ethernet cable from the Pi to the PC's `enp1s0`
- Internet for the Pi during setup only (Wi-Fi is simplest)

### 5.1.1 This specific Pi (`haydar@…`, SSH on port 26)

The defaults above and in the scripts (`pi@10.10.0.2`, `/home/pi/bvlos-testbed`) are what the guide was
written with. The Pi in this lab is set up differently:

| Item | Value | Must match |
|---|---|---|
| Username | `haydar` | `[net].pi_ssh`, `PI=` in the scripts |
| SSH port | **26** (not 22) | `Host` block in `~/.ssh/config` **and** `/root/.ssh/config` |
| Address during lab sessions (cable) | `10.10.0.2` (eth0, static) | `[net].pi_ssh` |
| Address for setup over Wi-Fi, before the cable is connected | `192.168.2.107` | pass `PI=haydar@192.168.2.107` |
| Install directory | `/home/haydar/bvlos-testbed` | `[net].pi_dir`, `DIR=` in the scripts |

The port is pinned in ssh config instead of in the testbed code: `pi_ssh` stays `haydar@<ip>`, and every
`ssh`/`scp`/`rsync` call in `check_setup.py`, `orchestrator.py`, `build_on_pi.sh`, `deploy_pi.sh` and
`calib_tc.sh` takes the port from that file. (An `ssh://host:26` URI works for `ssh` but **not** for
`rsync`, which reads `ssh` as a hostname — don't use it.) The block must exist for root too, because the
orchestrator and `calib_tc.sh` run under sudo with `HOME=/root`:

```bash
sudo sh -c 'mkdir -p /root/.ssh && cp /home/tony/.ssh/config /root/.ssh/config && chmod 600 /root/.ssh/config'
```

`ssh-copy-id` in Section 5.4 therefore becomes `ssh-copy-id -p 26 haydar@192.168.2.107` over Wi-Fi, or
`ssh-copy-id -p 26 haydar@10.10.0.2` once the cable is in.

Everywhere below, read `pi@10.10.0.2` as `haydar@10.10.0.2` and `bvlos-testbed` (or
`/home/pi/bvlos-testbed`) as `~/bvlos-testbed` (= `/home/haydar/bvlos-testbed`). Section 7.4, the one
procedure this Pi genuinely changes, already uses those paths.

### 5.2 Flash the OS

In Raspberry Pi Imager:
1. Choose **Raspberry Pi OS Lite (64-bit), Bookworm**.
2. Open the settings (gear icon) and set:
   - username **`pi`** and a password. The configs and scripts assume `pi@10.10.0.2` and
     `/home/pi/bvlos-testbed`. With another username, change `[net].pi_ssh` and `pi_dir` in
     `config/experiment.toml` and pass `PI=` / `DIR=` to the scripts.
   - enable SSH
   - your Wi-Fi network
   - hostname, e.g. `bvlos-pi`
3. Boot the Pi and SSH in over Wi-Fi: `ssh pi@bvlos-pi.local`.

### 5.3 Fixed addresses on the Pi Ethernet port (permanent)

The Pi needs two addresses on `eth0`:
- 10.10.0.2: local path for MAVLink, instrumentation and SSH, with no emulator
- 10.30.0.2: test path through the emulator

It also needs a route to the GCS subnet through the emulator. The Ethernet interface is `eth0` on a Pi 4
but may be `end0` on a Pi 5 — take the real name from `ip -br link` and put it in `ifname` below
(`scripts/setup_pi.sh` detects it by itself). On the Pi:

```bash
sudo nmcli con add type ethernet ifname eth0 con-name testbed \
  ipv4.method manual ipv4.addresses "10.10.0.2/24,10.30.0.2/24" \
  ipv4.routes "10.20.0.0/24 10.30.0.1" ipv4.never-default yes ipv6.method disabled
sudo nmcli con up testbed
nmcli con show            # if "Wired connection 1" exists: sudo nmcli con mod "Wired connection 1" connection.autoconnect no
```

On the PC, stop NetworkManager from managing the cable port, so it doesn't try DHCP and drop the address.
Then give the port its address for now (`emu/netns_setup.sh` sets it again later):

```bash
sudo nmcli dev set enp1s0 managed no
sudo ip addr replace 10.10.0.1/24 dev enp1s0 && sudo ip link set enp1s0 up
ping -c 3 10.10.0.2
```

After the experiments, `sudo nmcli dev set enp1s0 managed yes` returns the port to normal.

### 5.4 SSH keys: your user and root

```bash
# your user (used by build_on_pi.sh and deploy_pi.sh)
ls ~/.ssh/id_ed25519 || ssh-keygen -t ed25519 -N "" -f ~/.ssh/id_ed25519
ssh-copy-id pi@10.10.0.2
# root (used by the orchestrator and calib_tc.sh, which run under sudo)
sudo sh -c 'ls /root/.ssh/id_ed25519 || ssh-keygen -t ed25519 -N "" -f /root/.ssh/id_ed25519'
sudo ssh-copy-id -i /root/.ssh/id_ed25519.pub pi@10.10.0.2
# test both: neither may ask for a password
ssh -o BatchMode=yes pi@10.10.0.2 true && sudo ssh -o BatchMode=yes pi@10.10.0.2 true && echo OK
```

### 5.5 Install, build and deploy

```bash
scp scripts/setup_pi.sh pi@10.10.0.2: && ssh -t pi@10.10.0.2 ./setup_pi.sh     # packages, Rust; asks for the Pi sudo password
./scripts/build_on_pi.sh      # compiles companion ON the Pi: about 20–40 min the first time
./scripts/deploy_pi.sh        # copies companion, python/, certificates and the clip (214 MB) to the Pi
```

- `setup_pi.sh` ends by printing `vcgencmd` values, the detected Ethernet interface and the encoder status.
  On a Pi 5 the line `v4l2h264enc tidak tersedia` is **expected** (there is no H.264 encoder) and `x264` is
  used instead. Stop only if it says `x264enc` is missing — then `gstreamer1.0-plugins-ugly` did not install.
- `build_on_pi.sh` copies the built binary back to `target/aarch64-unknown-linux-gnu/release/companion`, so
  the manifest checksums match what runs on the Pi.
- Repeat `build_on_pi.sh` and `deploy_pi.sh` after any change to Rust or Python code.

---

## 6. Each lab session

The namespaces and `tc` setup disappear when the PC reboots, so rebuild them every session.

```bash
cd ~/Documents/TA/Skripsi/main/new-project/bvlos-testbed
sudo nmcli dev set enp1s0 managed no                   # if the PC rebooted
sudo emu/netns_setup.sh enp1s0                         # builds emu_edge / emu_core / gcs + qdiscs
sudo -E ~/venv-ardupilot/bin/python3 python/check_setup.py     # must end with GAGAL 0
```

`check_setup.py` in hwil mode checks:
- the namespaces and qdiscs
- root SSH to the Pi
- that `bin/companion` starts on the Pi (no glibc error)
- the Pi's GStreamer elements
- that the clip on the Pi matches the PC clip
- `vcgencmd` and throttling
- the Pi's addresses and route
- pings in both directions through the emulator
- the CPU governor

Its remaining warnings are expected before the freeze: `rtt_ref_ms` not set yet, and uncommitted code.

Optional shortcut for this session:

```bash
alias tb='sudo -E ~/venv-ardupilot/bin/python3 python/orchestrator.py'
alias tbpy='sudo -E ~/venv-ardupilot/bin/python3'
```

---

## 7. Calibration on the lab setup (Tabel 3.4)

Do these in order after Section 6 passes. Each item has a pass criterion. If one fails, stop and fix it
(or ask) before the pilot. Results stay in `calib/`, which you'll need for Bab 5.

### 7.1 Emulator: capacity, fixed delay, FIFO limit, full-queue delay (about 6 min)

```bash
sudo calib/calib_tc.sh                     # uses iperf3 and ping from the Pi through the emulator
python3 calib/summarize_tc.py              # prints each item with LULUS (pass) / GAGAL (fail)
```

Pass criteria:
- capacity within ±5% of 5 and 1.2 Mbit/s (uplink) and 10 Mbit/s (downlink)
- fixed delay 65 ± 5 ms
- FIFO backlog 256,000 bytes ± one packet
- full-queue RTT about 1,707 + 65 ms (±10%)

### 7.2 Capacity transition timing

This is checked automatically in every M2 run: two transitions within 20 ms. The validity check fails a run
if they aren't. Nothing to do here.

### 7.3 Instrumentation path delay, Pi → PC

```bash
python3 python/instr_logger.py --bind 10.10.0.1:15000 --out calib/out_instr --duration-s 200 &
scp calib/calib_instr.py pi@10.10.0.2:bvlos-testbed/
ssh pi@10.10.0.2 'cd bvlos-testbed && python3 calib_instr.py --logger 10.10.0.1:15000 --n 600' | tee calib/instr_result.txt
kill %1
```

Write down the median and P95. They bound the uncertainty of T_adapt.

### 7.4 Encoder (`x264` on this Pi 5)

**This lab's Pi is a Raspberry Pi 5, which has no H.264 encoder at all** — `v4l2h264enc` does not exist
there (the Pi 5 decodes only HEVC in hardware). So `[video].backend` is set to `x264` (`x264enc`, software,
`tune=zerolatency speed-preset=ultrafast`), and the open question is whether that software path holds
1280 × 720 at 30 fps *while* it also software-decodes the clip. The `v4l2` procedure described in earlier
drafts of this section applies only if you go back to a Pi 4.

The encoder self-test takes 4 minutes: 8 bitrate steps, 30 s each.

```bash
ssh haydar@10.10.0.2 'cd ~/bvlos-testbed && python3 python/encoder.py --selftest --clip data/clip.mp4 --backend x264 --out calib_enc_x264'
rsync -a haydar@10.10.0.2:bvlos-testbed/calib_enc_x264/ calib/enc_x264/
python3 calib/calib_encoder.py calib/enc_x264 --fps 30
```

While it runs, watch the CPU in another terminal: `ssh haydar@10.10.0.2 top` — all four cores should stay
well below 100 %; a core pinned at 100 % means the profile is too heavy for the Pi 5.

Pass criteria:
- mean output after 2 s within ±10% of each target
- fps ≥ 99% of 30
- a response time is recorded for every step

The self-test also shows whether the bitrate actually changes mid-stream: `encoder_control.csv` has an
`applied` column per step and `encoder_frames.csv` shows whether the bytes per second follow the target. If
they don't, mechanism A cannot work with this backend.

**Result on this Pi 5 (2026-11-23): LULUS.** All 8 steps within ±1.6 % of target, fps 29.97–30.02, every
step `applied=1` with a response time of 0.0–1.2 s, and the Pi stayed at 65–68 °C with `throttled=0x0`.
The primary profile (1280 × 720, 30 fps, GOP 30) therefore stands — no fallback profile needed. Raw results:
`calib/enc_x264/` (`encoder_calibration.csv`).

If it fails, try these in order:
1. **A lighter x264 load:** `--threads 4` (all four Pi 5 cores) or `--fps 25`, then re-run the self-test.
2. **Fallback profile, 640 × 480 at 15 fps:**
   `--width 640 --height 480 --fps 15 --gop 15`, which keeps the IDR every 1 s.

The backend stays `x264`; what can still change is width/height/fps/gop in `config/experiment.toml`. Bab 3
allows the fallback profile, but it must be chosen **before** the freeze and reported.

Optional check, Pi 4 only, for information only (don't enable it, and it is meaningless on a Pi 5):
`ssh haydar@10.10.0.2 'v4l2-ctl -d /dev/video11 -l | grep -i -E "intra|refresh|i_frame"'`

### 7.5 Items already done on the PC (no need to repeat)

| Item | Result | Where |
|---|---|---|
| Probe IDs on ArduPlane V4.4.0 (320 and 1,820 IDs, all `UNSUPPORTED`) | Pass | `config/probe_ids*.txt`, `calib/probe_ids_*report.csv` |
| Telemetry clock (`calib/calib_clock.py`) | Pass, 3.97 Hz, overhead 0.245 ms | `calib/out_clock` |
| TLS negative test (`calib/tls_negative_test.sh`) | Pass, untrusted CA rejected | `calib/out_tls` |

These depend only on the PC, SITL and certificates, which don't change. Run them again only if one of
those changes.

### 7.6 RTT_ref (about 7 min; last, because it needs everything else working)

```bash
sudo -E ~/venv-ardupilot/bin/python3 calib/calib_rttref.py --config config/experiment.toml --write
```

This runs three 30 s sessions with no video. Pass: session medians differ by ≤ 5 ms. With `--write`, the
value is written into `config/experiment.toml` (`rtt_ref_ms`). On the PC it was 65.26 ms; the lab value
will differ slightly.

---

## 8. Pilot: 8 runs on the Pi (about 35 min)

```bash
sudo -E ~/venv-ardupilot/bin/python3 python/orchestrator.py pilot
sudo -E ~/venv-ardupilot/bin/python3 python/orchestrator.py status pilot
cd python && python3 -m analysis.analyze ../runs_pilot --out ../results_pilot && cd ..
sudo chown -R $USER: runs_pilot results_pilot      # files written under sudo belong to root
```

- Before each run, the orchestrator waits until the Pi is ≤ 55 °C with no active throttling
  (`[timing].temp_start_max_c`).
- Pi-side logs are copied into `runs_pilot/<id>/pi/`.

What to look at and decide during the pilot (all before the freeze):
1. All 8 runs `SAH`? If not, the reasons in `status` say what broke. A few failures on the first pilot are
   normal; this is the first time the hwil path runs end to end.
2. **I5** (Pi resources), now measurable for the first time. Look at CPU mean, RSS and maximum temperature
   in `results_pilot/summary.md`.
3. The starting-temperature limit. Set `temp_start_max_c` from the pilot temperatures so runs don't wait
   forever. On this Pi 5, idle is about 60 °C with the fan already running, so the provisional value in the
   config is 70 °C.
4. Encoder backend and profile, as chosen in 7.4.
5. Indicator results are **not** a reason to change anything (Bab 3: criteria are frozen). Only procedural
   or technical faults are.

Re-run individual pilot runs after a fix with:
`sudo -E ~/venv-ardupilot/bin/python3 python/orchestrator.py pilot` (it reruns only the ones that aren't
`SAH`).

---

## 9. Freeze

```bash
git -C ~/Documents/TA/Skripsi/main/new-project/bvlos-testbed status   # everything that should be in is listed
git -C ~/Documents/TA/Skripsi/main/new-project/bvlos-testbed add -A
git -C ~/Documents/TA/Skripsi/main/new-project/bvlos-testbed commit -m "Freeze: lab calibration + pilot"
git -C ~/Documents/TA/Skripsi/main/new-project/bvlos-testbed tag freeze-1
sudo -E ~/venv-ardupilot/bin/python3 python/check_setup.py   # the "kode testbed sudah dikomit" line must be OK now
```

After this, don't edit code or `config/experiment.toml`. Every main-run manifest records the git commit,
`git_dirty`, and checksums of the config, probe IDs, mission, SITL params, clip, binaries and ArduPlane.
`status` warns if any of them differ between runs. If you must change something after the freeze,
recalibrate, and redo every affected run.

Optionally archive the development data first: `mkdir -p runs_archive && mv runs_clab* runs_archive/`.

---

## 10. Main data collection: 40 runs, 5 blocks

```bash
sudo -E ~/venv-ardupilot/bin/python3 python/orchestrator.py plan       # once: runs/plan.csv, seed 20261019
sudo -E ~/venv-ardupilot/bin/python3 python/orchestrator.py block      # one block = 8 runs ≈ 30–40 min
sudo -E ~/venv-ardupilot/bin/python3 python/orchestrator.py status     # after each block
```

- Run `block` five times, in one day or spread over several sessions. Each call runs the first unfinished
  block.
- `block 3` runs a specific block. `run` runs everything left without stopping.

Rules (from Bab 3):
- A run that is **procedurally valid but fails an indicator is never rerun**. That's a result, not an
  error.
- A run that fails procedure, or that you stop with Ctrl-C, is rerun automatically on the next `block`. The
  failed attempt is kept as `.failed-N`.
- Don't change anything between blocks. Keep the same room, cooler, power supply and viewer policy.
- Turn off the PC's automatic suspend and screen lock for long sessions. Close heavy programs (browsers
  with video and so on).
- Keep a short lab log: date, block, room temperature, anything unusual.

---

## 11. Stability test: B2–M1, 30 minutes (about 35 min)

```bash
sudo -E ~/venv-ardupilot/bin/python3 python/orchestrator.py stability
```

This uses probes at 1 Hz and the 1,820-ID list. Pass condition: no restart, OOM, crash, or new
power/thermal event. Its results are reported separately and not counted in the M2 target.

Watch the encoder memory in `runs/stability-B2-M1/pi/resources.csv`, column `rss_encoder_bytes`. On the PC,
the software encoder grew about 1.2 MB/min. On the Pi the hardware encoder may behave differently.

---

## 12. Analysis

```bash
sudo chown -R $USER: runs                       # make root-written run files yours
cd python && python3 -m analysis.analyze ../runs --out ../results && cd ..
```

- `results/summary.md` holds the tables for Bab 5:
  - indicators I1–I5 per run
  - P_berhasil per configuration × scenario (H1 target: B2–M2 ≥ 60%, i.e. at least 3 of 5)
  - ΔRTT (H2 target: B2 ≥ 60%)
  - the "Analisis tambahan M2" table (15–40 s values, descriptive only, decision K1)
- `results/fig_*.png` holds the figures.
- Video for documentation:
  `python3 python/render_received.py runs/b1-B2-M2 --lo -10 --hi 62`.

---

## 13. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `topologi clab tidak lengkap` | PC rebooted | `python3 emu/clab.py up` |
| `ModuleNotFoundError: pymavlink` under sudo | system Python | Use `sudo -E ~/venv-ardupilot/bin/python3` |
| `Permission denied (publickey)` / run hangs at start in hwil | root has no key on the Pi | Section 5.4, root part |
| `Connection refused` on port 22 | this Pi's sshd listens on **26** | `ssh -p 26 haydar@192.168.2.107`; the port is pinned in `~/.ssh/config` and `/root/.ssh/config` (Section 5.1.1) |
| SSH fine as your user, hwil still hangs | `/root/.ssh/config` (or root's key) missing | Section 5.1.1, root block; Section 5.4, root key |
| `GLIBC_2.3x not found` on the Pi | cross-compiled binary | `./scripts/build_on_pi.sh` then `./scripts/deploy_pi.sh` |
| `v4l2h264enc tidak tersedia` on the Pi | Pi 5 has no H.264 encoder (expected) | keep `[video].backend = "x264"`; calibrate per Section 7.4 |
| `Can't open device file: /dev/vcio_gencmd` (vcgencmd) | the SSH user is not in the `video` group (Pi 5) | `sudo usermod -aG video haydar`, then open a new SSH session; `setup_pi.sh` now does the `usermod` |
| `Pi belum siap: suhu …` | Pi too hot or throttling | Check cooler and supply; wait; adjust `temp_start_max_c` only during the pilot |
| `rtt_ref_ms belum dikalibrasi` | B1b/B2 need RTT_ref | Section 7.6 |
| `socket decoder tidak muncul dalam 30 s` | GStreamer slow to start or broken | Look at `runs/<id>/decoder.log`; the run is retried automatically |
| `sitl_prepare gagal` | SITL didn't reach AUTO / E = 2 km | `runs/<id>/sitl_prepare.log`; usually passes on retry |
| ping through the emulator fails | namespaces gone, or wrong Pi route | `sudo emu/netns_setup.sh enp1s0`; on the Pi, `ip route get 10.20.0.2` must show `via 10.30.0.1` |
| `enp1s0` loses 10.10.0.1 | NetworkManager took the port back | `sudo nmcli dev set enp1s0 managed no`, then rerun `netns_setup.sh` |
| `PERINGATAN: masukan beku BERBEDA` in `status` | something changed after the freeze | Find out what changed (listed); the affected runs must be redone |
| Map window doesn't appear | port 5763 busy (QGC?) or SITL not ready yet | Close QGC; the map opens once `sitl_ready.json` exists |

When something fails, the files to read are in the run folder:
- `gcs.log`, `companion.log` (or `pi/` in hwil), `adapter.log`, `tc.log`, `sitl_prepare.log`
- the reasons printed by `status`

---

## 14. Cheat sheet

```bash
# practice on the PC (no sudo)
python3 emu/clab.py up
python3 python/check_setup.py --config config/experiment_clab.toml
python3 python/orchestrator.py --config config/experiment_clab_dev.toml one v5-B2-M2
python3 python/progress.py                       # second terminal
python3 python/live_view.py                      # second/third terminal, optional

# lab with the Pi (every session)
sudo nmcli dev set enp1s0 managed no
sudo emu/netns_setup.sh enp1s0
sudo -E ~/venv-ardupilot/bin/python3 python/check_setup.py

# calibration → pilot → freeze → data
sudo calib/calib_tc.sh && python3 calib/summarize_tc.py
sudo -E ~/venv-ardupilot/bin/python3 calib/calib_rttref.py --config config/experiment.toml --write
sudo -E ~/venv-ardupilot/bin/python3 python/orchestrator.py pilot
git commit … && git tag freeze-1
sudo -E ~/venv-ardupilot/bin/python3 python/orchestrator.py plan
sudo -E ~/venv-ardupilot/bin/python3 python/orchestrator.py block     # × 5
sudo -E ~/venv-ardupilot/bin/python3 python/orchestrator.py stability
sudo chown -R $USER: runs && cd python && python3 -m analysis.analyze ../runs --out ../results
```

Time budget in the lab:

| Step | Time |
|---|---|
| Pi setup and first build | 1–1.5 h |
| Calibration | about 30 min |
| Pilot | 35 min (plus fixes) |
| 5 blocks | 2.5–3.5 h |
| Stability | 35 min |

#!/usr/bin/env python3
"""Orkestrator eksperimen (PC). Menjalankan rancangan blok acak Subbab 3.4:
5 blok × 8 kombinasi (B0/B1a/B1b/B2 × M1/M2) = 40 run utama, pilot 8 run,
dan uji stabilitas B2–M1 30 menit.

Perintah:
  plan       : membuat runs/plan.csv (urutan blok acak dengan seed tercatat)
  run        : menjalankan semua run yang belum selesai sesuai plan (dapat dilanjutkan)
  block [N]  : menjalankan satu blok (8 run, ± 35 menit): blok pertama yang belum lengkap, atau blok N
  status     : status setiap run (sah / gagal prosedur / belum) dan perkiraan sisa waktu ("status pilot")
               Run "selesai" = sah secara prosedural; gagal prosedur atau Ctrl-C diulang otomatis
               (percobaan lama disimpan sebagai <run_id>.failed-N). Run yang gagal INDIKATOR tidak diulang.
  pilot      : satu run per kombinasi ke runs_pilot/ (tidak masuk data utama)
  one ID     : menjalankan satu run, mis. `one b1-B2-M2`
  stability  : uji stabilitas B2–M1 30 menit
  sitl       : SITL nyata + sitl_prepare, lalu tetap terbang sampai Ctrl-C
               (untuk verify_probe_ids.py di SERIAL2 tcp:127.0.0.1:5763)

Mode (`[experiment].mode`):
  hwil  : tc (namespace emu_*), companion/encoder/monitor di Pi via SSH, SITL nyata.
  clab  : tc NYATA di container Containerlab (emu/clab.py), companion/encoder di container `uav`
          pengganti Pi, SITL nyata, tanpa root — HANYA pengembangan/validasi sebelum Pi tersedia.
  local : udp_emu + sitl_stub + companion lokal (video sintetis) — HANYA pengembangan.
          ([sitl].stub = false dan [video].mode = "encoder" → SITL dan encoder/decoder nyata.)

Contoh:
  sudo -E ~/venv-ardupilot/bin/python3 python/orchestrator.py --config config/experiment.toml plan
  sudo -E ~/venv-ardupilot/bin/python3 python/orchestrator.py --config config/experiment.toml run
  (python venv wajib: sudo memakai PATH sistem tanpa pymavlink/pandas; SSH ke Pi memakai kunci root)
Tampilan langsung opsional (terminal lain, tanpa sudo): python3 python/live_view.py
"""
import argparse
import csv
import hashlib
import json
import os
import platform
import random
import shlex
import signal
import subprocess
import sys
import time

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    import tomli as tomllib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
CLAB = {"uav": "clab-bvlos-uav", "gcs": "clab-bvlos-gcs"}  # emu/clab.py
# mode hwil berjalan sebagai root (sudo) pada repo milik pengguna: tanpa safe.directory, git menolak
# ("dubious ownership") sehingga komit dan status kotor tidak tercatat di manifest
GIT = ["git", "-c", "safe.directory=*"]


def sha256(path):
    if not os.path.exists(path):
        return None
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


class Proc:
    """Proses lokal (opsional di namespace), jarak jauh lewat SSH (Pi), atau di container (mode clab).

    `pattern` = potongan baris perintah untuk menghentikan proses jarak jauh dengan SIGINT
    (pkill -f) agar CSV di-flush; klien ssh/docker baru dihentikan sesudahnya."""

    def __init__(self, name, cmd, log_path, netns=None, ssh=None, docker=None, cwd=None, pattern=None):
        self.name, self.ssh, self.docker, self.pattern = name, ssh, docker, pattern
        self.log = open(log_path, "w")
        if ssh:
            remote = f"cd {shlex.quote(cwd or '.')} && exec {cmd}"
            argv = ["ssh", "-o", "BatchMode=yes", ssh, remote]
        elif docker:
            argv = ["docker", "exec", "-u", f"{os.getuid()}:{os.getgid()}", "-e", "HOME=/tmp", "-w", cwd or ROOT,
                    docker] + shlex.split(cmd)
        else:
            argv = (["ip", "netns", "exec", netns] if netns else []) + shlex.split(cmd)
        self.p = subprocess.Popen(argv, stdout=self.log, stderr=subprocess.STDOUT,
                                  cwd=None if (ssh or docker) else (cwd or ROOT), start_new_session=True)

    def wait(self, timeout):
        try:
            return self.p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            return None

    def remote_sigint(self):
        # "[b]in/companion" tidak cocok dengan baris perintah pkill/sh itu sendiri
        pat = f"[{self.pattern[0]}]{self.pattern[1:]}"
        if self.ssh:
            argv = ["ssh", "-o", "BatchMode=yes", self.ssh, f"pkill -INT -f {shlex.quote(pat)} || true"]
        else:
            argv = ["docker", "exec", self.docker, "pkill", "-INT", "-f", pat]
        subprocess.run(argv, capture_output=True, timeout=15)

    def stop(self, pattern=None):
        self.pattern = self.pattern or pattern
        remote = (self.ssh or self.docker) and self.pattern
        if self.p.poll() is None:
            if remote:
                self.remote_sigint()  # SIGINT ke proses sebenarnya dulu (flush CSV)
            else:
                try:
                    os.killpg(self.p.pid, signal.SIGINT)
                except ProcessLookupError:
                    pass
            if self.wait(5) is None:
                os.killpg(self.p.pid, signal.SIGKILL)
                self.p.wait()
        self.log.close()
        return self.p.returncode


def wait_unix_socket(path, timeout_s, docker=None, proc=None):
    """Tunggu socket Unix dibuat (di container bila `docker`), atau proses pembuatnya keluar."""
    t_end = time.time() + timeout_s
    while time.time() < t_end:
        if docker:
            ok = subprocess.run(["docker", "exec", docker, "test", "-S", path]).returncode == 0
        else:
            ok = os.path.exists(path)
        if ok:
            time.sleep(0.2)  # berkas ada sejak bind(); beri waktu sampai listen()
            return True
        if proc is not None and proc.p.poll() is not None:
            return False
        time.sleep(0.1)
    return False


class Runner:
    def __init__(self, cfg_path):
        self.cfg_path = cfg_path
        self.c = tomllib.load(open(cfg_path, "rb"))
        self.mode = self.c["experiment"]["mode"]
        self.n = self.c["net"]

    # ------------------------------------------------------------ rencana blok
    def plan(self):
        e = self.c["experiment"]
        rng = random.Random(e["seed"])
        combos = [(cf, sc) for cf in e["configs"] for sc in e["scenarios"]]
        rows = []
        for b in range(1, e["blocks"] + 1):
            order = combos[:]
            rng.shuffle(order)
            for pos, (cf, sc) in enumerate(order, 1):
                rows.append({"run_id": f"b{b}-{cf}-{sc}", "block": b, "pos": pos, "config": cf, "scenario": sc})
        d = os.path.join(ROOT, e["runs_dir"])
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "plan.csv"), "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        print(f"{len(rows)} run direncanakan → {d}/plan.csv (seed {e['seed']})")
        return rows

    # ------------------------------------------------------------ pra-run
    def pi(self, cmd, timeout=10):
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", self.n["pi_ssh"], cmd], capture_output=True, text=True, timeout=timeout)
        return r.stdout.strip()

    def _pi_temp(self):
        """Suhu Pi: vcgencmd (butuh grup video) dengan cadangan sensor sysfs thermal_zone0."""
        out = self.pi("vcgencmd measure_temp")
        try:
            return float(out.split("=")[1].rstrip("'C"))
        except IndexError:
            out = self.pi("cat /sys/class/thermal/thermal_zone0/temp")
            if not out.isdigit():
                raise RuntimeError(f"suhu Pi tidak terbaca (vcgencmd: {out!r})")
            return int(out) / 1000.0

    def _pi_throttled(self):
        """Bit throttling awal; gagal-terbaca = kesalahan, bukan diam-diam dianggap 0 (indikator I5)."""
        out = self.pi("vcgencmd get_throttled")
        if "throttled=" not in out:
            raise RuntimeError(f"vcgencmd get_throttled gagal di Pi: {out or 'tanpa keluaran'} "
                               "(biasanya pengguna Pi belum masuk grup video)")
        return out.split("=")[1]

    def preflight(self):
        """Tunggu suhu Pi dalam rentang pilot; catat status throttling awal."""
        if self.mode != "hwil":
            return {"temp_c": None, "throttled": None}
        t = self.c["timing"]
        t_end = time.time() + t["cooldown_timeout_s"]
        while True:
            temp = self._pi_temp()
            thr = self._pi_throttled()
            now_bits = int(thr, 16) & 0xF
            if temp <= t["temp_start_max_c"] and now_bits == 0:
                return {"temp_c": temp, "throttled": thr}
            if time.time() > t_end:
                raise RuntimeError(f"Pi belum siap: suhu {temp} °C, throttled {thr}")
            time.sleep(10)

    def video_src_args(self):
        """Klip rekaman (data utama) atau videotestsrc (hanya pengembangan, [video].testsrc = true)."""
        v = self.c["video"]
        return "--testsrc" if v.get("testsrc", False) else f"--clip {v['clip']}"

    # ------------------------------------------------------------ SITL
    def sitl_paths(self):
        s = self.c["sitl"]
        ap_dir = os.path.normpath(os.path.join(ROOT, s["ardupilot_dir"]))
        return ap_dir, os.path.join(ap_dir, s["binary"]), os.path.join(ap_dir, s["defaults"])

    def start_sitl(self, out):
        """ArduPlane SITL dengan EEPROM bersih di direktori run sendiri (-w), sehingga
        parameter dan misi run sebelumnya tidak terbawa (keadaan awal setara, Subbab 3.6)."""
        s = self.c["sitl"]
        _, binary, defaults = self.sitl_paths()
        wd = os.path.join(out, "sitl")
        os.makedirs(wd, exist_ok=True)
        return Proc("sitl", f"{binary} --model plane --speedup 1 --home {s['home']} -w "
                    f"--defaults {defaults},{os.path.join(ROOT, s['extra_params'])} -I0",
                    f"{out}/sitl.log", cwd=wd)

    # ------------------------------------------------------------ satu run
    def run_one(self, run_id, cfg, scn, out_root, probe_hz=None, measure_s=None, ids_file=None):
        c, n = self.c, self.n
        if self.mode == "clab":
            sys.path.insert(0, os.path.join(ROOT, "emu"))
            import clab  # noqa: E402
            if not clab.healthy():  # mis. setelah PC reboot: container hidup lagi tanpa veth emulator
                raise SystemExit("topologi clab tidak lengkap: jalankan `python3 emu/clab.py up` lalu ulangi")
        out = os.path.join(ROOT, out_root, run_id)
        if os.path.exists(out):
            k = 1
            while os.path.exists(f"{out}.failed-{k}"):
                k += 1
            os.rename(out, f"{out}.failed-{k}")
        os.makedirs(out)
        tm = c["timing"]
        probe_hz = probe_hz or c["probe"]["hz"]
        measure_s = measure_s or tm["measure_s"]
        ids_file = ids_file or c["probe"]["ids_file"]
        n_probes = int(round(probe_hz * measure_s))
        total_s = tm["warmup_s"] + measure_s + tm["drain_s"]
        rtt_ref = c["rate"]["rtt_ref_ms"]
        if cfg in ("B1b", "B2") and rtt_ref <= 0:
            raise SystemExit("rtt_ref_ms belum dikalibrasi (jalankan calib/calib_rttref.py)")
        v = c["video"]
        pre = self.preflight()
        procs, rc = {}, {}
        interrupted = False
        t_start = time.monotonic_ns()
        self.wall_start = time.strftime("%Y-%m-%dT%H:%M:%S%z")  # jam dinding: urutan eksekusi lintas sesi/reboot
        local, clab = self.mode == "local", self.mode == "clab"
        # Tempat proses sisi GCS (ns gcs / container gcs) — mode local: proses biasa
        gcs_kw = {} if local else ({"docker": CLAB["gcs"]} if clab else {"netns": "gcs"})
        try:
            # 1) emulator jaringan
            if local:
                procs["emu"] = Proc("emu", f"{PY} emu/udp_emu.py --listen 127.0.0.1:4500 --upstream 127.0.0.1:{n['quic_port']} "
                                    f"--scenario {scn} --t0-file {out}/t0.json --out {out} --duration-s {total_s + 120}", f"{out}/emu.log")
            else:
                procs["emu"] = Proc("emu", f"{PY} emu/tc_scheduler.py --backend {'clab' if clab else 'netns'} "
                                    f"--scenario {scn} --t0-file {out}/t0.json --out {out} --reset "
                                    f"--limit {n['ul_limit_bytes']} --burst {n['htb_burst']} --dl-rate {n['dl_rate']} "
                                    f"--ul-delay-ms {n['ul_delay_ms']} --dl-delay-ms {n['dl_delay_ms']} --post-s {measure_s + 4} "
                                    f"--wait-t0-s 600", f"{out}/tc.log")
            # 2) SITL ke keadaan awal setara
            s = c["sitl"]
            use_stub = s.get("stub", local)
            if use_stub:
                procs["sitl"] = Proc("sitl", f"{PY} python/sitl_stub.py --port 5762 {s.get('stub_args', '')}", f"{out}/sitl.log")
                time.sleep(0.5)
            else:
                procs["sitl"] = self.start_sitl(out)
                r = subprocess.run([PY, "python/sitl_prepare.py", "--connect", s["connect_prepare"], "--mission", s["mission"],
                                    "--start-after-wp", str(s["start_wp"]), "--out", out], cwd=ROOT, capture_output=True, text=True)
                open(f"{out}/sitl_prepare.log", "w").write(r.stdout + r.stderr)
                if r.returncode:
                    raise RuntimeError("sitl_prepare gagal")
            # 3) PC: logger, decoder, GCS, adapter
            pc_ip = "127.0.0.1" if local else n["pc_local_ip"]
            procs["instr"] = Proc("instr", f"{PY} python/instr_logger.py --bind {pc_ip}:{n['instr_port']} --out {out} "
                                  f"--duration-s {total_s + 120}", f"{out}/instr.log")
            dec_sock = f"/tmp/tb-dec-{os.getpid()}.sock"
            use_dec = v["mode"] == "encoder"
            if use_dec:
                procs["dec"] = Proc("dec", f"{'python3' if clab else PY} python/decoder.py --sock {dec_sock} --out {out} "
                                    f"--fps {v['fps']} --duration-s {total_s + 120}" + (" --save-h264" if v.get("save_received") else ""),
                                    f"{out}/decoder.log",
                                    pattern="python/decoder.py", **gcs_kw)
                # gcs menyambung ke decoder SEKALI saat mulai: tunggu socket benar-benar ada (bukan jeda tetap),
                # mis. GStreamer lambat inisialisasi setelah PC reboot. Gagal → kegagalan prosedur, run dihentikan.
                if not wait_unix_socket(dec_sock, 30, docker=CLAB["gcs"] if clab else None,
                                        proc=procs["dec"]):
                    raise RuntimeError("socket decoder tidak muncul dalam 30 s (lihat decoder.log)")
            gcs_ip = "127.0.0.1" if local else n["gcs_ip"]
            gcs_bin = c["paths"]["gcs_bin"]
            procs["gcs"] = Proc("gcs", f"{gcs_bin} --listen {gcs_ip}:{n['quic_port']} --cert {c['paths']['certs']}/gcs.pem "
                                f"--key {c['paths']['certs']}/gcs.key --probe-ids {ids_file} --probe-hz {probe_hz} "
                                f"--n-probes {n_probes} --warmup-s {tm['warmup_s']} --measure-s {measure_s} --drain-s {tm['drain_s']} "
                                f"--deadline-ms {c['probe']['deadline_ms']} --run-id {run_id} --out {out}"
                                + (f" --dec-sock {dec_sock}" if use_dec else ""), f"{out}/gcs.log", pattern=gcs_bin, **gcs_kw)
            comp_addr = f"127.0.0.1:{n['companion_port']}" if local else f"{n['pi_local_ip']}:{n['companion_port']}"
            procs["adapter"] = Proc("adapter", f"{PY} python/adapter.py --sitl {s['connect_adapter'] if not local else 'tcp:127.0.0.1:5762'} "
                                    f"--bind {pc_ip}:{n['adapter_port']} --companion {comp_addr} --run-id {run_id} --out {out} "
                                    f"--duration-s {total_s + 120}", f"{out}/adapter.log")
            # 4) Pi (atau lokal): monitor, companion, encoder
            treat = f"--treatment {cfg} --rtt-ref-ms {rtt_ref} --inc-rule {c['rate'].get('increase_rule', 'median')} --fps {v['fps']} --gop {v['gop']} --fixed-bps {v['fixed_bps']} " \
                    f"--min-bps {v['min_bps']} --max-bps {v['max_bps']} --video-max-age-ms {v['age_limit_ms']} " \
                    f"--video-max-bytes {v['queue_max_bytes']} --run-id {run_id} --max-duration-s {int(total_s + 100)}"
            if local:
                pout = out
                mon = "companion,encoder.py" if v["mode"] == "encoder" else "companion"
                procs["monitor"] = Proc("monitor", f"{PY} python/monitor.py --procs {mon} --out {pout} --instr {pc_ip}:{n['instr_port']} "
                                        f"--run-id {run_id} --duration-s {total_s + 30}", f"{out}/monitor.log")
                enc_sock = f"/tmp/tb-enc-{os.getpid()}.sock"
                procs["comp"] = Proc("comp", f"{c['paths']['companion_bin']} {treat} --server 127.0.0.1:4500 --ca {c['paths']['certs']}/ca.pem "
                                     f"--adapter {pc_ip}:{n['adapter_port']} --local-bind 127.0.0.1:{n['companion_port']} "
                                     f"--video {v['mode']} --enc-sock {enc_sock} --instr {pc_ip}:{n['instr_port']} --out {pout}",
                                     f"{out}/companion.log")
                if v["mode"] == "encoder":  # encoder GStreamer nyata di PC (pengembangan; data utama di Pi)
                    time.sleep(0.5)
                    procs["enc"] = Proc("enc", f"{PY} python/encoder.py --sock {enc_sock} {self.video_src_args()} "
                                        f"--backend {v['backend']} --width {v['width']} --height {v['height']} --fps {v['fps']} "
                                        f"--gop {v['gop']} --bitrate {v['fixed_bps']} --duration-s {total_s + 60} --out {pout}",
                                        f"{out}/encoder.log")
            else:
                # hwil: Pi lewat SSH; clab: container uav (pengganti Pi, berbagi direktori repo lewat bind mount)
                if clab:
                    pi_kw, pout, comp_bin = {"docker": CLAB["uav"], "cwd": ROOT}, out, c["paths"]["companion_bin"]
                else:
                    pi_kw = {"ssh": n["pi_ssh"], "cwd": n["pi_dir"]}
                    pout, comp_bin = f"{n['pi_dir']}/runs/{run_id}", "bin/companion"
                procs["monitor"] = Proc("monitor", f"python3 python/monitor.py --procs companion,encoder.py --out {pout} "
                                        f"--instr {pc_ip}:{n['instr_port']} --run-id {run_id} --duration-s {total_s + 30}",
                                        f"{out}/monitor.log", pattern="python/monitor.py", **pi_kw)
                procs["comp"] = Proc("comp", f"{comp_bin} {treat} --server {n['gcs_ip']}:{n['quic_port']} --bind {n['pi_test_ip']}:0 "
                                     f"--ca certs/ca.pem --adapter {pc_ip}:{n['adapter_port']} --local-bind {n['pi_local_ip']}:{n['companion_port']} "
                                     f"--video {v['mode']} --enc-sock /tmp/tb-enc.sock --instr {pc_ip}:{n['instr_port']} --out {pout}",
                                     f"{out}/companion.log", pattern=comp_bin, **pi_kw)
                if v["mode"] == "encoder":
                    time.sleep(0.5)
                    procs["enc"] = Proc("enc", f"python3 python/encoder.py --sock /tmp/tb-enc.sock {self.video_src_args()} --backend {v['backend']} "
                                        f"--width {v['width']} --height {v['height']} --fps {v['fps']} --gop {v['gop']} "
                                        f"--bitrate {v['fixed_bps']} --duration-s {total_s + 60} --out {pout}",
                                        f"{out}/encoder.log", pattern="python/encoder.py", **pi_kw)
            # 5) tunggu GCS selesai (t0 + 60 s + drain)
            rc["gcs"] = procs["gcs"].wait(timeout=total_s + 200)
            time.sleep(1.0)
        except KeyboardInterrupt:
            interrupted = True
        finally:
            for k in ["comp", "enc", "monitor", "adapter", "dec", "instr", "emu", "sitl", "gcs"]:
                if k in procs:
                    rc.setdefault(k, procs[k].stop())
            if self.mode == "hwil":
                subprocess.run(["rsync", "-a", f"{n['pi_ssh']}:{n['pi_dir']}/runs/{run_id}/", f"{out}/pi/"], capture_output=True)
        if interrupted:  # dihentikan operator → gagal prosedur, diulang pada `block`/`run` berikutnya
            open(os.path.join(out, "INTERRUPTED"), "w").write(time.strftime("%Y-%m-%d %H:%M:%S\n"))
        self.write_manifest(out, run_id, cfg, scn, pre, rc, t_start, probe_hz, measure_s, ids_file)
        if interrupted:
            raise KeyboardInterrupt
        return out

    def write_manifest(self, out, run_id, cfg, scn, pre, rc, t_start, probe_hz, measure_s, ids_file):
        def cmd(argv):
            try:
                return subprocess.run(argv, capture_output=True, text=True, timeout=5).stdout.strip()
            except (FileNotFoundError, subprocess.TimeoutExpired):
                return None
        m = {
            "run_id": run_id, "config": cfg, "scenario": scn, "mode": self.mode,
            "t_start_ns": t_start, "t_end_ns": time.monotonic_ns(), "exit_codes": rc, "preflight": pre,
            "wall_start": getattr(self, "wall_start", None), "wall_end": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "experiment": self.c, "probe_hz": probe_hz, "measure_s": measure_s,
            "checksums": {**{p: sha256(os.path.join(ROOT, p)) for p in [self.cfg_path, ids_file, self.c["sitl"]["mission"],
                                                                         self.c["sitl"]["extra_params"], "Cargo.lock",
                                                                         self.c["video"]["clip"], self.c["paths"]["gcs_bin"],
                                                                         self.c["paths"]["companion_bin"]]},
                          "arduplane": sha256(self.sitl_paths()[1])},
            "video_source": "videotestsrc" if self.c["video"].get("testsrc") else self.c["video"]["clip"],
            "versions": {"git": cmd(GIT + ["-C", ROOT, "rev-parse", "HEAD"]),
                         # kode testbed belum dikomit/berubah sejak komit → bukan versi beku (Subbab 3.1);
                         # git tidak terbaca (None) dihitung kotor
                         "git_dirty": (lambda o: True if o is None else bool(o))(
                             cmd(GIT + ["-C", ROOT, "status", "--porcelain", "--", "."])),
                         "uname_pc": platform.uname()._asdict(),
                         "rustc": cmd(["rustc", "--version"]), "tc": cmd(["tc", "-V"]),
                         "gst": cmd(["gst-launch-1.0", "--version"]), "python": sys.version,
                         "arduplane_git": cmd(GIT + ["-C", self.sitl_paths()[0], "log", "-1", "--format=%h %s"])},
        }
        if self.mode == "clab":
            m["versions"]["clab_image"] = cmd(["docker", "inspect", "-f", "{{.Image}}", CLAB["uav"]])
        if self.mode == "hwil":
            m["versions"]["pi_uname"] = self.pi("uname -a")
            m["versions"]["pi_gst"] = self.pi("gst-launch-1.0 --version | head -1")
            m["versions"]["pi_os"] = self.pi("cat /etc/os-release | head -2")
        json.dump(m, open(os.path.join(out, "manifest.json"), "w"), indent=1, default=str)

    # ------------------------------------------------------------ batch
    def plan_rows(self, pilot=False):
        e = self.c["experiment"]
        if pilot:
            return e["pilot_dir"], [{"run_id": f"pilot-{cf}-{sc}", "block": "pilot", "config": cf, "scenario": sc}
                                    for cf in e["configs"] for sc in e["scenarios"]]
        plan = os.path.join(ROOT, e["runs_dir"], "plan.csv")
        return e["runs_dir"], (list(csv.DictReader(open(plan))) if os.path.exists(plan) else self.plan())

    @staticmethod
    def run_state(root, run_id):
        """'sah' = selesai dan sah prosedural (termasuk run yang gagal indikator); 'gagal' = gagal prosedur
        atau terputus (diulang); 'belum' = belum dijalankan. Juga jumlah percobaan yang disimpan (.failed-N)."""
        from analysis.validity import check
        d = os.path.join(ROOT, root, run_id)
        tries = len([x for x in os.listdir(os.path.join(ROOT, root)) if x.startswith(run_id + ".failed-")]) \
            if os.path.isdir(os.path.join(ROOT, root)) else 0
        if not os.path.isdir(d):
            return "belum", tries, []
        ok, reasons = check(d)
        return ("sah" if ok else "gagal"), tries + (0 if ok else 1), reasons

    def run_rows(self, rows, root):
        for r in rows:
            state, _, _ = self.run_state(root, r["run_id"])
            if state == "sah":
                continue  # selesai (resume); run yang gagal indikator TIDAK diulang (Subbab 3.6)
            print(f"== {r['run_id']}" + (" (ulang: gagal prosedur sebelumnya)" if state == "gagal" else ""), flush=True)
            t = time.time()
            out = self.run_one(r["run_id"], r["config"], r["scenario"], root)  # run lama → <id>.failed-N
            v = subprocess.run([PY, "-m", "analysis.validity", out], cwd=os.path.join(ROOT, "python"), capture_output=True, text=True)
            print((v.stdout.strip() or v.stderr.strip()) + f"  [{(time.time() - t) / 60:.1f} menit]", flush=True)

    @staticmethod
    def check_frozen(root, rows):
        """Semua run sah harus memakai masukan beku yang sama (Subbab 3.1): konfigurasi, ID probe, misi,
        parameter SITL, biner, klip, ArduPlane, dan komit git. Perbedaan → kelompok terdampak diulang."""
        seen = {}
        dirty = []
        for r in rows:
            m = os.path.join(ROOT, root, r["run_id"], "manifest.json")
            if not os.path.exists(m) or os.path.exists(os.path.join(ROOT, root, r["run_id"], "INTERRUPTED")):
                continue
            mj = json.load(open(m))
            key = dict(mj.get("checksums", {}))
            key["git"] = mj.get("versions", {}).get("git")
            for k, v in key.items():
                seen.setdefault(k, {}).setdefault(str(v), []).append(r["run_id"])
            if mj.get("versions", {}).get("git_dirty", True):
                dirty.append(r["run_id"])
        diff = {k: v for k, v in seen.items() if len(v) > 1}
        if diff:
            print("PERINGATAN: masukan beku BERBEDA antar-run (bandingkan sebelum analisis):")
            for k, v in diff.items():
                print(f"  {k}: " + " | ".join(f"{h[:12]}… ({len(ids)} run, mis. {ids[0]})" for h, ids in v.items()))
        elif seen:
            print("masukan beku identik pada semua run yang sudah ada")
        if dirty:
            print(f"catatan: {len(dirty)} run dibuat dari kode yang belum dikomit (git_dirty) — "
                  f"wajib dikomit + tag freeze sebelum data utama")

    def run_plan(self, pilot=False):
        root, rows = self.plan_rows(pilot)
        self.run_rows(rows, root)

    def run_block(self, block=None):
        root, rows = self.plan_rows()
        blocks = sorted({int(r["block"]) for r in rows})
        if block is None:  # blok pertama yang belum lengkap
            todo = [b for b in blocks if any(self.run_state(root, r["run_id"])[0] != "sah"
                                             for r in rows if int(r["block"]) == b)]
            if not todo:
                print("semua blok selesai dan sah")
                return
            block = todo[0]
        sel = [r for r in rows if int(r["block"]) == int(block)]
        if not sel:
            raise SystemExit(f"blok {block} tidak ada di plan ({blocks})")
        print(f"### blok {block}: {len(sel)} run (Ctrl-C aman: run berjalan ditandai INTERRUPTED dan diulang nanti)", flush=True)
        self.run_rows(sel, root)
        self.status()

    def status(self, pilot=False):
        root, rows = self.plan_rows(pilot)
        n = {"sah": 0, "gagal": 0, "belum": 0}
        dur = []
        cur = None
        for r in rows:
            if r["block"] != cur:
                cur = r["block"]
                print(f"--- blok {cur}")
            state, tries, reasons = self.run_state(root, r["run_id"])
            n[state] += 1
            m = os.path.join(ROOT, root, r["run_id"], "manifest.json")
            if state == "sah" and os.path.exists(m):
                mj = json.load(open(m))
                dur.append((mj["t_end_ns"] - mj["t_start_ns"]) / 60e9)
            extra = f"  percobaan gagal: {tries}" if tries else ""
            why = f"  ({'; '.join(reasons)})" if state == "gagal" else ""
            print(f"  {r['run_id']:14s} {state:5s}{extra}{why}")
        self.check_frozen(root, rows)
        per = sum(dur) / len(dur) if dur else 4.3
        left = n["gagal"] + n["belum"]
        print(f"sah {n['sah']}/{len(rows)}, gagal prosedur {n['gagal']}, belum {n['belum']}; "
              f"± {per:.1f} menit/run → sisa ± {left * per:.0f} menit")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config/experiment.toml")
    ap.add_argument("cmd", choices=["plan", "run", "block", "status", "pilot", "one", "stability", "sitl"])
    ap.add_argument("arg", nargs="?")
    a = ap.parse_args()
    os.chdir(ROOT)
    r = Runner(a.config)
    if a.cmd == "plan":
        r.plan()
    elif a.cmd == "run":
        r.run_plan()
    elif a.cmd == "block":
        r.run_block(a.arg)
    elif a.cmd == "status":
        r.status(pilot=a.arg == "pilot")
    elif a.cmd == "pilot":
        r.run_plan(pilot=True)
    elif a.cmd == "one":
        _b, cf, sc = a.arg.split("-")
        r.run_one(a.arg, cf, sc, r.c["experiment"]["runs_dir"])
    elif a.cmd == "sitl":
        out = os.path.join(ROOT, r.c["experiment"]["runs_dir"], time.strftime("sitl-%Y%m%d-%H%M%S"))
        os.makedirs(out)
        s = r.c["sitl"]
        p = r.start_sitl(out)
        try:
            rc = subprocess.run([PY, "python/sitl_prepare.py", "--connect", s["connect_prepare"], "--mission", s["mission"],
                                 "--start-after-wp", str(s["start_wp"]), "--out", out], cwd=ROOT).returncode
            if rc:
                raise SystemExit("sitl_prepare gagal")
            print(f"SITL siap ({out}); SERIAL1 tcp:5762, SERIAL2 tcp:5763. Ctrl-C untuk berhenti.", flush=True)
            p.p.wait()
        except KeyboardInterrupt:
            pass
        finally:
            p.stop()
    elif a.cmd == "stability":
        st = r.c["stability"]
        r.run_one("stability-B2-M1", "B2", "M1", r.c["experiment"]["runs_dir"], probe_hz=st["probe_hz"],
                  measure_s=st["duration_s"], ids_file=st["ids_file"])


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\ndihentikan (Ctrl-C): run yang sedang berjalan ditandai INTERRUPTED dan akan diulang; "
              "lanjutkan dengan `block` atau `run`", flush=True)
        sys.exit(130)

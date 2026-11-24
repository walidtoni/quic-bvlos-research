"""Jam bersama. `time.monotonic_ns()` di Linux = CLOCK_MONOTONIC, jam yang
sama dengan `tbcore::clock::mono_ns()` pada host yang sama (tanpa time
namespace). Hanya cap waktu dari PC yang boleh saling dikurangkan."""
import time


def mono_ns() -> int:
    return time.monotonic_ns()


def sleep_until_ns(t_ns: int) -> None:
    while True:
        d = t_ns - time.monotonic_ns()
        if d <= 0:
            return
        time.sleep(min(d / 1e9, 0.05) if d > 2_000_000 else d / 1e9)


def graceful_signals():
    """SIGINT/SIGTERM → SystemExit agar blok `finally` menutup dan mem-flush CSV."""
    import signal
    import sys

    def _h(signum, frame):
        sys.exit(0)

    signal.signal(signal.SIGINT, _h)
    signal.signal(signal.SIGTERM, _h)

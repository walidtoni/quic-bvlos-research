"""Uji rumus Subbab 3.7 dengan data buatan yang jawabannya diketahui."""
import math
import types

import numpy as np
import pandas as pd

from analysis import analyze as A
from analysis import metrics as M

NS = 1_000_000_000


def fake_run(tel_rx, tel_ing, t0=100 * NS):
    return types.SimpleNamespace(t0=t0, tel=pd.DataFrame({"rx_ns": tel_rx, "ingress_ns": tel_ing}))


def test_aoi_periodic_ideal():
    # 4 Hz, tunda tetap 50 ms → rerata usia = d + 1/(2f) = 50 + 125 = 175 ms (Subbab 2.2.5)
    t0 = 100 * NS
    ing = np.arange(t0 - 5 * NS, t0 + 70 * NS, NS // 4)
    run = fake_run(ing + 50_000_000, ing, t0)
    assert abs(M.mean_aoi_ms(run, 0, 60) - 175.0) < 0.5


def test_aoi_stale_sample_does_not_update():
    t0 = 10 * NS
    rx = [t0 - NS, t0 + NS, t0 + 2 * NS]
    ing = [t0 - NS, t0 - 3 * NS, t0 + 2 * NS]  # sampel kedua lebih tua → diabaikan
    run = fake_run(rx, ing, t0)
    # u = t0−1 s pada [0,2) s, lalu u = t0+2 s pada [2,3) s
    expect = ((1 + 3) / 2 * 2 + 0.5 * 1) / 3 * 1000
    assert abs(M.mean_aoi_ms(run, 0, 3) - expect) < 1e-6


def test_aoi_undetermined_without_warmup_sample():
    run = fake_run([20 * NS], [19 * NS], t0=10 * NS)
    assert math.isnan(M.mean_aoi_ms(run, 0, 60))


def test_p95_nearest_rank():
    x = list(range(1, 151))  # 150 probe
    assert M.p95_nearest_rank(x) == 143  # ceil(0,95·150) = 143


def test_bounded_rtt_penalty():
    p = pd.DataFrame({"rtt_ms": [80, 2500, None], "status": ["ok", "late", "none"]})
    assert list(M.bounded_rtt(p)) == [80, 2000, 2000]


def test_success_vs_indicator_score():
    # Contoh Subbab 3.7.4: setiap run lulus I2, I4, I5 tetapi gagal I1, I3
    df = pd.DataFrame([{"I1": 0, "I2": 1, "I3": 0, "I4": 1, "I5": 1, "S": 0}] * 5)
    assert A.p_indicator(df) == 60.0 and A.p_success(df) == 0.0


def test_delta_rtt_example():
    assert abs(A.delta_rtt(1000.0, 350.0) - 65.0) < 1e-9  # contoh Subbab 3.7.5
    assert math.isnan(A.delta_rtt(2.0, 1.0))  # lonjakan baseline ≤ ketidakpastian

import numpy as np
import pandas as pd
from scipy import stats


def friedman_block_test(df_m2: pd.DataFrame, metric_col: str, higher_is_better: bool = False) -> dict:
    """
    Uji Friedman per blok (b=5 blok b1..b5, k=4 perlakuan B0, B1a, B1b, B2)
    dengan uji lanjut post-hoc Nemenyi (alpha=0.05, q_0.05 = 2.569 -> CD = 2.10).
    """
    configs = ["B0", "B1a", "B1b", "B2"]
    pivot = df_m2.pivot(index="block", columns="config", values=metric_col)[configs]
    b, k = pivot.shape  # b = 5, k = 4

    # Peringkat per blok: lebih kecil = peringkat 1 (dibalik jika higher_is_better=True)
    ranked_input = -pivot if higher_is_better else pivot
    ranks = ranked_input.rank(axis=1, method="average")
    mean_ranks = ranks.mean(axis=0).to_dict()

    chi2_f, p_val = stats.friedmanchisquare(*[pivot[c].values for c in configs])

    # Nemenyi Critical Difference (alpha=0.05, k=4 -> Studentized range q/sqrt(2) = 2.569)
    q_alpha_nemenyi = 2.569
    cd = q_alpha_nemenyi * np.sqrt(k * (k + 1) / (6.0 * b))  # 2.0976 -> 2.10

    sig_pairs = []
    for i in range(k):
        for j in range(i + 1, k):
            c1, c2 = configs[i], configs[j]
            diff = abs(mean_ranks[c1] - mean_ranks[c2])
            if diff > cd:
                sig_pairs.append((c1, c2, round(float(diff), 3)))

    return {
        "metric": metric_col,
        "b": int(b),
        "k": int(k),
        "df": int(k - 1),
        "chi2_f": round(float(chi2_f), 2),
        "p_value": round(float(p_val), 4),
        "mean_ranks": {c: round(float(mean_ranks[c]), 1) for c in configs},
        "nemenyi_cd": round(float(cd), 2),
        "nemenyi_significant_pairs": sig_pairs,
    }


def clopper_pearson_ci(successes: int, trials: int, alpha: float = 0.05) -> tuple[float, float]:
    """Interval kepercayaan eksak Clopper-Pearson (dalam persen)."""
    low = 0.0 if successes == 0 else stats.beta.ppf(alpha / 2.0, successes, trials - successes + 1)
    high = 1.0 if successes == trials else stats.beta.ppf(1.0 - alpha / 2.0, successes + 1, trials - successes)
    return round(float(low * 100.0), 2), round(float(high * 100.0), 2)


def paired_delta_rtt_and_bootstrap(
    e_b0: np.ndarray,
    e_b2: np.ndarray,
    n_resamples: int = 10_000,
    seed: int = 20261019,
) -> dict:
    """
    Menghitung Delta_RTT global (median), Delta_RTT_r berpasangan per blok,
    serta interval kepercayaan 95% bootstrap.
    """
    delta_global = (np.median(e_b0) - np.median(e_b2)) / np.median(e_b0) * 100.0
    delta_per_block = (e_b0 - e_b2) / e_b0 * 100.0

    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(e_b0), size=(n_resamples, len(e_b0)))
    boot_medians = np.median(delta_per_block[idx], axis=1)
    ci_low, ci_high = np.percentile(boot_medians, [2.5, 97.5])

    return {
        "delta_global_pct": round(float(delta_global), 1),
        "delta_per_block_pct": [round(float(x), 1) for x in delta_per_block],
        "paired_median_pct": round(float(np.median(delta_per_block)), 1),
        "bootstrap_95_ci_pct": (round(float(ci_low), 2), round(float(ci_high), 2)),
    }

def wilcoxon_paired(a, b):
    """Exact two-sided Wilcoxon signed-rank test for paired blocks (n=5)."""
    from scipy.stats import wilcoxon
    res = wilcoxon(np.asarray(a, dtype=float), np.asarray(b, dtype=float),
                   alternative="two-sided", method="exact", zero_method="wilcox")
    return {"statistic": float(res.statistic), "p_value": float(res.pvalue)}


def block_summary(df, value_col, block_col="block", config_col="config"):
    """Median and IQR per configuration across blocks."""
    import pandas as pd
    out = {}
    for cfg, g in df.groupby(config_col):
        s = g[value_col].astype(float)
        out[str(cfg)] = {"n": int(s.size), "median": float(s.median()),
                         "q1": float(s.quantile(0.25)), "q3": float(s.quantile(0.75)),
                         "min": float(s.min()), "max": float(s.max())}
    return out

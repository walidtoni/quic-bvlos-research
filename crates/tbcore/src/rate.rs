//! **Mekanisme A** — adaptasi bitrate video berbasis RTT dengan bantuan status
//! antrean video lokal (Subbab 3.3.2).
//!
//! q_k = max(0, RTT_sm,k − RTT_ref)                                   (3.1)
//! Turun : q_k > 60 ms ATAU umur antrean video > 100 ms pada dua evaluasi
//!         berturut-turut → b_{k+1} = max(0,5; 0,7·b_k) Mbit/s; penghitung reset. (3.2)
//! Naik  : q_k < 20 ms DAN umur antrean video < satu periode frame selama ≥ 1 s
//!         → b_{k+1} = min(2,5; b_k + 0,1) Mbit/s, paling sering sekali per detik. (3.3)
//! RTT tidak tersedia/tidak diperbarui → kenaikan ditahan; sinyal antrean lokal
//! tetap dapat memicu penurunan. Pengendali TIDAK membaca kapasitas, jadwal,
//! atau backlog emulator.
//!
//! Aturan naik (`IncRule`): `All` = rumusan proposal awal (setiap sampel q dalam
//! jendela 1 s < 20 ms, setara maks q < 20 ms). `Median` = aturan yang dipakai
//! (keputusan K2, 2026-11-04, berdasarkan pilot clab): median q dalam jendela 1 s
//! yang sama < 20 ms; syarat umur video tetap per sampel.
//! Alasan varian: GOP 1 s menaruh satu lonjakan I-frame (q ≈ 14–30 ms) di setiap
//! jendela, sehingga `All` praktis menuntut video tanpa I-frame.

use std::collections::VecDeque;

#[derive(Clone, Debug)]
pub struct RateCfg {
    pub enabled: bool,
    pub rtt_ref_ms: f64,
    pub q_high_ms: f64,
    pub q_low_ms: f64,
    pub age_high_ms: f64,
    /// Satu periode frame (33,3 ms untuk 30 fps; 66,7 ms untuk 15 fps).
    pub age_low_ms: f64,
    pub min_bps: f64,
    pub max_bps: f64,
    pub fixed_bps: f64,
    pub dec_factor: f64,
    pub inc_bps: f64,
    pub high_evals: u32,
    pub low_hold_ms: f64,
    pub inc_interval_ms: f64,
    pub inc_rule: IncRule,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum IncRule {
    All,
    Median,
}

impl std::str::FromStr for IncRule {
    type Err = String;
    fn from_str(s: &str) -> Result<Self, String> {
        match s {
            "all" => Ok(IncRule::All),
            "median" => Ok(IncRule::Median),
            _ => Err(format!("aturan naik tidak dikenal: {s} (all|median)")),
        }
    }
}

impl IncRule {
    pub fn name(self) -> &'static str {
        match self {
            IncRule::All => "all",
            IncRule::Median => "median",
        }
    }
}

impl RateCfg {
    pub fn proposal_default(enabled: bool, rtt_ref_ms: f64, fps: f64) -> Self {
        RateCfg {
            enabled,
            rtt_ref_ms,
            q_high_ms: 60.0,
            q_low_ms: 20.0,
            age_high_ms: 100.0,
            age_low_ms: 1000.0 / fps,
            min_bps: 0.5e6,
            max_bps: 2.5e6,
            fixed_bps: 2.5e6,
            dec_factor: 0.7,
            inc_bps: 0.1e6,
            high_evals: 2,
            low_hold_ms: 1000.0,
            inc_interval_ms: 1000.0,
            inc_rule: IncRule::Median,
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Action {
    Hold,
    Decrease,
    Increase,
    Fixed,
}

impl Action {
    pub fn name(self) -> &'static str {
        match self {
            Action::Hold => "hold",
            Action::Decrease => "dec",
            Action::Increase => "inc",
            Action::Fixed => "fixed",
        }
    }
}

#[derive(Clone, Copy, Debug)]
pub struct Decision {
    pub target_bps: f64,
    pub q_ms: Option<f64>,
    pub action: Action,
    pub high_cond: bool,
    pub low_cond: bool,
}

pub struct RateController {
    pub cfg: RateCfg,
    target: f64,
    high_count: u32,
    low_since_ms: Option<f64>,
    last_inc_ms: Option<f64>,
    /// IncRule::Median: (t, q) evaluasi berturut-turut tanpa kondisi tinggi,
    /// dengan RTT segar dan umur video rendah.
    win: VecDeque<(f64, f64)>,
}

impl RateController {
    pub fn new(cfg: RateCfg) -> Self {
        let target = if cfg.enabled { cfg.max_bps } else { cfg.fixed_bps };
        RateController { cfg, target, high_count: 0, low_since_ms: None, last_inc_ms: None, win: VecDeque::new() }
    }

    pub fn target_bps(&self) -> f64 {
        self.target
    }

    /// Dipanggil setiap 200 ms. `rtt_sm_ms` = RTT transport yang dihaluskan
    /// (quiche `PathStats::rtt`); `rtt_fresh` = ada sampel RTT baru sejak
    /// evaluasi sebelumnya.
    pub fn evaluate(&mut self, now_ms: f64, rtt_sm_ms: Option<f64>, rtt_fresh: bool, video_age_ms: f64) -> Decision {
        let q = match (rtt_sm_ms, rtt_fresh) {
            (Some(r), true) => Some((r - self.cfg.rtt_ref_ms).max(0.0)),
            _ => None,
        };
        if !self.cfg.enabled {
            return Decision { target_bps: self.target, q_ms: q, action: Action::Fixed, high_cond: false, low_cond: false };
        }
        let high = q.map(|v| v > self.cfg.q_high_ms).unwrap_or(false) || video_age_ms > self.cfg.age_high_ms;
        let low = match self.cfg.inc_rule {
            IncRule::All => q.map(|v| v < self.cfg.q_low_ms).unwrap_or(false) && video_age_ms < self.cfg.age_low_ms,
            IncRule::Median => match q {
                Some(v) if !high && video_age_ms < self.cfg.age_low_ms => {
                    // jendela yang sama dengan `All`: sampel pada [t − 1 s, t]
                    self.win.push_back((now_ms, v));
                    while self.win.front().map(|f| now_ms - f.0 > self.cfg.low_hold_ms + 1e-6).unwrap_or(false) {
                        self.win.pop_front();
                    }
                    median(self.win.iter().map(|w| w.1)) < self.cfg.q_low_ms
                }
                _ => {
                    self.win.clear();
                    false
                }
            },
        };

        let mut action = Action::Hold;
        if high {
            self.high_count += 1;
            self.low_since_ms = None;
            if self.high_count >= self.cfg.high_evals {
                self.target = (self.target * self.cfg.dec_factor).max(self.cfg.min_bps);
                self.high_count = 0;
                action = Action::Decrease;
            }
        } else {
            self.high_count = 0;
            if low {
                let since = *self.low_since_ms.get_or_insert(now_ms);
                let interval_ok = self.last_inc_ms.map(|t| now_ms - t >= self.cfg.inc_interval_ms - 1e-6).unwrap_or(true);
                if now_ms - since >= self.cfg.low_hold_ms - 1e-6 && interval_ok && self.target < self.cfg.max_bps {
                    self.target = (self.target + self.cfg.inc_bps).min(self.cfg.max_bps);
                    self.last_inc_ms = Some(now_ms);
                    action = Action::Increase;
                }
            } else {
                self.low_since_ms = None;
            }
        }
        Decision { target_bps: self.target, q_ms: q, action, high_cond: high, low_cond: low }
    }
}

fn median(it: impl Iterator<Item = f64>) -> f64 {
    let mut v: Vec<f64> = it.collect();
    if v.is_empty() {
        return f64::INFINITY;
    }
    v.sort_by(|a, b| a.partial_cmp(b).unwrap());
    let n = v.len();
    if n % 2 == 1 { v[n / 2] } else { 0.5 * (v[n / 2 - 1] + v[n / 2]) }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn ctl() -> RateController {
        RateController::new(RateCfg::proposal_default(true, 70.0, 30.0))  // aturan naik: Median
    }

    #[test]
    fn decrease_needs_two_consecutive_high_evals() {
        let mut c = ctl();
        let d1 = c.evaluate(0.0, Some(200.0), true, 0.0);
        assert_eq!(d1.action, Action::Hold);
        let d2 = c.evaluate(200.0, Some(200.0), true, 0.0);
        assert_eq!(d2.action, Action::Decrease);
        assert!((d2.target_bps - 1.75e6).abs() < 1.0);
    }

    #[test]
    fn four_decreases_reach_floor_region() {
        // Subbab 3.3.2: tiga dan empat penurunan → ≈0,858 dan 0,600 Mbit/s.
        let mut c = ctl();
        let mut t = 0.0;
        let mut n = 0;
        while n < 4 {
            if c.evaluate(t, Some(300.0), true, 0.0).action == Action::Decrease {
                n += 1;
                if n == 3 {
                    assert!((c.target_bps() - 0.8575e6).abs() < 1e3);
                }
            }
            t += 200.0;
        }
        assert!((c.target_bps() - 0.60025e6).abs() < 1e3);
        assert!((t - 1600.0).abs() < 1e-9, "4 keputusan × 0,4 s = 1,6 s");
        for _ in 0..10 {
            c.evaluate(t, Some(300.0), true, 0.0);
            t += 200.0;
        }
        assert_eq!(c.target_bps(), 0.5e6, "batas bawah 0,5 Mbit/s");
    }

    #[test]
    fn increase_after_one_second_low_then_once_per_second() {
        let mut c = ctl();
        for k in 0..2 {
            c.evaluate(k as f64 * 200.0, Some(300.0), true, 0.0);
        }
        let base = c.target_bps();
        let mut incs = vec![];
        for k in 0..=25 {
            let t = 1000.0 + k as f64 * 200.0;
            if c.evaluate(t, Some(75.0), true, 10.0).action == Action::Increase {
                incs.push(t);
            }
        }
        assert_eq!(incs[0], 2000.0, "naik pertama setelah kondisi rendah bertahan 1 s");
        assert!(incs.windows(2).all(|w| w[1] - w[0] >= 1000.0));
        assert!((c.target_bps() - (base + incs.len() as f64 * 0.1e6)).abs() < 1.0);
    }

    #[test]
    fn stale_rtt_blocks_increase_but_local_queue_can_decrease() {
        let mut c = ctl();
        c.evaluate(0.0, Some(300.0), true, 0.0);
        c.evaluate(200.0, Some(300.0), true, 0.0);
        let after = c.target_bps();
        for k in 0..20 {
            let d = c.evaluate(400.0 + k as f64 * 200.0, Some(70.0), false, 0.0);
            assert_ne!(d.action, Action::Increase);
        }
        assert_eq!(c.target_bps(), after);
        c.evaluate(5000.0, None, false, 150.0);
        let d = c.evaluate(5200.0, None, false, 150.0);
        assert_eq!(d.action, Action::Decrease);
    }

    fn ctl_rule(rule: IncRule) -> RateController {
        let mut cfg = RateCfg::proposal_default(true, 70.0, 30.0);
        cfg.inc_rule = rule;
        RateController::new(cfg)
    }

    /// Turunkan ke 1,75 Mbit/s, lalu jalankan q (di atas RTT_ref) per 200 ms; kembalikan waktu naik.
    fn incs_after_drop(c: &mut RateController, q: impl Fn(usize) -> f64, n: usize) -> Vec<f64> {
        c.evaluate(0.0, Some(300.0), true, 0.0);
        c.evaluate(200.0, Some(300.0), true, 0.0);
        (0..n)
            .filter_map(|k| {
                let t = 400.0 + k as f64 * 200.0;
                (c.evaluate(t, Some(70.0 + q(k)), true, 10.0).action == Action::Increase).then_some(t)
            })
            .collect()
    }

    #[test]
    fn median_rule_equals_all_rule_without_spikes() {
        let a = incs_after_drop(&mut ctl_rule(IncRule::All), |_| 5.0, 40);
        let m = incs_after_drop(&mut ctl_rule(IncRule::Median), |_| 5.0, 40);
        assert_eq!(a, m);
        assert_eq!(a[0], 1400.0, "jendela 1 s penuh (6 sampel) sebelum naik pertama");
    }

    #[test]
    fn iframe_spike_each_second_blocks_all_rule_not_median() {
        // Pola terukur pada pilot clab: satu sampel q ≈ 25 ms per detik (I-frame, GOP 1 s).
        let spike = |k: usize| if k % 5 == 3 { 25.0 } else { 3.0 };
        let a = incs_after_drop(&mut ctl_rule(IncRule::All), spike, 50);
        let m = incs_after_drop(&mut ctl_rule(IncRule::Median), spike, 50);
        assert!(a.is_empty(), "aturan proposal tidak pernah naik: {a:?}");
        assert_eq!(m.len(), 8, "median naik sekali per detik sampai batas atas: {m:?}");
        assert!(m.windows(2).all(|w| w[1] - w[0] >= 1000.0));
        assert_eq!(m[0], 1400.0);
    }

    #[test]
    fn median_rule_holds_when_queue_persists() {
        // Mayoritas sampel ≥ 20 ms → median tinggi → tidak naik (dan belum memicu turun).
        let m = incs_after_drop(&mut ctl_rule(IncRule::Median), |k| if k % 5 == 0 { 5.0 } else { 30.0 }, 50);
        assert!(m.is_empty(), "{m:?}");
    }

    #[test]
    fn median_window_cleared_by_high_and_stale_rtt() {
        let mut c = ctl_rule(IncRule::Median);
        let mut ev = |k: u32, rtt: f64, fresh: bool| c.evaluate(k as f64 * 200.0, Some(rtt), fresh, 0.0);
        ev(0, 300.0, true);
        assert_eq!(ev(1, 300.0, true).action, Action::Decrease);
        for k in 2..6 {
            ev(k, 72.0, true);
        }
        // satu evaluasi tinggi (q > 60 ms, belum dua berturut-turut) mengosongkan jendela
        assert!(ev(6, 200.0, true).high_cond);
        let incs: Vec<u32> = (7..15).filter(|&k| ev(k, 72.0, true).action == Action::Increase).collect();
        assert_eq!(incs, vec![12], "jendela baru mulai di k=7 (1400 ms), naik pertama 1 s kemudian");
        // RTT basi: kenaikan ditahan, jendela dikosongkan seperti aturan proposal
        for k in 15..25 {
            assert_ne!(ev(k, 72.0, false).action, Action::Increase);
        }
        let incs: Vec<u32> = (25..35).filter(|&k| ev(k, 72.0, true).action == Action::Increase).collect();
        assert_eq!(incs[0], 30, "setelah RTT basi jendela diisi ulang dari k=25");
    }

    #[test]
    fn fixed_mode_never_changes() {
        let mut c = RateController::new(RateCfg::proposal_default(false, 70.0, 30.0));
        for k in 0..50 {
            let d = c.evaluate(k as f64 * 200.0, Some(1000.0), true, 500.0);
            assert_eq!(d.action, Action::Fixed);
        }
        assert_eq!(c.target_bps(), 2.5e6);
    }
}

//! Akses langsung ke `CLOCK_MONOTONIC` Linux.
//!
//! `std::time::Instant` memakai jam yang sama tetapi tidak mengekspos nilai
//! mentahnya. Nilai mentah diperlukan agar cap waktu dari proses berbeda di PC
//! (adapter Python `time.monotonic_ns()`, GCS Rust, penjadwal `tc`) dapat
//! dikurangkan langsung (Subbab 3.5). Jam Raspberry Pi 4 TIDAK PERNAH
//! dikurangkan dari jam PC; nilai dari Pi hanya dipakai untuk durasi internal.

#[repr(C)]
struct Timespec {
    tv_sec: i64,
    tv_nsec: i64,
}

extern "C" {
    fn clock_gettime(clk_id: i32, tp: *mut Timespec) -> i32;
}

const CLOCK_MONOTONIC: i32 = 1;

/// Waktu monotonik dalam nanodetik.
pub fn mono_ns() -> u64 {
    let mut ts = Timespec { tv_sec: 0, tv_nsec: 0 };
    // SAFETY: pointer valid ke struct lokal dengan tata letak `struct timespec`
    // 64-bit (x86-64 dan aarch64 Linux).
    let rc = unsafe { clock_gettime(CLOCK_MONOTONIC, &mut ts) };
    assert_eq!(rc, 0, "clock_gettime(CLOCK_MONOTONIC) gagal");
    ts.tv_sec as u64 * 1_000_000_000 + ts.tv_nsec as u64
}

pub fn mono_ms_f64() -> f64 {
    mono_ns() as f64 / 1e6
}

#[cfg(test)]
mod tests {
    #[test]
    fn monotonic_non_decreasing() {
        let a = super::mono_ns();
        let b = super::mono_ns();
        assert!(b >= a);
        assert!(a > 0);
    }
}

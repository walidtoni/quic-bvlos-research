//! Utilitas sistem kecil tanpa crate eksternal: poll(2), urandom, argumen CLI.

use std::collections::HashMap;
use std::os::fd::RawFd;

#[repr(C)]
struct PollFd {
    fd: i32,
    events: i16,
    revents: i16,
}

extern "C" {
    fn poll(fds: *mut PollFd, nfds: u64, timeout: i32) -> i32;
}

const POLLIN: i16 = 0x001;

/// Menunggu salah satu fd siap dibaca, paling lama `timeout_ms`.
/// Mengembalikan vektor boolean `readable` sesuai urutan `fds`.
pub fn poll_readable(fds: &[RawFd], timeout_ms: i32) -> Vec<bool> {
    let mut v: Vec<PollFd> = fds.iter().map(|&fd| PollFd { fd, events: POLLIN, revents: 0 }).collect();
    // SAFETY: buffer valid sepanjang panggilan; nfds sesuai panjang buffer.
    let rc = unsafe { poll(v.as_mut_ptr(), v.len() as u64, timeout_ms) };
    if rc <= 0 {
        return vec![false; fds.len()];
    }
    v.iter().map(|p| p.revents != 0).collect()
}

pub fn urandom(n: usize) -> Vec<u8> {
    use std::io::Read;
    let mut b = vec![0u8; n];
    std::fs::File::open("/dev/urandom").and_then(|mut f| f.read_exact(&mut b)).expect("baca /dev/urandom");
    b
}

/// Argumen bentuk `--kunci nilai` dan `--flag`.
pub struct Args {
    map: HashMap<String, String>,
}

impl Args {
    pub fn from_env() -> Self {
        let v: Vec<String> = std::env::args().skip(1).collect();
        let mut map = HashMap::new();
        let mut i = 0;
        while i < v.len() {
            if let Some(k) = v[i].strip_prefix("--") {
                if i + 1 < v.len() && !v[i + 1].starts_with("--") {
                    map.insert(k.to_string(), v[i + 1].clone());
                    i += 2;
                } else {
                    map.insert(k.to_string(), "true".to_string());
                    i += 1;
                }
            } else {
                i += 1;
            }
        }
        Args { map }
    }
    pub fn get(&self, k: &str) -> Option<&str> {
        self.map.get(k).map(|s| s.as_str())
    }
    pub fn req(&self, k: &str) -> String {
        self.get(k).unwrap_or_else(|| panic!("argumen --{k} wajib diisi")).to_string()
    }
    pub fn or(&self, k: &str, d: &str) -> String {
        self.get(k).unwrap_or(d).to_string()
    }
    pub fn f64_or(&self, k: &str, d: f64) -> f64 {
        self.get(k).map(|s| s.parse().unwrap_or_else(|_| panic!("--{k} harus angka"))).unwrap_or(d)
    }
    pub fn u64_or(&self, k: &str, d: u64) -> u64 {
        self.get(k).map(|s| s.parse().unwrap_or_else(|_| panic!("--{k} harus bilangan bulat"))).unwrap_or(d)
    }
    pub fn flag(&self, k: &str) -> bool {
        self.get(k) == Some("true")
    }
}

/// Escape minimal untuk string JSON.
pub fn json_str(s: &str) -> String {
    let mut o = String::with_capacity(s.len() + 2);
    o.push('"');
    for c in s.chars() {
        match c {
            '"' => o.push_str("\\\""),
            '\\' => o.push_str("\\\\"),
            '\n' => o.push_str("\\n"),
            c => o.push(c),
        }
    }
    o.push('"');
    o
}

//! Empat konfigurasi perlakuan (Tabel 3.2) dan dua skenario (Tabel 3.3).

use std::fmt;
use std::str::FromStr;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Policy {
    /// Mekanisme P tidak aktif: unit dipilih menurut waktu masuk paling awal.
    Fifo,
    /// Mekanisme P aktif: COMMAND_ACK > telemetri > video.
    Priority,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum RateMode {
    /// Mekanisme A tidak aktif: bitrate tetap.
    Fixed,
    /// Mekanisme A aktif: adaptasi berbasis RTT.
    Adaptive,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Treatment {
    B0,
    B1a,
    B1b,
    B2,
}

impl Treatment {
    pub fn policy(self) -> Policy {
        match self {
            Treatment::B1a | Treatment::B2 => Policy::Priority,
            _ => Policy::Fifo,
        }
    }
    pub fn rate_mode(self) -> RateMode {
        match self {
            Treatment::B1b | Treatment::B2 => RateMode::Adaptive,
            _ => RateMode::Fixed,
        }
    }
    pub fn code(self) -> u8 {
        match self {
            Treatment::B0 => 0,
            Treatment::B1a => 1,
            Treatment::B1b => 2,
            Treatment::B2 => 3,
        }
    }
    pub fn from_code(c: u8) -> Option<Self> {
        Some(match c {
            0 => Treatment::B0,
            1 => Treatment::B1a,
            2 => Treatment::B1b,
            3 => Treatment::B2,
            _ => return None,
        })
    }
}

impl FromStr for Treatment {
    type Err = String;
    fn from_str(s: &str) -> Result<Self, Self::Err> {
        match s.to_ascii_uppercase().as_str() {
            "B0" => Ok(Treatment::B0),
            "B1A" => Ok(Treatment::B1a),
            "B1B" => Ok(Treatment::B1b),
            "B2" => Ok(Treatment::B2),
            _ => Err(format!("konfigurasi tidak dikenal: {s} (B0|B1a|B1b|B2)")),
        }
    }
}

impl fmt::Display for Treatment {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        let s = match self {
            Treatment::B0 => "B0",
            Treatment::B1a => "B1a",
            Treatment::B1b => "B1b",
            Treatment::B2 => "B2",
        };
        f.write_str(s)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn factorial_mapping() {
        assert_eq!(Treatment::B0.policy(), Policy::Fifo);
        assert_eq!(Treatment::B0.rate_mode(), RateMode::Fixed);
        assert_eq!(Treatment::B1a.policy(), Policy::Priority);
        assert_eq!(Treatment::B1a.rate_mode(), RateMode::Fixed);
        assert_eq!(Treatment::B1b.policy(), Policy::Fifo);
        assert_eq!(Treatment::B1b.rate_mode(), RateMode::Adaptive);
        assert_eq!(Treatment::B2.policy(), Policy::Priority);
        assert_eq!(Treatment::B2.rate_mode(), RateMode::Adaptive);
        for t in [Treatment::B0, Treatment::B1a, Treatment::B1b, Treatment::B2] {
            assert_eq!(Treatment::from_code(t.code()), Some(t));
            assert_eq!(t.to_string().parse::<Treatment>().unwrap(), t);
        }
    }
}

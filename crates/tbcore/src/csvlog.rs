//! Penulis CSV sederhana berpenyangga. Setiap berkas memiliki header tetap
//! sesuai Tabel 3.6 proposal sehingga skrip analisis tidak bergantung pada
//! urutan kolom yang berubah-ubah.

use std::fs::File;
use std::io::{BufWriter, Write};
use std::path::Path;

pub struct Csv {
    w: BufWriter<File>,
    ncol: usize,
}

impl Csv {
    pub fn create(path: &Path, header: &[&str]) -> std::io::Result<Self> {
        if let Some(dir) = path.parent() {
            std::fs::create_dir_all(dir)?;
        }
        let mut w = BufWriter::with_capacity(1 << 16, File::create(path)?);
        writeln!(w, "{}", header.join(","))?;
        Ok(Csv { w, ncol: header.len() })
    }

    /// Menulis satu baris. Jumlah kolom diperiksa saat debug.
    pub fn row(&mut self, fields: &[String]) {
        debug_assert_eq!(fields.len(), self.ncol, "jumlah kolom CSV tidak sesuai header");
        let _ = writeln!(self.w, "{}", fields.join(","));
    }

    pub fn flush(&mut self) {
        let _ = self.w.flush();
    }
}

impl Drop for Csv {
    fn drop(&mut self) {
        let _ = self.w.flush();
    }
}

/// Makro bantu: `row!(csv, a, b, c)` mengubah setiap argumen menjadi String.
#[macro_export]
macro_rules! row {
    ($csv:expr, $($x:expr),+ $(,)?) => {
        $csv.row(&[$(format!("{}", $x)),+])
    };
}

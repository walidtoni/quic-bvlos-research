| Konfigurasi | Skenario | n | S lulus | P_berhasil | P_indikator | I1 | I2 | I3 | I4 | I5 | median P95 (ms) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| B0 | M1 | 5 | 5/5 | 100% | 100% | 5 | 5 | 5 | 5 | 5 | 132.0 |
| B0 | M2 | 5 | 0/5 | 0% | 20% | 0 | 0 | 0 | 0 | 5 | 2000.0 |
| B1a | M1 | 5 | 5/5 | 100% | 100% | 5 | 5 | 5 | 5 | 5 | 126.3 |
| B1a | M2 | 5 | 0/5 | 0% | 24% | 0 | 1 | 0 | 0 | 5 | 1969.4 |
| B1b | M1 | 5 | 5/5 | 100% | 100% | 5 | 5 | 5 | 5 | 5 | 127.4 |
| B1b | M2 | 5 | 0/5 | 0% | 60% | 0 | 5 | 0 | 5 | 5 | 1056.3 |
| B2 | M1 | 5 | 4/5 | 80% | 96% | 4 | 5 | 5 | 5 | 5 | 136.4 |
| B2 | M2 | 5 | 0/5 | 0% | 60% | 0 | 5 | 0 | 5 | 5 | 875.2 |

Reduksi lonjakan ΔRTT terhadap B0 (Pers. 3.16): B1a = 1.8%, B1b = 50.9%, B2 = 59.4%

Analisis tambahan M2 (deskriptif; tidak mengubah S, jendela utama I1/I3 tetap 10–40 s):

| Konfigurasi | I1 lulus 15–40 s | I3 lulus 15–40 s | median P95 15–40 s (ms) | median AoI 15–40 s (ms) | median P95 ACK diterima 10–40 s (ms) | median timeout 10–40 s |
|---|---|---|---|---|---|---|
| B0 | 0/5 | 0/5 | 2000.0 | 3274.9 | 1977.1 | 46% |
| B1a | 0/5 | 0/5 | 2000.0 | 1772.7 | 1790.3 | 5% |
| B1b | 0/5 | 5/5 | 227.7 | 198.0 | 1056.3 | 0% |
| B2 | 0/5 | 5/5 | 219.7 | 198.3 | 875.2 | 0% |

B0 tersensor pada D = 2.000 ms bila banyak timeout → ΔRTT konservatif (Subbab 3.7.5).

# Dokumen uji sintetis — 6 sektor Annex I CBAM

Dibuat oleh `backend/tests/bench/cbam_docs.py` (`python -m tests.bench.cbam_docs ../docs/dokumen-uji-cbam`).
Semua nama, alamat, nomor, dan angka **fiktif**. Periode: Maret 2026.

Cara uji: daftarkan perusahaan dengan sektor dan produk (kode + kode CN) di bawah, unggah kelima PDF
sekaligus tanpa memilih kategori, ajukan, setujui (admin peninjau), lalu jalankan kalkulasi.

| Folder | Perusahaan | Produk (kode · CN) | Sumber emisi khas | Hasil batas CBAM* |
|---|---|---|---|---|
| `baja/` | PT Baja Uji Nusantara | HRC · 7208 51 20, WR · 7213 91 10 | kokas & elektroda grafit, prekursor pig iron India | SEE 1,367 t/t · tidak langsung tidak dihitung |
| `semen/` | PT Semen Uji Perkasa | KLINKER · 2523 10 00 | kalsinasi CaCO3, bahan baku bukan Annex I | SEE 0,637 t/t · tidak langsung dihitung |
| `aluminium/` | PT Aluminium Uji Smelter | INGOT · 7601 10 00 | anoda karbon, PFC (CF4, C2F6), alumina | SEE 1,819 t/t · tidak langsung tidak dihitung |
| `pupuk/` | PT Pupuk Uji Nitrogen | AN · 3102 30 10 | N2O asam nitrat, prekursor amonia Malaysia | SEE 1,246 t/t · tidak langsung dihitung |
| `hidrogen/` | PT Hidrogen Uji Energi | H2 · 2804 10 00 | neraca karbon gas alam (SMR) | SEE 8,570 t/t · tidak langsung tidak dihitung |
| `listrik/` | PT Pembangkit Uji Daya | LISTRIK · 2716 00 00 (MWh) | neraca karbon batubara PLTU | SEE 1,077 t/MWh |

\* Faktor emisi bawaan, GWP AR5, alokasi massa. Setiap set berisi: tagihan PLN, faktur BBM, laporan produksi,
neraca bahan proses, dan dokumen material (sertifikat prekursor atau faktur bahan baku).

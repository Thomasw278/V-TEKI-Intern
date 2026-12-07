/** Sektor usaha perusahaan (label profil). Perhitungan mengikuti sektor hasil deteksi kode CN produk; bila berbeda,
 * profil menampilkan peringatan. Nilai tersimpan = label Indonesia. */
export const COMPANY_SECTORS: [string, string][] = [
  // enam sektor Annex I Reg. (EU) 2023/956 lebih dulu; sawit tetap didukung sebagai pelaporan sukarela
  ["Besi & baja", "Iron & steel"], ["Semen", "Cement"], ["Aluminium", "Aluminium"], ["Pupuk", "Fertiliser"],
  ["Hidrogen", "Hydrogen"], ["Listrik", "Electricity"],
  ["Kelapa sawit (CPO/PKO)", "Palm oil (CPO/PKO) — voluntary"], ["Lainnya", "Other"],
];

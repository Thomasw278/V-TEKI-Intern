"""Terjemahan pesan backend ke bahasa Inggris (frontend mengirim `Accept-Language: en`).

Logika inti tetap menulis pesan dalam bahasa Indonesia. Lapisan ini menerjemahkan string yang
dikenal di respons JSON (judul isu, catatan ekstraksi, nama kategori, pesan error, dll.) saat
pengguna memilih bahasa Inggris. Data milik pengguna (nama perusahaan, nama berkas, nilai field)
tidak pernah diubah: hanya string yang cocok persis dengan kamus/pola di bawah yang diterjemahkan.
"""
from __future__ import annotations

import json
import re
from contextvars import ContextVar

# Bahasa permintaan aktif. Dipakai untuk data katalog yang punya terjemahan tersimpan di database
# (nama/deskripsi jenis dokumen buatan superadmin), yang tidak bisa dicocokkan dengan kamus di bawah.
LANG: ContextVar[str] = ContextVar("karbonlens_lang", default="id")


def is_en() -> bool:
    return LANG.get() == "en"

# ------------------------------------------------------------------ frasa tetap
EXACT: dict[str, str] = {
    # kategori dokumen
    "Pasokan material": "Material supply",
    "Energi & listrik": "Energy & electricity",
    "BBM energi fosil": "Fossil fuel",
    "Pupuk aplikasi kebun": "Fertiliser application",
    "Lahan kebun & panen": "Plantation land & harvest",
    "Pabrik & produksi": "Mill & production",
    "Limbah cair (POME)": "Wastewater (POME)",
    "Transportasi & logistik": "Transport & logistics",
    "Limbah padat & B3": "Solid & hazardous waste",
    "Air & bukti pendukung": "Water & supporting evidence",
    "Prekursor / hulu": "Precursors / upstream",
    "Scope 1 · N2O": "Scope 1 · N2O",
    "Scope 1 · lahan": "Scope 1 · land",
    "Pembagi SEE": "SEE denominator",
    "Scope 1 · CH4": "Scope 1 · CH4",
    "Hulu / hilir": "Upstream / downstream",
    "Pemeriksa silang": "Cross-check",
    "Hulu": "Upstream",
    "Faktur pembelian, surat jalan, sertifikat pemasok dengan nilai SEE.": "Purchase invoices, delivery notes, supplier certificates with SEE values.",
    "Tagihan PLN, catatan meter genset, catatan penjualan listrik.": "PLN bills, genset meter logs, electricity sales records.",
    "Faktur solar, stok BBM, log genset dan kendaraan.": "Diesel invoices, fuel stock, genset and vehicle logs.",
    "Faktur pupuk, rekap aplikasi per blok, tandan kosong.": "Fertiliser invoices, application per block, empty fruit bunches.",
    "Master blok tanam, rekap panen TBS, data jenis tanah.": "Block master data, FFB harvest summary, soil type data.",
    "Rekap produksi, tiket timbangan, laporan harian pabrik.": "Production summary, weighbridge tickets, daily mill reports.",
    "Log volume POME, laporan lab COD, catatan biogas.": "POME volume logs, COD lab reports, biogas records.",
    "Surat jalan, manifest, invoice ekspedisi.": "Delivery notes, manifests, freight invoices.",
    "Manifest B3, neraca limbah, berita acara pengolahan.": "Hazardous waste manifests, waste balance, treatment reports.",
    "Meter air, izin pengambilan air, laporan lab.": "Water meters, abstraction permits, lab reports.",
    # field
    "Nama material": "Material name", "Kuantitas": "Quantity", "Pemasok": "Supplier", "Negara asal": "Country of origin",
    "SEE pemasok": "Supplier SEE", "kWh dibeli": "kWh purchased", "Bulan tagihan": "Billing month", "kWh dijual": "kWh sold",
    "ID pelanggan": "Customer ID", "Jenis BBM": "Fuel type", "Volume": "Volume", "Penggunaan": "Usage",
    "Kuantitas BBM": "Fuel quantity",
    "Jenis pupuk": "Fertiliser type", "Massa pupuk": "Fertiliser mass", "Kadar N": "N content",
    "Pupuk organik (tankos)": "Organic fertiliser (EFB)", "Kadar N organik": "Organic N content", "Blok": "Block",
    "Luas": "Area", "Jenis tanah": "Soil type", "TBS dipanen": "FFB harvested", "Tahun tanam": "Planting year",
    "TBS diolah": "FFB processed", "Kode produk lain": "Other product code", "Tonase produk lain": "Other product tonnage",
    "Volume POME": "POME volume", "COD masuk": "COD inlet", "COD keluar": "COD outlet", "Biogas tertangkap": "Biogas captured",
    "Fraksi CH4 biogas": "Biogas CH4 fraction", "Muatan": "Load", "Jarak": "Distance", "Moda": "Mode",
    "Jenis limbah": "Waste type", "Massa": "Mass", "Metode olah": "Treatment", "Air diambil": "Water abstracted",
    "Sumber": "Source",
    # rincian kebutuhan
    "Material masuk": "Incoming material", "Faktur pembelian / surat jalan": "Purchase invoice / delivery note",
    "Sertifikat atau data emisi pemasok": "Supplier certificate or emission data",
    "Listrik kebun & pabrik dari PLN": "Plantation & mill electricity from PLN", "Tagihan / rekening listrik": "Electricity bills",
    "Cakupan 12 bulan": "12-month coverage", "Satu tagihan per bulan atau rekap tahunan": "One bill per month or an annual summary",
    "Penjualan listrik ke luar": "Electricity sold to others", "Catatan penjualan listrik": "Electricity sales records",
    "Solar kebun & pabrik": "Plantation & mill diesel", "Faktur pembelian / rekap BBM": "Purchase invoice / fuel summary",
    "Jenis & campuran BBM (mis. B40)": "Fuel type & blend (e.g. B40)", "Faktur BBM": "Fuel invoice",
    "Penggunaan (genset, kendaraan, alat berat)": "Usage (genset, vehicles, heavy equipment)",
    "Log genset / kendaraan": "Genset / vehicle log", "Pupuk kimia": "Chemical fertiliser",
    "Faktur atau rekap pemakaian (jumlah & kadar N)": "Invoice or usage summary (quantity & N content)",
    "Kadar N tiap jenis pupuk": "N content per fertiliser", "Label / spesifikasi pupuk": "Fertiliser label / specification",
    "Pupuk organik (tandan kosong)": "Organic fertiliser (empty fruit bunches)",
    "Catatan aplikasi tandan kosong": "EFB application records", "Blok tanam & luas": "Planted blocks & area",
    "Master blok tanam (luas, tahun tanam)": "Block master data (area, planting year)",
    "Jenis tanah / gambut": "Soil type / peat", "Data pengelolaan gambut": "Peat management data",
    "Produksi TBS kebun": "Plantation FFB production", "Rekap panen kebun": "Harvest summary",
    "Pengolahan TBS": "FFB processing", "Rekap produksi / laporan harian pabrik": "Production summary / daily mill report",
    "Produksi CPO": "CPO production", "Rekap produksi / tiket timbangan": "Production summary / weighbridge tickets",
    "Produksi PKO / kernel": "PKO / kernel production", "Rekap produksi": "Production summary",
    "Volume limbah cair (POME)": "Wastewater (POME) volume", "Log volume POME": "POME volume log",
    "COD masuk & keluar": "COD inlet & outlet", "Laporan laboratorium COD": "COD lab report",
    "Penangkapan metana": "Methane capture", "Catatan biogas / flare": "Biogas / flare records",
    "Muatan angkutan": "Transported load", "Surat jalan / manifest": "Delivery note / manifest",
    "Jarak tempuh": "Distance travelled", "Rute / invoice ekspedisi": "Route / freight invoice",
    "Limbah B3 dikirim": "Hazardous waste shipped", "Manifest limbah B3": "Hazardous waste manifest",
    "Metode pengolahan": "Treatment method", "Berita acara pengolahan": "Treatment report",
    "Pengambilan air": "Water abstraction", "Meter air / tagihan PDAM": "Water meter / utility bill",
    "Sumber air": "Water source", "Izin pengambilan air": "Water abstraction permit",
    # isu
    "Kategori belum dipilih": "Category not selected",
    "Pilih salah satu dari 10 kategori dokumen.": "Choose one of the 10 document categories.",
    "Belum ada data terbaca": "No data read yet",
    "Isi field secara manual atau unggah ulang dokumen yang lebih jelas.": "Fill the fields manually or upload a clearer copy.",
    "Kadar N harus 0–46% (urea 46%).": "N content must be 0–46% (urea is 46%).",
    "COD masuk POME umumnya 10.000–100.000 mg/L.": "POME inlet COD is usually 10,000–100,000 mg/L.",
    "Periksa kembali angka COD keluar dan masuk.": "Check the inlet and outlet COD values.",
    "Nilai tidak boleh negatif.": "Values cannot be negative.",
    "Nilai bukan angka": "Value is not a number", "Periksa format angka.": "Check the number format.",
    "Kategori wajib belum memiliki dokumen tervalidasi.": "This required category has no validated document yet.",
    "Periksa angkanya lalu ajukan ke admin. Dokumen ini belum ikut dihitung.": "Check the figures and submit them to the reviewer. These documents are not counted yet.",
    "Perbaiki sesuai catatan admin lalu ajukan ulang.": "Fix them according to the reviewer's note, then resubmit.",
    "Sudah ikut dihitung sebagai draf; laporan final menunggu persetujuan.": "Already counted in the draft; the final report waits for approval.",
    "Rendemen CPO tidak lazim": "Unusual CPO extraction rate",
    "Rasio POME/TBS tidak lazim": "Unusual POME/FFB ratio",
    "Nomor dokumen ganda": "Duplicate document number",
    # gerbang kunci
    "Dikunci oleh admin peninjau": "Locked by the assigned reviewer",
    "Hanya admin yang ditugaskan untuk perusahaan ini yang dapat mengunci periode.": "Only a reviewer assigned to this company can lock the period.",
    "Dokumen wajib tervalidasi": "Required documents validated",
    "Semua pengajuan sudah ditinjau": "All submissions reviewed",
    "Tidak ada dokumen yang menunggu.": "No documents waiting.",
    "Data ini bentrok dengan data yang sudah tersimpan. Muat ulang halaman lalu coba lagi.":
        "This conflicts with data that is already saved. Reload the page and try again.",
    "Ada nilai yang terlalu besar atau terlalu panjang. Periksa lagi isian Anda.":
        "A value is too large or too long. Check your input.",
    "Tidak ada isu kritis": "No critical issues", "0 isu kritis.": "0 critical issues.",
    "Faktor emisi disetujui": "Emission factors approved", "Semua faktor disetujui.": "All factors approved.",
    "Kalkulasi terbaru": "Calculation is up to date",
    "Kalkulasi dijalankan setelah perubahan data terakhir.": "The calculation ran after the latest data change.",
    "Jalankan kalkulasi ulang setelah perubahan data terakhir.": "Run the calculation again after the latest data change.",
    "Syarat penguncian belum terpenuhi": "Lock requirements are not met yet",
    "Masih ada isu kritis": "There are still critical issues",
    # faktor & baris kalkulasi
    "Solar / diesel — CO2": "Diesel — CO2", "Bensin — CO2": "Gasoline — CO2",
    "Faktor emisi jaringan listrik": "Grid electricity emission factor", "N2O langsung EF1": "Direct N2O EF1",
    "Urea — fraksi C": "Urea — C fraction", "MCF kolam anaerob": "Anaerobic pond MCF",
    "Nilai bawaan volume POME": "Default POME volume", "Nilai bawaan ΔCOD POME": "Default POME ΔCOD",
    "Fraksi CH4 biogas bawaan": "Default biogas CH4 fraction", "Emisi gambut terdrainase (sawit)": "Drained peat emissions (oil palm)",
    "Truk diesel": "Diesel truck", "Pengolahan limbah padat/B3": "Solid/hazardous waste treatment",
    "BBM fosil": "Fossil fuel", "Listrik dibeli": "Purchased electricity", "Pupuk — N2O": "Fertiliser — N2O",
    "Pupuk — urea CO2": "Fertiliser — urea CO2", "Limbah cair (POME) — CH4": "Wastewater (POME) — CH4",
    "Lahan gambut": "Peat land", "Transportasi": "Transport", "Material prekursor": "Precursor materials",
    "EF per jenis BBM × fraksi fosil": "EF per fuel type × fossil share",
    "E = Σ volume × fraksi fosil × EF ÷ 1000": "E = Σ volume × fossil share × EF ÷ 1000",
    "E = MWh dibeli × EF jaringan": "E = MWh purchased × grid EF",
    "E = massa urea × 0,20 × 44/12": "E = urea mass × 0.20 × 44/12",
    "E = (volume × ΔCOD × Bo × MCF ÷ 1000 − CH4 tertangkap) × GWP CH4": "E = (volume × ΔCOD × Bo × MCF ÷ 1000 − CH4 captured) × GWP CH4",
    "E = luas gambut × EF gambut": "E = peat area × peat EF",
    "E = massa × EF metode olah": "E = mass × treatment EF",
    "E = muatan × jarak × EF moda ÷ 1000": "E = load × distance × mode EF ÷ 1000",
    "E = Σ massa material × SEE material": "E = Σ material mass × material SEE",
    "Listrik dijual": "Electricity sold", "Urea": "Urea", "N dari pupuk organik": "N from organic fertiliser",
    "Limbah": "Waste",
    "Tidak ada dokumen POME tervalidasi — memakai nilai bawaan literatur": "No validated POME document — using literature defaults",
    "Volume POME tidak ada di dokumen — memakai nilai bawaan × TBS diolah": "POME volume missing — using default × FFB processed",
    "Tonase produk belum ada — unggah dokumen produksi terlebih dulu": "No product tonnage yet — upload production documents first",
    "Harga produk wajib diisi untuk alokasi ekonomi": "Product prices are required for economic allocation",
    "Diserahkan ke pengumpul berizin": "Handed to a licensed collector",
    # pemrosesan dokumen
    "Kategori tidak dikenali. Pilih kategori secara manual.": "Category not recognised. Choose a category manually.",
    "Teks tidak terbaca. Pasang Tesseract OCR untuk dokumen hasil scan, atau isi field secara manual.": "No readable text. Install Tesseract OCR for scanned documents, or fill the fields manually.",
    "Tidak ada field yang terbaca untuk kategori ini. Periksa kategori atau isi field secara manual.": "No fields were read for this category. Check the category or fill the fields manually.",
    "OCR (Tesseract) belum terpasang — isi field secara manual.": "OCR (Tesseract) is not installed — fill the fields manually.",
    "Derau terdeteksi: hasil beberapa pembacaan OCR digabung.": "Noise detected: several OCR passes were merged.",
    "Satuan sak/karung dikonversi dengan asumsi 50 kg per sak. Koreksi bila berbeda.": "Bags were converted assuming 50 kg per bag. Correct this if different.",
    "Diisi manual": "Filled in manually",
    # error HTTP
    "Baris tidak ditemukan": "Row not found", "Format ini dipratinjau sebagai teks/tabel": "This format is previewed as text/table",
    "Halaman tidak ada": "Page does not exist", "Fasilitas tidak ditemukan untuk perusahaan ini": "Facility not found for this company",
    "Field tidak dikenal untuk kategori ini": "Unknown field for this category", "Kandidat tidak ada": "Candidate does not exist",
    "Kategori dokumen tidak dikenal": "Unknown document category", "Kategori tidak dikenal": "Unknown category",
    "Kata sandi saat ini salah": "Current password is incorrect",
    "Pilih perusahaan yang ingin ditinjau terlebih dulu": "Choose a company to review first",
    "Akun tidak aktif": "Account is inactive", "Email atau kata sandi salah": "Incorrect email or password",
    "Sesi berakhir, silakan login ulang": "Your session has ended, please sign in again",
    "Silakan login terlebih dulu": "Please sign in first", "Token tidak valid": "Invalid token",
    "Akun dinonaktifkan. Hubungi pengelola sistem.": "This account is disabled. Contact the system administrator.",
    "Akun ini tidak terhubung ke perusahaan": "This account is not linked to a company",
    "Anda tidak ditugaskan untuk meninjau perusahaan ini": "You are not assigned to review this company",
    "Hanya admin peninjau yang bisa melakukan aksi ini": "Only reviewers can do this",
    "Aksi ini hanya untuk akun perusahaan": "This action is for company accounts only",
    "Aksi ini hanya untuk admin peninjau": "This action is for reviewers only",
    "Peran Anda tidak diizinkan untuk aksi ini": "Your role is not allowed to do this",
    "Belum ada kalkulasi untuk periode ini": "No calculation for this period yet",
    "Berkas fisik tidak ditemukan di penyimpanan": "The stored file could not be found",
    "Dokumen tidak ditemukan": "Document not found", "Faktor tidak ditemukan": "Factor not found",
    "Fasilitas tidak ditemukan": "Facility not found", "Field tidak ditemukan": "Field not found",
    "Jalankan kalkulasi terlebih dulu": "Run a calculation first", "Periode tidak ditemukan": "Period not found",
    "Produk tidak ditemukan": "Product not found",
    "Dokumen masih dibaca. Tunggu sampai selesai.": "The document is still being read. Wait until it finishes.",
    "Dokumen sudah disetujui admin dan tidak dibaca ulang": "The document is approved and will not be re-read",
    "Dokumen sudah disetujui admin": "The document is already approved",
    "Dokumen yang sudah disetujui tidak bisa dihapus. Minta admin mengembalikannya.": "Approved documents cannot be deleted. Ask the reviewer to return it.",
    "Email sudah terdaftar. Silakan login.": "This email is already registered. Please sign in.",
    "Field sudah ada, ubah nilainya saja": "The field already exists; edit its value instead",
    "Hanya dokumen yang sudah diajukan perusahaan yang bisa disetujui": "Only documents submitted by the company can be approved",
    "Minimal harus ada satu produk untuk alokasi emisi": "At least one product is needed for allocation",
    "Periode belum terkunci": "The period is not locked",
    "Periode sudah dikunci. Buka revisi untuk mengubah data.": "The period is locked. Open a revision to change data.",
    "Sistem": "System",
    # kebutuhan dokumen & superadmin
    "Dokumen pendukung": "Supporting document",
    "Dikecualikan dari perhitungan oleh superadmin.": "Excluded from the calculation by the superadmin.",
    "Tidak berlaku untuk perusahaan ini": "Not applicable to this company",
    "Kategori ini berstatus Tidak berlaku. Ajukan perubahan status bila kegiatan ini ternyata ada.":
        "This category is marked Not applicable. Request a status change if the activity does exist.",
    "Superadmin belum memutus permintaan ini. Status kebutuhan bisa berubah setelah diputus.":
        "The superadmin has not decided on this request yet. The requirement status may change once it is decided.",
    "Dokumen pendukung: tidak ada pembacaan angka otomatis. Periksa isinya lalu ajukan.":
        "Supporting document: figures are not read automatically. Check its content, then submit it.",
    "Hanya superadmin yang bisa melakukan aksi ini": "Only the superadmin can do this",
    "Superadmin tidak mengakses data operasional perusahaan. Gunakan halaman superadmin.":
        "The superadmin does not access company operational data. Use the superadmin pages.",
    "Jenis dokumen tidak ditemukan": "Document type not found", "Perusahaan tidak ditemukan": "Company not found",
    "Jenis dokumen bawaan hanya bisa diubah status default dan deskripsinya": "Only the default status and description of a built-in document type can be changed",
    "Status sudah diubah superadmin lain. Muat ulang lalu periksa perbedaannya.": "Another superadmin has already changed these statuses. Reload and review the differences.",
    "Profil tidak ditemukan": "Profile not found", "Permintaan tidak ditemukan": "Request not found",
    "Tulis alasan penolakan (minimal 5 karakter)": "Write a reason for rejecting (at least 5 characters)",
    "Admin tidak ditemukan": "Reviewer not found", "Email sudah dipakai akun lain": "This email is used by another account",
    "Status kebutuhan tidak dikenal": "Unknown requirement status",
    "Tidak ada teks yang terbaca dari gambar. Ambil ulang dengan cahaya merata tanpa bayangan, kamera sejajar kertas, dan seluruh halaman masuk bingkai. Untuk scan, pakai minimal 200 dpi.":
        "No text could be read from the image. Retake it in even light without shadows, with the camera parallel to the page and the whole page in frame. For scans, use at least 200 dpi.",
    "Angka tidak terbaca karena gambar kurang jelas. Ambil ulang dengan cahaya merata tanpa bayangan, kamera sejajar kertas, dan seluruh halaman masuk bingkai. Untuk scan, pakai minimal 200 dpi.":
        "The figures could not be read because the image is unclear. Retake it in even light without shadows, with the camera parallel to the page and the whole page in frame. For scans, use at least 200 dpi.",
    "Tidak ada field yang terbaca untuk kategori ini. Pastikan kategorinya benar (ubah di atas), atau isi field secara manual.":
        "No fields were read for this category. Check that the category is right (change it above), or fill the fields in manually.",
    "Gambar kurang jelas: periksa setiap angka dengan teliti. Ambil ulang dengan cahaya merata tanpa bayangan, kamera sejajar kertas, dan seluruh halaman masuk bingkai. Untuk scan, pakai minimal 200 dpi.":
        "The image is unclear: check every figure carefully. Retake it in even light without shadows, with the camera parallel to the page and the whole page in frame. For scans, use at least 200 dpi.", "Permintaan ini sudah diputus": "This request has already been decided",
    # pernyataan emisi tertanam
    "Periode belum dikunci admin peninjau; angka masih bisa berubah.": "The reviewer has not locked the period yet; figures may still change.",
    "Data berubah setelah kalkulasi terakhir; jalankan kalkulasi ulang.": "Data changed after the latest calculation; run the calculation again.",
    "Ada faktor emisi yang masih berstatus draf.": "Some emission factors are still drafts.",
    "Format kode verifikasi tidak dikenal": "Unrecognised verification code format",
    "Kode verifikasi tidak terdaftar": "This verification code is not registered",
    # batas CBAM
    'Pembakaran bahan bakar stasioner (DirEm*)': 'Stationary fuel combustion (DirEm*)',
    'Listrik yang dikonsumsi (Em_el,cons)': 'Electricity consumed (Em_el,cons)',
    'Prekursor (EE_InpMat)': 'Precursors (EE_InpMat)',
    'BBM alat bergerak & kendaraan': 'Mobile machinery & vehicle fuel',
    'Alat bergerak tidak termasuk batas sistem instalasi CBAM': 'Mobile machinery is outside the CBAM installation boundary',
    'CH₄ tidak termasuk gas rumah kaca CBAM (hanya CO₂, N₂O pupuk, PFC aluminium)': 'CH₄ is not a CBAM greenhouse gas (only CO₂, N₂O for fertilisers, PFCs for aluminium)',
    'Emisi lapangan kebun, di luar batas instalasi; N₂O CBAM hanya untuk produksi pupuk': 'Plantation field emissions, outside the installation; CBAM N₂O only covers fertiliser production',
    'Aplikasi urea di kebun, di luar batas instalasi': 'Urea applied in the plantation, outside the installation',
    'Emisi lahan/gambut tidak termasuk cakupan CBAM': 'Land/peat emissions are not covered by CBAM',
    'Pengolahan limbah di luar instalasi tidak termasuk batas CBAM': 'Off-site waste treatment is outside the CBAM boundary',
    'Transportasi antarlokasi tidak termasuk batas CBAM': 'Transport between sites is outside the CBAM boundary',
    'Em = AD × EF × OF; AD = FQ × NCV (Eq. 5–6), EF per liter = NCV × EF × ρ, OF = 1': 'Em = AD × EF × OF; AD = FQ × NCV (Eq. 5–6), EF per litre = NCV × EF × ρ, OF = 1',
    # Reg. (EU) 2023/956 — prekursor, verifikasi, harga karbon, registrasi
    'Prekursor — langsung (EE_InpMat,dir)': 'Precursors — direct (EE_InpMat,dir)',
    'Prekursor — tidak langsung (EE_InpMat,indir)': 'Precursors — indirect (EE_InpMat,indir)',
    'Σ M_i × SEE_i,dir (Eq. 60) · hanya barang Annex I asal non-EU ETS': 'Σ M_i × SEE_i,dir (Eq. 60) · Annex I goods from non-EU ETS origins only',
    'BBM alat bergerak, kendaraan & sumber di luar instalasi': 'Fuel for mobile machinery, vehicles & sources outside the installation',
    'Alat bergerak (kendaraan, alat berat tambang) dan sumber di luar pabrik (mis. kebun) tidak termasuk batas sistem instalasi CBAM': 'Mobile machinery (vehicles, quarry equipment) and sources outside the plant (e.g. plantation) are outside the CBAM installation boundary',
    'Bukan barang Annex I CBAM': 'Not an Annex I CBAM good',
    'Kode CN kosong atau kurang dari 4 digit': 'CN code empty or shorter than 4 digits',
    'Kode CN dikecualikan dari Annex I (skrap, ferro-alloy lain, atau 3105 60)': 'CN code excluded from Annex I (scrap, other ferro-alloys, or 3105 60)',
    'Kode CN / HS': 'CN / HS code',
    'Anda tidak punya akses ke percakapan ini': 'You do not have access to this conversation',
    'Anda tidak bisa mengirim pesan di percakapan ini': 'You cannot send messages in this conversation',
    'Pesan kosong': 'Empty message',
    'Lampiran tidak valid atau sudah terkirim': 'Invalid attachment, or it was already sent',
    'Maksimal 5 lampiran per pesan': 'At most 5 attachments per message',
    'Lampiran tidak ditemukan': 'Attachment not found',
    'Anda tidak punya akses ke lampiran ini': 'You do not have access to this attachment',
    'Lampiran yang sudah terkirim tidak bisa dihapus': 'A sent attachment cannot be deleted',
    'Hanya akun perusahaan yang bisa menjadikan lampiran dokumen periode': 'Only the company account can turn an attachment into a period document',
    'Kirim pesannya dulu': 'Send the message first',
    'Dokumen tidak ditemukan di perusahaan ini': 'Document not found in this company',
    'Periode tidak ditemukan di perusahaan ini': 'Period not found in this company',
    'Faktor listrik masih nilai awal': 'Electricity factor is still the starting value',
    'Faktor listrik resmi': 'Official electricity factor',
    'Faktor listrik sudah diganti nilai resmi.': 'The electricity factor has been replaced with an official value.',
    'Masih nilai awal 0,87 t CO2/MWh. Admin menggantinya di halaman Faktor emisi.': 'Still the starting value 0.87 t CO2/MWh. The reviewer replaces it on the Emission factors page.',
    'Angka hasil foto atau scan bisa salah baca walau keyakinannya tinggi. Cocokkan dengan gambar sumber lalu konfirmasi.': 'Values read from a photo or scan can be wrong even with high confidence. Compare with the source image, then confirm.',
    'Mark-up nilai bawaan prekursor (0,10 = 10%)': 'Precursor default value mark-up (0.10 = 10%)',
    'Faktor bawaan katalog tidak bisa dihapus; ubah nilainya saja': 'Catalogue factors cannot be deleted; change the value instead',
    'Listrik dihitung sebagai emisi tidak langsung (E_el × EF_el), bukan prekursor': 'Electricity is counted as indirect emissions (E_el × EF_el), not as a precursor',
    'Kode CN kosong: belum bisa dipastikan termasuk Annex I. Dihitung konservatif dengan SEE pemasok.': 'CN code empty: Annex I status unknown. Counted conservatively with the supplier SEE.',
    'Negara asal kosong: dianggap di luar EU ETS (konservatif)': 'Country of origin empty: treated as outside the EU ETS (conservative)',
    'SEE pemasok tidak dipisah langsung/tidak langsung; seluruhnya dicatat sebagai langsung': 'Supplier SEE is not split direct/indirect; all of it is recorded as direct',
    'Nilai bawaan sektor ini belum diisi di halaman Faktor emisi': 'The default value for this sector is not filled in on the Emission factors page',
    'Tanpa SEE pemasok dan tanpa kode CN: dihitung nol sampai salah satunya diisi': 'No supplier SEE and no CN code: counted as zero until one is filled in',
    'Material tanpa kode CN dan tanpa SEE pemasok masih dihitung nol.': 'Materials without a CN code and without a supplier SEE are still counted as zero.',
    'Ada prekursor Annex I tanpa SEE pemasok yang nilai bawaannya belum diisi, sehingga masih dihitung nol. Isi nilai bawaan sektor dan mark-up di halaman Faktor emisi.': 'Some Annex I precursors without a supplier SEE have no default value yet, so they are counted as zero. Fill in the sector default and mark-up on the Emission factors page.',
    'Nilai bawaan prekursor belum diisi': 'Precursor default value not filled in',
    'Harga karbon belum dinyatakan': 'Carbon price not stated',
    'Data harga karbon belum lengkap': 'Carbon price data incomplete',
    'Data verifikasi belum lengkap': 'Verification data incomplete',
    'Emisi tertanam belum diverifikasi': 'Embedded emissions not verified yet',
    'Data registrasi operator belum lengkap': 'Operator registration data incomplete',
    'Identitas operator': 'Operator identity',
    'Koordinat instalasi': 'Installation coordinates',
    'Prekursor terklasifikasi': 'Precursors classified',
    'Harga karbon dinyatakan': 'Carbon price stated',
    'Diverifikasi verifikator terakreditasi': 'Verified by an accredited verifier',
    'Kalkulasi terbaru memuat batas CBAM': 'Latest calculation includes the CBAM boundary',
    'Siap diekspor.': 'Ready to export.',
    'Jalankan kalkulasi ulang setelah perubahan data.': 'Run the calculation again after the data change.',
    'Belum diverifikasi.': 'Not verified yet.',
    'Belum dinyatakan.': 'Not stated yet.',
    'Dinyatakan tidak ada (nol).': 'Stated as none (zero).',
    'Tidak ada material prekursor.': 'No precursor materials.',
    'Lengkapi NIB, alamat, dan kegiatan ekonomi utama di Pengaturan → Profil.': 'Fill in the business ID, address and main economic activity under Settings → Profile.',
    'NIB, alamat, dan kegiatan ekonomi utama terisi.': 'Business ID, address and main economic activity are filled in.',
    'Isi lintang & bujur (6 desimal) untuk setiap fasilitas pabrik di Pengaturan → Fasilitas.': 'Enter latitude & longitude (6 decimals) for every mill under Settings → Facilities.',
    'Harga karbon belum dinyatakan untuk periode ini.': 'The carbon price has not been stated for this period.',
    'Tidak ada harga karbon yang dibayar efektif di negara ketiga untuk emisi ini (dinyatakan nol).': 'No carbon price was effectively paid in a third country for these emissions (stated as zero).',
    'Harga karbon dibayar efektif setelah dikurangi rabat/kompensasi (Pasal 9(1)).': 'Carbon price effectively paid, net of rebates/compensation (Art. 9(1)).',
    'Kalkulasi ini dibuat sebelum batas CBAM tersedia. Jalankan kalkulasi ulang lalu ekspor lagi.': 'This calculation predates the CBAM boundary. Run the calculation again, then export.',
    'Tambahkan minimal satu baris harga karbon, atau pilih status lain': 'Add at least one carbon price row, or choose another status',
    'Emisi yang dikenai harga karbon melebihi emisi tertanam batas CBAM; periksa kembali angkanya': 'Emissions covered by the carbon price exceed the CBAM-boundary embedded emissions; check the figures',
    'Kode CN material': 'Material CN code',
    "Kode CN hanya berisi angka, spasi, atau titik (mis. 7208 51 20)": "A CN code may only contain digits, spaces or dots (e.g. 7208 51 20)",
    "Kode CN harus 4–10 digit (HS 6 digit atau CN 8 digit)": "A CN code must have 4–10 digits (6-digit HS or 8-digit CN)",
    "Format foto harus PNG, JPEG, atau WebP": "The photo must be PNG, JPEG or WebP",
    "Periode sudah dikunci. Buka revisi untuk menambah dokumen.": "The period is locked. Open a revision to add documents.",
    "Otomatis: produk sawit tidak punya emisi proses industri (kalsinasi, reduktor, N2O, PFC)":
        "Automatic: palm products have no industrial process emissions (calcination, reductants, N2O, PFCs)",
    "Otomatis: kategori khusus kebun/pabrik sawit, tidak ada produk sawit (sektor dideteksi dari kode CN produk)":
        "Automatic: palm plantation/mill category, and there are no palm products (sector detected from product CN codes)",
    # ---- sektor CBAM, sertifikat, status cakupan (Reg. 2023/956)
    "Semen": "Cement", "Listrik": "Electricity", "Pupuk": "Fertilisers", "Besi & baja": "Iron & steel",
    "Hidrogen": "Hydrogen", "Kelapa sawit (CPO/PKO)": "Palm oil (CPO/PKO)",
    "Emisi proses industri": "Industrial process emissions",
    "Emisi proses (kalsinasi, reduktor, N₂O, PFC)": "Process emissions (calcination, reductants, N₂O, PFCs)",
    "Neraca bahan proses: karbonat yang dikalsinasi, reduktor/elektroda karbon, pengukuran N2O, PFC (CF4/C2F6).":
        "Process mass balance: calcined carbonates, carbon reductants/electrodes, N2O measurements, PFCs (CF4/C2F6).",
    "SEE pemasok langsung": "Supplier SEE (direct)", "SEE pemasok tidak langsung": "Supplier SEE (indirect)",
    "Produksi tiap produk": "Production per product",
    "Faktur / sertifikat pemasok (penentu barang Annex I CBAM)": "Invoice / supplier certificate (determines CBAM Annex I goods)",
    "Sertifikat analisis lab": "Lab analysis certificate",
    "Σ M_i × SEE_i,dir (Eq. 60) · hanya barang Annex I (prekursor relevan)": "Σ M_i × SEE_i,dir (Eq. 60) · Annex I goods only (relevant precursors)",
    "Reg. (EU) 2023/956 · Pasal 7 & Annex II, IV (titik 2, 3, 4.1, 4.3) · 1 sertifikat = 1 t CO2e (Pasal 3 angka 24)":
        "Reg. (EU) 2023/956 · Art. 7 & Annexes II, IV (points 2, 3, 4.1, 4.3) · 1 certificate = 1 t CO2e (Art. 3(24))",
    "1 sertifikat = 1 t CO2e (Pasal 3 angka 24)": "1 certificate = 1 t CO2e (Art. 3(24))",
    "maks. 1/3 sertifikat yang dibeli tahun sebelumnya (Pasal 23)": "max. 1/3 of the certificates bought in the previous year (Art. 23)",
    "sertifikat tersisa dari tahun sebelum tahun lalu dibatalkan tiap 1 Juli (Pasal 24)":
        "certificates left over from the year before last are cancelled every 1 July (Art. 24)",
    "Data aktual instalasi (Pasal 7(2)(a)). Wajib diverifikasi verifikator terakreditasi sebelum dipakai deklaran (Pasal 8(1)). Klaim harga karbon yang benar-benar dibayar hanya untuk data aktual (Pasal 9(1)).":
        "Actual installation data (Art. 7(2)(a)). Must be verified by an accredited verifier before a declarant uses it (Art. 8(1)). A claim for carbon price actually paid is only possible with actual data (Art. 9(1)).",
    "Masa transisi (sampai 31 Des 2025): importir hanya melapor triwulanan, belum menyerahkan sertifikat (Pasal 32–35).":
        "Transitional period (until 31 Dec 2025): importers only report quarterly and do not yet surrender certificates (Arts. 32–35).",
    "Produk bukan barang Annex I: angka ini ilustrasi sukarela, bukan kewajiban.":
        "Products are not Annex I goods: these figures are a voluntary illustration, not an obligation.",
    "Isi harga sertifikat CBAM agar harga karbon yang dibayar bisa dikonversi menjadi pengurangan sertifikat (Pasal 9).":
        "Enter the CBAM certificate price so the carbon price paid can be converted into a certificate reduction (Art. 9).",
    "N2O hanya dihitung CBAM untuk produksi pupuk": "CBAM counts N2O only for fertiliser production",
    "Semua produk termasuk barang Annex I Reg. 2023/956: hasil ini dipakai importir UE untuk deklarasi CBAM.":
        "All products are Annex I goods under Reg. 2023/956: EU importers use these results for their CBAM declaration.",
    "SIMULASI — produk (mis. CPO/PKO, HS 1511/1513) bukan barang Annex I Reg. 2023/956, sehingga saat ini tidak dikenai CBAM. Perhitungan memakai metode Annex IV sebagai latihan kesiapan bila cakupan CBAM diperluas atau diminta pembeli.":
        "SIMULATION — the products (e.g. CPO/PKO, HS 1511/1513) are not Annex I goods under Reg. 2023/956, so CBAM does not currently apply. The calculation uses the Annex IV method as a readiness exercise in case CBAM scope is extended or a buyer requests it.",
    "Produk bukan barang Annex I CBAM (produk sawit — pelaporan CBAM sukarela)":
        "Products are not CBAM Annex I goods (palm products — voluntary CBAM reporting)",
    "Barang listrik (CN 2716): isi 'ton' produk dengan MWh listrik yang diekspor. Emisi tertanam = emisi langsung pembangkitan per MWh (Annex IV titik 5 Reg. 2023/956); tidak ada emisi tidak langsung maupun prekursor. Data aktual hanya boleh dipakai bila ada perjanjian jual-beli listrik langsung dengan pembangkit dan kapasitas interkoneksi yang ditetapkan; selain itu pakai nilai bawaan faktor emisi jaringan negara asal.":
        "Electricity goods (CN 2716): enter the exported MWh in the product's 'tonnes' field. Embedded emissions = direct generation emissions per MWh (Annex IV point 5, Reg. 2023/956); there are no indirect or precursor emissions. Actual data may only be used with a direct power purchase agreement with the generator and allocated interconnection capacity; otherwise use the default grid emission factor of the country of origin.",
}

STATUS_EN = {"Wajib": "Required", "Opsional": "Optional", "Tidak berlaku": "Not applicable"}
_ST = "(Wajib|Opsional|Tidak berlaku)"

# ------------------------------------------------------------------ pola dengan angka/nama
# Elemen ketiga (opsional) membatasi pola ke kunci JSON tertentu supaya nama milik pengguna
# (mis. perusahaan "PT Air Mas") tidak ikut diterjemahkan.
TITLE = frozenset({"title"})
METRIC = frozenset({"metric"})
SUMMARY = frozenset({"summary"})
_P: list[tuple] = [
    (r"Value error, (.+)", lambda m: translate(m[1])),
    (r"Sektor CBAM: (.+)", lambda m: "CBAM sector: " + re.sub(r"\(dari (\d+) produk\)", r"(from \1 products)",
        ", ".join(EXACT.get(x.split(" (")[0], x.split(" (")[0]) + (" (" + x.split(" (", 1)[1] if " (" in x else "") for x in m[1].split(", ")))),
    (r"Sektor perusahaan '(.+)', tetapi kode CN produk menunjukkan sektor CBAM (.+)\.",
     lambda m: f"The company sector is '{translate(m[1])}', but the product CN codes point to the CBAM sector {translate(m[2])}."),
    (r"Hanya (.+) yang termasuk barang Annex I\. (.+) bukan barang Annex I: angkanya simulasi/kesiapan, bukan kewajiban\.",
     r"Only \1 are Annex I goods. \2 are not Annex I goods: their figures are a simulation/readiness exercise, not an obligation."),
    (r"Emisi tidak langsung \(([\d.,]+) t\) tidak dijumlahkan ke SEE barang sektor (.+) — hanya semen dan pupuk yang memasukkan emisi tidak langsung\. Nilainya tetap dilaporkan sebagai informasi\.",
     lambda m: f"Indirect emissions ({m[1]} t) are not added to the SEE of {', '.join(translate(x) for x in m[2].split(', '))} goods — only cement and fertilisers include indirect emissions. The value is still reported for information."),
    (r"(\d+) material tanpa kode CN dihitung konservatif sebagai prekursor\. Isi kode CN supaya material yang bukan barang Annex I dikeluarkan dari EE_InpMat\.",
     r"\1 materials without a CN code are conservatively counted as precursors. Enter CN codes so non-Annex I materials are removed from EE_InpMat."),
    (r"31 Mei (\d{4})", r"31 May \1"),
    (r"Otomatis: sektor (.+) umumnya punya emisi proses",
     lambda m: f"Automatic: the {', '.join(translate(x) for x in m[1].split(', '))} sector usually has process emissions"),
    (r"30 Jun (\d{4})", r"30 Jun \1"),
    (r"Baris (\d+): (.+)", lambda m: f"Row {m[1]}: {translate(m[2])}"),
    (r"(.+) kosong", lambda m: f"{translate(m[1])} is empty", TITLE),
    (r"Field wajib '(.+)' belum terisi\.", lambda m: f"Required field '{translate(m[1])}' is empty."),
    (r"(.+) perlu dicek", lambda m: f"Check {translate(m[1])}", TITLE),
    (r"Keyakinan ekstraksi ([\d,]+)\. Konfirmasi atau koreksi nilainya\.",
     lambda m: f"Extraction confidence {m[1].replace(',', '.')}. Confirm or correct the value."),
    (r"Kadar N di luar rentang", "N content out of range"),
    (r"COD masuk tidak lazim", "Unusual inlet COD"),
    (r"COD keluar > COD masuk", "Outlet COD > inlet COD"),
    (r"(.+) negatif", lambda m: f"{translate(m[1])} is negative", TITLE),
    (r"(.+) memakai nilai bawaan", lambda m: f"{translate(m[1])} uses default values", TITLE),
    (r"(.+)\. Unggah dokumen asli untuk mengganti\.", lambda m: f"{translate(m[1])}. Upload the actual document to replace it."),
    (r"(.+) belum ada", lambda m: f"{translate(m[1])} is missing", TITLE),
    (r"(\d+) dokumen belum diajukan", r"\1 documents not submitted"),
    (r"(\d+) dokumen dikembalikan admin", r"\1 documents returned by the reviewer"),
    (r"(\d+) dokumen menunggu persetujuan admin", r"\1 documents awaiting approval"),
    (r"(\d+) dokumen menunggu persetujuan admin\.", r"\1 documents are awaiting approval."),
    (r"(\d+) dokumen masih dibaca\. Tunggu sampai selesai\.", r"\1 documents are still being read. Wait until they finish."),
    (r"Tagihan listrik (\d+) dari 12 bulan", r"Electricity bills for \1 of 12 months"),
    (r"Bulan belum ada: (.+)", lambda m: "Missing months: " + m[1].replace("Mei", "May").replace("Agu", "Aug")
     .replace("Okt", "Oct").replace("Des", "Dec")),
    (r"Tonase (\S+) nol", r"\1 tonnage is zero"),
    (r"Dokumen produksi belum mencatat tonase (\S+)\. SEE tidak bisa dihitung\.",
     r"Production documents have no \1 tonnage. SEE cannot be calculated."),
    (r"Rendemen ([\d.,]+)% \(lazim 18–26% dari TBS diolah\)\.", r"Extraction rate \1% (typically 18–26% of FFB processed)."),
    (r"([\d.,]+) m3/t \(lazim 0,5–0,7 m3/t TBS diolah\)\.", r"\1 m3/t (typically 0.5–0.7 m3/t FFB processed)."),
    (r"Nomor (.+) muncul lebih dari sekali\.", r"Number \1 appears more than once."),
    (r"(\d+) faktor emisi belum disetujui", r"\1 emission factors not approved"),
    (r"Draf: (.+)\. Hasil hanya untuk internal sampai disetujui admin peninjau\.",
     lambda m: "Draft: " + ", ".join(translate(x) for x in m[1].split(", ")) + ". Results are internal until a reviewer approves them."),
    (r"(\d+) dari (\d+) kategori wajib tervalidasi\.", r"\1 of \2 required categories validated."),
    (r"(\d+) isu kritis terbuka\.", r"\1 open critical issues."),
    (r"(\d+) faktor masih draf\.", r"\1 factors are still drafts."),
    (r"(\d+)/12 bulan", r"\1/12 months"),
    (r"Data dibaca dari tabel \((\d+) baris(?:, (\d+) halaman)?\)\.",
     lambda m: f"Data read from a table ({m[1]} rows" + (f", {m[2]} pages" if m[2] else "") + ")."),
    (r"Ditemukan (\d+) item pada dokumen\.", r"Found \1 items in the document."),
    (r"(\d+) blok dalam satu dokumen dijumlahkan menjadi satu tagihan \((.+)\)\.",
     r"\1 blocks in one document were added up into one bill (\2)."),
    (r"Total dokumen (.+) dipakai; jumlah blok (.+) berbeda\. Periksa angkanya\.",
     r"Document total \1 used; the blocks add up to \2. Check the figures."),
    (r"Jumlah baris \((.+)\) berbeda dengan total dokumen \((.+)\)\. Periksa baris yang terlewat\.",
     r"Row sum (\1) differs from the document total (\2). Check for missed rows."),
    (r"Total baris cocok dengan total dokumen \((.+)\)\.", r"Rows match the document total (\1)."),
    (r"Watermark diabaikan: (.+)", r"Watermark ignored: \1"),
    (r"Huruf watermark/stempel diabaikan: (.+)", r"Watermark/stamp letters ignored: \1"),
    (r"Halaman (\d+): (.+)", lambda m: f"Page {m[1]}: {translate(m[2])}"),
    (r"Halaman (\d+) berupa gambar tetapi OCR \(Tesseract\) belum terpasang\.",
     r"Page \1 is an image but OCR (Tesseract) is not installed."),
    (r"Gambar diputar (-?\d+)° sebelum dibaca\.", r"Image rotated \1° before reading."),
    (r"Kemiringan ([+-]?[\d.]+)° dikoreksi\.", r"Skew of \1° corrected."),
    (r"Kualitas scan rendah \(keyakinan OCR rata-rata (\d+%)\)\. Periksa angka dengan teliti\.",
     r"Low scan quality (average OCR confidence \1). Check the figures carefully."),
    (r"Berkas tidak bisa dibaca: (.+)", r"File cannot be read: \1"),
    (r"Format (\S+) belum didukung", r"Format \1 is not supported"),
    (r"Gagal diproses: (.+)", r"Processing failed: \1"),
    (r"Halaman tidak bisa dirender: (.+)", r"Page cannot be rendered: \1"),
    (r"(.+) melebihi (\d+) MB", r"\1 exceeds \2 MB"),
    (r"(.+) sama persis dengan dokumen #(\d+) \((.+)\)", r"\1 is identical to document #\2 (\3)"),
    (r"Format (\S+) tidak didukung: (.+)", r"Format \1 is not supported: \2"),
    (r"Kode produk (\S+) sudah ada", r"Product code \1 already exists"),
    (r"Periode (\d+) sudah ada", r"Period \1 already exists"),
    (r"'(.+)' bukan angka yang valid untuk (.+)", lambda m: f"'{m[1]}' is not a valid number for {translate(m[2])}"),
    (r"Volume (.+)", lambda m: f"{m[1]} volume", METRIC),
    (r"N dari (.+)", r"N from \1", METRIC),
    (r"Gambut (.*)", lambda m: f"Peat {m[1]}".strip(), METRIC),
    (r"Tanah mineral (.*)", lambda m: f"Mineral soil {m[1]}".strip(), METRIC),
    (r"Produksi (\S+)", r"\1 production", METRIC),
    (r"Angkutan (.*)", lambda m: f"Transport {m[1]}".strip(), METRIC),
    (r"Air (.*)", lambda m: f"Water {m[1]}".strip(), METRIC),
    (r"([\d.,]+) ha gambut", r"\1 ha peat", METRIC),
    (r"(\d+) baris material", r"\1 material rows", METRIC),
    (r"Set GWP tidak dikenal: (.+)", r"Unknown GWP set: \1"),
    (r"Metode alokasi tidak dikenal: (.+)", r"Unknown allocation method: \1"),
    (r"Faktor emisi '(.+)' belum tersedia", r"Emission factor '\1' is not available"),
    # kebutuhan dokumen & superadmin
    (r"(.+) tidak berlaku", lambda m: f"{translate(m[1])} does not apply", TITLE),
    (r"(.*) Kategori ini tidak dihitung dan dicantumkan di laporan\.",
     lambda m: f"{translate(m[1])} This category is not calculated and is listed in the report."),
    (r"(\d+) dokumen (.+) tidak dihitung", lambda m: f"{m[1]} {translate(m[2])} documents are not counted", TITLE),
    (r"Permintaan pengecualian (.+) belum diputus", lambda m: f"Exception request for {translate(m[1])} is undecided", TITLE),
    (r"(.+) tidak boleh berstatus Tidak berlaku karena menjadi pembagi SEE",
     lambda m: f"{translate(m[1])} cannot be Not applicable because it is the SEE denominator"),
    (r"Perubahan status (.+) memengaruhi Scope 1/2 dan wajib disertai alasan minimal (\d+) karakter",
     lambda m: f"Changing the status of {translate(m[1])} affects Scope 1/2 and needs a reason of at least {m[2]} characters"),
    (rf"(.+) sudah berstatus {_ST}", lambda m: f"{translate(m[1])} is already {STATUS_EN[m[2]]}"),
    (r"Permintaan untuk (.+) masih menunggu keputusan superadmin",
     lambda m: f"The request for {translate(m[1])} is still waiting for the superadmin"),
    (r"Profil ini mengubah kategori Scope 1/2; isi alasan minimal (\d+) karakter",
     r"This profile changes Scope 1/2 categories; enter a reason of at least \1 characters"),
    (r"Perusahaan tidak ditemukan: (.+)", r"Companies not found: \1"),
    (r"Jenis dokumen tidak dikenal: (.+)", r"Unknown document type: \1"),
    (r"Kode jenis dokumen (\S+) sudah dipakai", r"Document type code \1 is already used"),
    (r"Profil (.+) sudah ada", r"Profile \1 already exists"),
    (rf"Status (.+): {_ST} → {_ST}", lambda m: f"Status of {translate(m[1])}: {STATUS_EN[m[2]]} → {STATUS_EN[m[3]]}", SUMMARY),
    (rf"Mengajukan pengecualian (.+): {_ST}", lambda m: f"Requested an exception for {translate(m[1])}: {STATUS_EN[m[2]]}", SUMMARY),
    (rf"(Menyetujui|Menolak) pengecualian (.+): {_ST}",
     lambda m: f"{'Approved' if m[1] == 'Menyetujui' else 'Rejected'} the exception for {translate(m[2])}: {STATUS_EN[m[3]]}", SUMMARY),
    (rf"Menambah jenis dokumen pendukung (.+) \({_ST}\)", lambda m: f"Added supporting document type {m[1]} ({STATUS_EN[m[2]]})", SUMMARY),
    (r"Mengubah jenis dokumen (.+)", lambda m: f"Changed document type {translate(m[1])}", SUMMARY),
    (r"Membuat profil kebutuhan (.+)", r"Created requirement profile \1", SUMMARY),
    (r"Mengubah profil kebutuhan (.+)", r"Changed requirement profile \1", SUMMARY),
    (r"Menerapkan profil (.+) \((\d+) perubahan\)", r"Applied profile \1 (\2 changes)", SUMMARY),
    (r"Membuat admin peninjau (.+)", r"Created reviewer \1", SUMMARY),
    (r"(Mengaktifkan|Menonaktifkan) admin peninjau (.+)",
     lambda m: f"{'Activated' if m[1] == 'Mengaktifkan' else 'Deactivated'} reviewer {m[2]}", SUMMARY),
    (r"Mengubah akun admin peninjau (.+)", r"Changed reviewer account \1", SUMMARY),
    (r"Menugaskan (.+) meninjau (.+)", r"Assigned \1 to review \2", SUMMARY),
    (r"Mencabut tugas (.+) meninjau (.+)", r"Unassigned \1 from \2", SUMMARY),
    # jejak audit
    (r"(.+) masuk", r"\1 signed in", SUMMARY),
    (r"Mengunggah (.+)", r"Uploaded \1", SUMMARY),
    (r"Mengajukan (.+) untuk ditinjau", r"Submitted \1 for review", SUMMARY),
    (r"Menyetujui faktor (.+)", r"Approved factor \1", SUMMARY),
    (r"Menyetujui (.+)", r"Approved \1", SUMMARY),
    (r"Mengembalikan (.+)", r"Returned \1", SUMMARY),
    (r"Menghapus (.+)", r"Deleted \1", SUMMARY),
    (r"Mengunci periode (\d+) \((v\d+)\)", r"Locked period \1 (\2)", SUMMARY),
    (r"Menerbitkan pernyataan (.+)", r"Issued statement \1", SUMMARY),
    (r"Membuka revisi (v\d+) periode (\d+)", r"Opened revision \1 of period \2", SUMMARY),
    (r"Membuka periode (\d+)", r"Opened period \1", SUMMARY),
    (r"Kalkulasi (v\d+) \((AR\d), alokasi ekonomi\) total (.+)", r"Calculation \1 (\2, economic allocation) total \3", SUMMARY),
    (r"Kalkulasi (v\d+) \((AR\d), alokasi massa\) total (.+)", r"Calculation \1 (\2, mass allocation) total \3", SUMMARY),
    (r"Faktor (.+) → (.+)", r"Factor \1 → \2", SUMMARY),
    (r"Kategori (.+): (.+) → (.+)", r"Category of \1: \2 → \3", SUMMARY),
    (r"Hapus baris (\d+) di (.+)", r"Deleted row \1 in \2", SUMMARY),
    (r"Isi manual (.+)", r"Filled manually: \1", SUMMARY),
    (r"Konfirmasi (.+)", lambda m: f"Confirmed {translate(m[1])}", SUMMARY),
    (r"Membaca (.+)", r"Read \1", SUMMARY),
    (r"(Fasilitas|Produk) (.+) (ditambahkan|diperbarui|dihapus)",
     lambda m: f"{'Facility' if m[1] == 'Fasilitas' else 'Product'} {m[2]} "
               + {"ditambahkan": "added", "diperbarui": "updated", "dihapus": "deleted"}[m[3]], SUMMARY),
    (r"Profil & parameter perusahaan diperbarui", "Company profile & parameters updated"),
    (r"Kata sandi akun diganti", "Account password changed"),
    (r"Perusahaan (.+) terdaftar", r"Company \1 registered", SUMMARY),
    (r"(\d+) material tanpa kode CN", r"\1 materials without a CN code", TITLE),
    (r"(\d+) prekursor hanya punya SEE total", r"\1 precursors only have a total SEE", TITLE),
    (r"(\d+) material tanpa SEE pemasok dan kode CN", r"\1 materials without a supplier SEE or CN code", TITLE),
    (r"Material: (.+)", r"Material: \1"),
    (r"Berasal dari ([A-Z]{2}) \(EU ETS atau terhubung penuh\): .+",
     r"Originates in \1 (EU ETS or fully linked): already covered by the EU ETS and not counted again (Annex IV point 3, recital 18)"),
    (r"Kode CN (\d+) kurang lengkap; .+", r"CN code \1 is incomplete; enter 8 digits to confirm Annex I status"),
    (r"Tanah liat kaolin yang tidak dikalsinasi .+", "Non-calcined kaolinic clay is excluded from Annex I (Reg. 2023/956 Art. 1 point 28). Write 'calcined' in the material name if it is calcined."),
    (r"Belum diisi: (.+)\. Data ini diminta .+", r"Missing: \1. Requested when the operator registers in the CBAM registry (Art. 10(2))."),
    (r"Data CBAM periode (\d+) diperbarui .+", r"CBAM data for period \1 updated", SUMMARY),
    (r"(\d+) pabrik dengan koordinat 6 desimal\.", r"\1 mill(s) with 6-decimal coordinates."),
    (r"(.+): lampiran harus gambar \(PNG, JPG, WEBP\) atau PDF", r"\1: attachments must be images (PNG, JPG, WEBP) or PDF"),
    (r"Lampiran ini sudah menjadi dokumen #(\d+)", r"This attachment is already document #\1"),
    (r"Terlalu banyak percobaan login\. Coba lagi dalam (\d+) menit\.", r"Too many login attempts. Try again in \1 minutes."),
    (r"(.+) dari foto/scan belum dicek", lambda m: f"{translate(m[1])} from a photo/scan not checked yet", TITLE),
    (r"Tagihan listrik (.+) tidak lazim", r"Unusual electricity bill \1", TITLE),
    (r"(\d+) angka dari foto/scan belum dikonfirmasi\..+", r"\1 values from a photo/scan are not confirmed. Check each against the source image, then submit again."),
    (r"Nilai bawaan negara ([A-Z]{2}) belum ada; memakai nilai bawaan sektor",
     r"No default value for \1 yet; using the sector default"),
    (r"Negara '(.+)' tidak dikenali; .+", r"Country '\1' not recognised; enter a 2-letter ISO code (e.g. CN, IN)"),
    (r"Prekursor dari ([A-Z]{2}) \(EU ETS\) tidak dihitung, jadi tidak perlu nilai bawaan",
     r"Precursors from \1 (EU ETS) are not counted, so no default value is needed"),
    (r"Faktor emisi 'grid_ef' belum tersedia untuk listrik yang dikonsumsi", "Emission factor 'grid_ef' is missing for electricity consumed"),
    (r"(\d+) dihitung, (\d+) dikeluarkan\.", r"\1 counted, \2 excluded."),
    (r"EUR ([\d.,]+) dibayar\.", r"EUR \1 paid."),
]
PATTERNS = [(re.compile(rf"^{t[0]}$", re.S), t[1], t[2] if len(t) > 2 else None) for t in _P]

# Kunci JSON yang nilainya boleh diterjemahkan (nilai milik pengguna tidak pernah cocok persis dengan kamus)
KEYS = {"detail", "message", "title", "name", "note", "label", "hint", "description", "scope", "error", "summary", "reason",
        "metric", "formula", "factor", "activity", "notes", "fields", "warnings", "defaults_used", "user",
        "basis", "determination_note", "repurchase_limit", "cancellation", "declaration_surrender", "repurchase_request", "unit", "msg"}


_KEY: list[str | None] = [None]


def translate(text: str, key: str | None = None) -> str:
    """Terjemahan satu string. `key` = kunci JSON asalnya (untuk pola yang dibatasi)."""
    if not isinstance(text, str) or not text:
        return text
    hit = EXACT.get(text)
    if hit is not None:
        return hit
    key = key if key is not None else _KEY[-1]
    for rx, rep, keys in PATTERNS:
        if keys is not None and key not in keys:
            continue
        m = rx.match(text)
        if m:
            _KEY.append(key)
            try:
                return rep(m) if callable(rep) else m.expand(rep)
            finally:
                _KEY.pop()
    return text


def translate_obj(obj, key: str | None = None):
    """Telusuri JSON; terjemahkan string di bawah kunci yang dikenal."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k == "defaults_used" and isinstance(v, dict):
                out[k] = {dk: translate(dv) if isinstance(dv, str) else dv for dk, dv in v.items()}
            else:
                out[k] = translate_obj(v, k)
        return out
    if isinstance(obj, list):
        return [translate_obj(v, key) for v in obj]
    if isinstance(obj, str) and key in KEYS:
        return translate(obj, key)
    return obj


class LanguageMiddleware:
    """ASGI: bila klien meminta bahasa Inggris, terjemahkan respons JSON sebelum dikirim.

    Respons non-JSON (berkas, gambar halaman, unduhan laporan) diteruskan tanpa diubah. Body JSON
    dikirim begitu potongan terakhir diterima, sehingga BackgroundTasks tetap berjalan setelahnya.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope.get("headers") or [])
        lang = headers.get(b"accept-language", b"").decode("latin-1").strip().lower()
        if not lang.startswith("en"):
            return await self.app(scope, receive, send)
        LANG.set("en")

        start: dict | None = None
        chunks: list[bytes] = []
        passthrough = False

        async def wrapped(message):
            nonlocal start, passthrough
            if message["type"] == "http.response.start":
                ctype = dict(message.get("headers") or []).get(b"content-type", b"")
                if not ctype.startswith(b"application/json"):
                    passthrough = True
                    return await send(message)
                start = message
                return None
            if message["type"] == "http.response.body" and not passthrough and start is not None:
                chunks.append(message.get("body", b""))
                if message.get("more_body"):
                    return None
                body = b"".join(chunks)
                try:
                    body = json.dumps(translate_obj(json.loads(body)), ensure_ascii=False).encode("utf-8")
                except (ValueError, TypeError):
                    pass
                hdrs = [(k, v) for k, v in start.get("headers", []) if k.lower() != b"content-length"]
                hdrs.append((b"content-length", str(len(body)).encode()))
                await send({**start, "headers": hdrs})
                return await send({"type": "http.response.body", "body": body, "more_body": False})
            return await send(message)

        await self.app(scope, receive, wrapped)

/** Hasil kalkulasi contoh untuk halaman depan: pabrik baja (HRC + wire rod), dihasilkan oleh mesin hitung backend
 * dari dokumen demo — listrik, BBM, emisi proses (reduktor kokas, elektroda), prekursor pig iron, transport, limbah. */
import type { Allocation, CalcLine } from "./types";

export const SAMPLE_LINES: CalcLine[] = [
 {
  "key": "bbm",
  "name": "BBM fosil",
  "group": "direct",
  "scope": "Scope 1",
  "activity": "650.000 L",
  "factor": "EF per jenis BBM × fraksi fosil",
  "formula": "E = Σ volume × fraksi fosil × EF ÷ 1000",
  "calc": "650.000 L × 0,60 × 2,68 ÷ 1000",
  "value_t": 1045.2,
  "source": "document"
 },
 {
  "key": "listrik",
  "name": "Listrik dibeli",
  "group": "indirect",
  "scope": "Scope 2",
  "activity": "38.000,0 MWh",
  "factor": "0,870 t CO2/MWh",
  "formula": "E = MWh dibeli × EF jaringan",
  "calc": "38.000,0 × 0,870",
  "value_t": 33060.0,
  "source": "document"
 },
 {
  "key": "b3",
  "name": "Limbah padat & B3",
  "group": "direct",
  "scope": "Scope 1/3",
  "activity": "900,0 t",
  "factor": "0,65 t CO2e/t",
  "formula": "E = massa × EF metode olah",
  "calc": "900,0 × 0,65",
  "value_t": 585.0,
  "source": "document"
 },
 {
  "key": "transport",
  "name": "Transportasi",
  "group": "upstream",
  "scope": "Hulu",
  "activity": "19.200.000 t-km",
  "factor": "0,10 kg/t-km",
  "formula": "E = muatan × jarak × EF moda ÷ 1000",
  "calc": "19.200.000 × 0,10 ÷ 1000",
  "value_t": 1920.0,
  "source": "document"
 },
 {
  "key": "proses",
  "name": "Emisi proses industri",
  "group": "direct",
  "scope": "Scope 1",
  "activity": "Reduktor / elektroda karbon 52.000,0 t; Reduktor / elektroda karbon 400,0 t",
  "factor": "CaCO3 0,440 · MgCO3 0,522 · dolomit 0,477 · C × 44/12 · gas × GWP",
  "formula": "E = Σ karbonat × EF stoikiometri + Σ reduktor × C × 44/12 + Σ gas × GWP",
  "calc": "52.000,0 × 0,86 × 44/12 + 400,0 × 0,99 × 44/12",
  "value_t": 165425.3,
  "source": "document"
 },
 {
  "key": "material",
  "name": "Material prekursor",
  "group": "upstream",
  "scope": "Hulu",
  "activity": "1 baris material",
  "factor": "SEE pemasok",
  "formula": "E = Σ massa material × SEE material",
  "calc": "30.000,0 × 1,900",
  "value_t": 57000.0,
  "source": "document"
 }
];

export const SAMPLE_ALLOCATIONS: Allocation[] = [
 {
  "code": "HRC",
  "name": "Hot rolled coil",
  "tonnes": 120000.0,
  "price": 9.0,
  "share": 0.75,
  "see_direct": 1.412347,
  "see_indirect": 0.206625,
  "see_total": 1.618972
 },
 {
  "code": "WR",
  "name": "Wire rod",
  "tonnes": 40000.0,
  "price": 8.5,
  "share": 0.25,
  "see_direct": 1.412347,
  "see_indirect": 0.206625,
  "see_total": 1.618972
 }
];

/** SEE menurut batas CBAM (tanpa emisi tidak langsung untuk baja, Annex II) — dipakai di kartu ringkas halaman depan. */
export const SAMPLE_CBAM_SEE = 1.40105;

const NAME_EN: Record<string, string> = {
  bbm: "Fossil fuel", listrik: "Purchased electricity", proses: "Industrial process emissions", b3: "Solid & hazardous waste",
  transport: "Transport", material: "Precursor materials",
};

/** Baris contoh dengan nama komponen sesuai bahasa. */
export const sampleLines = (lang: "id" | "en"): CalcLine[] =>
  SAMPLE_LINES.map((l) => ({ ...l, name: lang === "en" ? NAME_EN[l.key] ?? l.name : l.name }));

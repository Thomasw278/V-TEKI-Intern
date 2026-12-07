/**
 * Pratinjau sektor CBAM dari kode CN di formulir (cerminan ringkas catalog.annex_i_sector / product_sector di backend).
 * Backend tetap sumber kebenaran; fungsi ini hanya memberi umpan balik langsung saat mengetik.
 */
const ANNEX_I: [string, string][] = [
  ["25070080", "Semen"], ["252310", "Semen"], ["252321", "Semen"], ["252329", "Semen"], ["252330", "Semen"], ["252390", "Semen"],
  ["271600", "Listrik"],
  ["280800", "Pupuk"], ["2814", "Pupuk"], ["283421", "Pupuk"], ["3102", "Pupuk"], ["3105", "Pupuk"],
  ["260112", "Besi & baja"], ["72", "Besi & baja"],
  ...["7301", "7302", "7303", "7304", "7305", "7306", "7307", "7308", "7309", "7310", "7311", "7318", "7326"].map((c) => [c, "Besi & baja"] as [string, string]),
  ...["7601", "7603", "7604", "7605", "7606", "7607", "7608", "7609", "7610", "7611", "7612", "7613", "7614", "7616"].map((c) => [c, "Aluminium"] as [string, string]),
  ["280410", "Hidrogen"],
];
import { getLang } from "@/lib/i18n";

const SECTOR_EN: Record<string, string> = { Semen: "Cement", Listrik: "Electricity", Pupuk: "Fertilisers", "Besi & baja": "Iron & steel", Aluminium: "Aluminium", Hidrogen: "Hydrogen" };
const tr = (id: string, en: string) => (getLang() === "en" ? en : id);

const PALM = ["1511", "151321", "151329", "120710", "230660"];

export type CnCheck = { ok: boolean; text: string; tone: "ok" | "muted" | "warn" };

export function checkCn(raw: string): CnCheck | null {
  const v = raw.trim();
  if (!v) return null;
  if (!/^[0-9][0-9 .]*$/.test(v)) return { ok: false, text: tr("Hanya angka, spasi, atau titik (mis. 7208 51 20)", "Digits, spaces or dots only (e.g. 7208 51 20)"), tone: "warn" };
  const cn = v.replace(/\D/g, "");
  if (cn.length < 4 || cn.length > 10) return { ok: false, text: tr("Kode CN harus 4–10 digit", "A CN code needs 4–10 digits"), tone: "warn" };
  if (PALM.some((p) => cn.startsWith(p))) return { ok: true, text: tr("Produk sawit — bukan barang Annex I (CBAM sukarela)", "Palm product — not an Annex I good (voluntary CBAM)"), tone: "muted" };
  if (cn.startsWith("310560") || cn.startsWith("7204") || (cn.startsWith("7202") && !/^7202[146]/.test(cn)))
    return { ok: true, text: tr("Dikecualikan dari Annex I", "Excluded from Annex I"), tone: "muted" };
  for (const [prefix, sector] of ANNEX_I) {
    if (cn.startsWith(prefix)) return { ok: true, text: tr(`Sektor CBAM: ${sector}`, `CBAM sector: ${SECTOR_EN[sector] ?? sector}`), tone: "ok" };
    if (cn.length < prefix.length && prefix.startsWith(cn)) return { ok: true, text: tr("Kurang lengkap — tulis 8 digit untuk memastikan sektor", "Incomplete — enter 8 digits to confirm the sector"), tone: "warn" };
  }
  return { ok: true, text: tr("Bukan barang Annex I CBAM", "Not a CBAM Annex I good"), tone: "muted" };
}

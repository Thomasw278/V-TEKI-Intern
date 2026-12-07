"use client";

import Link from "next/link";
import { useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { CnCheck } from "@/lib/cnSector";

export interface SectorDetection {
  sectors: { code: string; name: string; count: number; products: string[] }[];
  primary: string | null;
  annex_i: boolean;
  palm_products: number;
  other_products: number;
  missing_cn: string[];
  is_palm: boolean;
  indirect_counted: string[];
  summary: string;
  mismatch: string | null;
  sawit_only_types: string[];
}

/** Sektor CBAM hasil deteksi kode CN produk + peringatan ketidaksesuaian dengan sektor pilihan. */
export function SectorStatus({ compact = false, reloadKey = 0 }: { compact?: boolean; reloadKey?: number }) {
  const t = useT();
  const { epoch } = useSession();
  const { data } = useLoad(() => api<SectorDetection>("/api/company/sector"), [epoch, reloadKey]);
  if (!data) return null;
  const tone = data.annex_i ? "ok" : data.palm_products || data.other_products ? "info" : "warn";
  return (
    <div className={`sector-box ${compact ? "compact" : ""}`}>
      <div className="sector-line">
        <span className={`dx-pill ${tone}`}>{data.annex_i ? t("Annex I", "Annex I") : t("Non-Annex I", "Non-Annex I")}</span>
        <b>{data.summary}</b>
      </div>
      {!compact && (
        <ul className="sector-notes">
          {data.annex_i && (
            <li>{data.indirect_counted.length
              ? t("Emisi listrik (tidak langsung) dijumlahkan ke SEE produk semen/pupuk.", "Indirect (electricity) emissions are added to cement/fertiliser SEE.")
              : t("Emisi listrik hanya dilaporkan sebagai informasi — tidak dijumlahkan untuk sektor ini.", "Electricity emissions are reported for information only for this sector.")}</li>
          )}
          {!data.is_palm && (
            <li>{t("Kategori khusus sawit (lahan, pupuk kebun, POME) otomatis tidak berlaku.", "Palm-only categories (land, field fertiliser, POME) are automatically not applicable.")}</li>
          )}
          {data.missing_cn.length > 0 && (
            <li>{t(`Kode CN belum diisi untuk: ${data.missing_cn.join(", ")}.`, `CN code missing for: ${data.missing_cn.join(", ")}.`)}</li>
          )}
        </ul>
      )}
      {data.mismatch && (
        <div className="sector-warn" role="alert">
          ⚠ {data.mismatch} {compact
            ? <Link href="/pengaturan">{t("Periksa profil", "Check profile")}</Link>
            : t("Perhitungan mengikuti kode CN produk; perbarui sektor profil bila memang salah pilih.", "Calculations follow product CN codes; update the profile sector if it was chosen wrongly.")}
        </div>
      )}
    </div>
  );
}

export function CnHint({ check }: { check: CnCheck | null }) {
  if (!check) return null;
  return <span className={`cn-hint ${check.tone}`}>{check.text}</span>;
}

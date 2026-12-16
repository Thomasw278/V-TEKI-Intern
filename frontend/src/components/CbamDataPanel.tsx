"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { IconPlus, IconTrash } from "@/components/Icons";
import { Badge, Button, ErrorBox, Loading, useLoad, useToast } from "@/components/ui";
import { api } from "@/lib/api";
import { num, toDecimal, toInput } from "@/lib/format";
import { useT } from "@/lib/i18n";
import type { CarbonPriceEntry, CbamInfo, CbamVerification } from "@/lib/types";

type CpStatus = CbamInfo["carbon_price"]["status"];

const EMPTY_ENTRY: CarbonPriceEntry = {
  country: "Indonesia", instrument: "", currency: "IDR", price_per_t: "", rebate_per_t: "0", fx_per_eur: "",
  covered_t: "", evidence: "", certifier_name: "", certifier_contact: "",
};

/** Harga efektif & jumlah dibayar seperti dihitung backend (Pasal 9(1)): (harga − rabat) ÷ kurs × emisi yang dikenai. */
function preview(e: CarbonPriceEntry): { eff: number; paid: number } | null {
  const price = Number(toDecimal(e.price_per_t) ?? NaN), rebate = Number(toDecimal(e.rebate_per_t) ?? 0);
  const fx = e.currency === "EUR" ? 1 : Number(toDecimal(e.fx_per_eur ?? "") ?? NaN);
  const cov = Number(toDecimal(e.covered_t) ?? NaN);
  if (![price, fx, cov].every(Number.isFinite) || fx <= 0) return null;
  const eff = Math.max(price - rebate, 0) / fx;
  return { eff, paid: eff * cov };
}

const NUMERIC = new Set(["price_per_t", "rebate_per_t", "fx_per_eur", "covered_t"]);

/**
 * Data CBAM periode yang tidak berasal dari dokumen aktivitas (Reg. (EU) 2023/956):
 * hasil verifikasi data aktual (Pasal 8(1)) dan harga karbon yang dibayar di negara ketiga (Pasal 9, 10(5)(d)),
 * plus daftar kesiapan sebelum angka batas CBAM dibagikan ke deklaran.
 * Disimpan per periode; kalkulasi perlu dijalankan ulang supaya ikut tercatat di hasil yang dikunci.
 */
export function CbamDataPanel({ periodId, onSaved }: { periodId: number; onSaved?: () => void }) {
  const t = useT();
  const toast = useToast();
  const { data, error, loading, reload, setData } = useLoad(() => api<CbamInfo>(`/api/periods/${periodId}/cbam`), [periodId]);
  const [ver, setVer] = useState<CbamVerification>({ status: "unverified" });
  const [cpStatus, setCpStatus] = useState<CpStatus>("unset");
  const [entries, setEntries] = useState<CarbonPriceEntry[]>([]);
  const [busy, setBusy] = useState(false);
  const [certPrice, setCertPrice] = useState("");
  const [certShare, setCertShare] = useState("");

  useEffect(() => {
    if (!data) return;
    setVer({ ...data.verification, status: data.verification.status ?? "unverified" });
    setCpStatus(data.carbon_price.status ?? "unset");
    setCertPrice(data.certificate?.price_eur == null ? "" : toInput(data.certificate.price_eur));
    setCertShare(data.certificate?.obligation_share == null ? "" : toInput(Number((Number(data.certificate.obligation_share) * 100).toFixed(6))));
    setEntries((data.carbon_price.entries ?? []).map((e) => ({ ...EMPTY_ENTRY, ...Object.fromEntries(Object.entries(e).map(([k, v]) => [k, v == null ? "" : NUMERIC.has(k) ? toInput(String(v)) : String(v)])) } as CarbonPriceEntry)));
  }, [data]);

  if (loading && !data) return <Loading rows={1} />;
  if (error) return <ErrorBox error={error} onRetry={() => reload()} />;
  if (!data) return null;
  const editable = !data.locked;
  const passed = data.readiness.filter((r) => r.ok).length;
  const setEntry = (i: number, k: keyof CarbonPriceEntry, v: string) => setEntries(entries.map((e, j) => (j === i ? { ...e, [k]: v } : e)));

  const save = async () => {
    const bad = cpStatus === "paid" && entries.some((e) => toDecimal(e.price_per_t) === null || toDecimal(e.covered_t) === null);
    if (bad) return toast(t("Isi harga dan emisi yang dikenai dengan angka", "Enter the price and covered emissions as numbers"), "error");
    if (cpStatus === "paid" && entries.length === 0) return toast(t("Tambahkan minimal satu baris harga karbon", "Add at least one carbon price row"), "error");
    setBusy(true);
    try {
      const share = toDecimal(certShare);
      const body = {
        certificate: { price_eur: toDecimal(certPrice), obligation_share: share === null ? null : String(Number(share) / 100) },
        verification: {
          status: ver.status, verifier_name: ver.verifier_name || null, accreditation_id: ver.accreditation_id || null,
          report_date: ver.report_date || null, report_ref: ver.report_ref || null,
        },
        carbon_price: {
          status: cpStatus,
          entries: cpStatus !== "paid" ? [] : entries.map((e) => ({
            country: e.country.trim(), instrument: e.instrument.trim(), currency: (e.currency || "EUR").trim().toUpperCase(),
            price_per_t: toDecimal(e.price_per_t), rebate_per_t: toDecimal(e.rebate_per_t) ?? "0",
            fx_per_eur: e.currency.toUpperCase() === "EUR" ? null : toDecimal(e.fx_per_eur ?? ""),
            covered_t: toDecimal(e.covered_t), evidence: e.evidence || null, certifier_name: e.certifier_name || null,
            certifier_contact: e.certifier_contact || null,
          })),
        },
      };
      setData(await api<CbamInfo>(`/api/periods/${periodId}/cbam`, { method: "PUT", body }));
      toast(t("Data CBAM disimpan. Jalankan kalkulasi ulang agar tercatat di hasil.", "CBAM data saved. Run the calculation again to include it in the result."));
      onSaved?.();
    } catch (err) {
      toast((err as Error).message, "error");
    } finally {
      setBusy(false);
    }
  };

  const text = (label: string, value: string | null | undefined, on: (v: string) => void, opts: { full?: boolean; type?: string; placeholder?: string; num?: boolean } = {}) => (
    <label className={`field ${opts.full ? "full" : ""}`}>
      <span className="label">{label}</span>
      <input className={`input ${opts.num ? "num" : ""}`} type={opts.type ?? "text"} inputMode={opts.num ? "decimal" : undefined}
        disabled={!editable} value={value ?? ""} placeholder={opts.placeholder} onChange={(e) => on(e.target.value)} />
    </label>
  );

  return (
    <section className="panel" id="cbam" aria-label={t("Data CBAM periode", "Period CBAM data")}>
      <div className="panel-head">
        <div>
          <h2>{t("Data CBAM periode", "Period CBAM data")}</h2>
          <div className="sub">{t("Verifikasi dan harga karbon dibayar ikut ke berkas XML komunikasi emisi. Reg. (EU) 2023/956 Pasal 8, 9, 10.",
            "Verification and carbon price paid go into the XML emissions communication. Reg. (EU) 2023/956 Art. 8, 9, 10.")}</div>
        </div>
        <Badge tone={passed === data.readiness.length ? "ok" : "warn"} pip>{t(`Siap ${passed}/${data.readiness.length}`, `Ready ${passed}/${data.readiness.length}`)}</Badge>
      </div>

      <div className="cbd-grid">
        <div>
          <h3 className="cb-h3">{t("Kesiapan sebelum dibagikan ke importir", "Readiness before sharing with importers")}</h3>
          {data.readiness.map((r) => (
            <div key={r.key} className="gate">
              <span className={`ic ${r.ok ? "ok" : "no"}`}>{r.ok ? "✓" : ""}</span>
              <span className="body" style={{ minWidth: 0 }}>
                <b className="small" style={{ display: "block" }}>{r.name} <span className="tiny faint mono cbd-ref">{r.ref}</span></b>
                <span className="tiny muted">{r.note}</span>
                {!r.ok && (r.key === "registration" || r.key === "coordinates") && <> <Link className="tiny" href="/pengaturan">{t("Buka pengaturan", "Open settings")}</Link></>}
                {!r.ok && r.key === "precursors" && <> <Link className="tiny" href="/faktor">{t("Isi nilai bawaan", "Fill in defaults")}</Link></>}
              </span>
            </div>
          ))}
        </div>

        <div>
          <h3 className="cb-h3">{t("Verifikasi data aktual · Pasal 8(1)", "Verification of actual data · Art. 8(1)")}</h3>
          <div className="cbd-row">
            <label className="field">
              <span className="label">Status</span>
              <select className="select" disabled={!editable} value={ver.status} onChange={(e) => setVer({ ...ver, status: e.target.value as CbamVerification["status"] })}>
                <option value="unverified">{t("Belum diverifikasi", "Not verified")}</option>
                <option value="verified">{t("Terverifikasi", "Verified")}</option>
              </select>
            </label>
            {ver.status === "verified" && <>
              {text(t("Verifikator terakreditasi", "Accredited verifier"), ver.verifier_name, (v) => setVer({ ...ver, verifier_name: v }))}
              {text(t("Nomor akreditasi", "Accreditation ID"), ver.accreditation_id, (v) => setVer({ ...ver, accreditation_id: v }))}
              {text(t("Tanggal laporan", "Report date"), ver.report_date, (v) => setVer({ ...ver, report_date: v }), { type: "date" })}
              {text(t("Nomor / rujukan laporan", "Report reference"), ver.report_ref, (v) => setVer({ ...ver, report_ref: v }), { full: true })}
            </>}
          </div>

          <h3 className="cb-h3" style={{ marginTop: 10 }}>{t("Harga karbon dibayar di negara ketiga · Pasal 9", "Carbon price paid in a third country · Art. 9")}</h3>
          <div className="segmented cbd-seg" role="group" aria-label={t("Status harga karbon", "Carbon price status")} style={{ marginBottom: 8 }}>
            {([["unset", t("Belum dinyatakan", "Not stated")], ["none", t("Tidak ada", "None")], ["paid", t("Ada yang dibayar", "Paid")]] as const).map(([k, l]) => (
              <button key={k} type="button" disabled={!editable} aria-pressed={cpStatus === k} onClick={() => { setCpStatus(k); if (k === "paid" && !entries.length) setEntries([{ ...EMPTY_ENTRY }]); }}>{l}</button>
            ))}
          </div>
          {cpStatus === "none" && <p className="tiny muted">{t("Tercatat nol di XML. Pilih ini bila tidak ada pajak atau perdagangan karbon yang benar-benar dibayar untuk emisi ini.",
            "Recorded as zero in the XML. Choose this if no carbon tax or trading cost was actually paid for these emissions.")}</p>}
          {cpStatus === "paid" && entries.map((e, i) => {
            const pv = preview(e);
            return (
              <div key={i} className="cbd-row">
                {text(t("Negara", "Country"), e.country, (v) => setEntry(i, "country", v))}
                {text(t("Instrumen", "Instrument"), e.instrument, (v) => setEntry(i, "instrument", v), { placeholder: t("mis. Pajak karbon", "e.g. Carbon tax") })}
                {text(t("Mata uang", "Currency"), e.currency, (v) => setEntry(i, "currency", v.toUpperCase().slice(0, 3)))}
                {text(t("Harga per t CO₂e", "Price per t CO₂e"), e.price_per_t, (v) => setEntry(i, "price_per_t", v), { num: true })}
                {text(t("Rabat per t CO₂e", "Rebate per t CO₂e"), e.rebate_per_t, (v) => setEntry(i, "rebate_per_t", v), { num: true })}
                {e.currency.toUpperCase() !== "EUR" && text(t(`Kurs rata-rata tahunan (${e.currency || "…"} per EUR)`, `Annual average rate (${e.currency || "…"} per EUR)`), e.fx_per_eur, (v) => setEntry(i, "fx_per_eur", v), { num: true })}
                {text(t("Emisi yang dikenai (t CO₂e)", "Covered emissions (t CO₂e)"), e.covered_t, (v) => setEntry(i, "covered_t", v), { num: true })}
                {text(t("Bukti pembayaran", "Payment evidence"), e.evidence, (v) => setEntry(i, "evidence", v), { placeholder: t("mis. SSP no. …", "e.g. tax receipt no. …") })}
                {text(t("Disertifikasi oleh (pihak independen)", "Certified by (independent person)"), e.certifier_name, (v) => setEntry(i, "certifier_name", v))}
                {text(t("Kontak pihak independen", "Independent person contact"), e.certifier_contact, (v) => setEntry(i, "certifier_contact", v))}
                <div className="cbd-calc inline" style={{ justifyContent: "space-between" }}>
                  <span>{pv ? `(${e.price_per_t || 0} − ${e.rebate_per_t || 0}) ÷ ${e.currency.toUpperCase() === "EUR" ? 1 : e.fx_per_eur} = ${num(pv.eff, 2)} EUR/t · × ${e.covered_t} t = EUR ${num(pv.paid, 2)}` : t("Lengkapi angka untuk melihat harga efektif", "Complete the numbers to see the effective price")}</span>
                  {editable && <button type="button" className="btn ghost icon sm" onClick={() => setEntries(entries.filter((_, j) => j !== i))} aria-label={t("Hapus baris", "Delete row")}><IconTrash size={15} /></button>}
                </div>
              </div>
            );
          })}
          {cpStatus === "paid" && editable && <Button size="sm" onClick={() => setEntries([...entries, { ...EMPTY_ENTRY }])}><IconPlus size={14} />{t("Tambah instrumen", "Add instrument")}</Button>}

          <h3 className="cb-h3" style={{ marginTop: 14 }}>{t("Sertifikat CBAM · Pasal 3(24), 21, 31", "CBAM certificates · Art. 3(24), 21, 31")}</h3>
          <p className="tiny muted" style={{ marginBottom: 6 }}>{t("1 sertifikat = 1 t CO₂e emisi tertanam. Harga sertifikat = rata-rata mingguan lelang EU ETS yang dipublikasikan Komisi.",
            "1 certificate = 1 t CO₂e of embedded emissions. Certificate price = weekly average EU ETS auction price published by the Commission.")}</p>
          <div className="cbd-row">
            {text(t("Harga sertifikat (EUR/sertifikat)", "Certificate price (EUR/certificate)"), certPrice, setCertPrice, { num: true, placeholder: t("mis. 75", "e.g. 75") })}
            {text(t(`Porsi kewajiban setelah alokasi gratis (%) — kosong = jadwal ${data.year ?? ""}`, `Obligation share after free allocation (%) — empty = ${data.year ?? ""} schedule`), certShare, setCertShare, { num: true, placeholder: t("otomatis", "automatic") })}
          </div>
          {editable ? (
            <div className="inline" style={{ justifyContent: "flex-end", marginTop: 14 }}>
              <Button variant="primary" loading={busy} onClick={save}>{t("Simpan data CBAM", "Save CBAM data")}</Button>
            </div>
          ) : <p className="tiny muted" style={{ marginTop: 10 }}>{t("Periode terkunci. Buka revisi untuk mengubah data CBAM.", "The period is locked. Open a revision to change CBAM data.")}</p>}
        </div>
      </div>
    </section>
  );
}

"use client";

import { Badge } from "@/components/ui";
import { num } from "@/lib/format";
import { useT } from "@/lib/i18n";
import type { CbamCertificates, CbamPrecursor, CbamResult } from "@/lib/types";

/**
 * Emisi tertanam menurut batas CBAM (Reg. (EU) 2023/956; Methodology Act Annex III).
 * Ditampilkan berdampingan dengan jejak karbon produk agar terlihat apa yang masuk dan tidak masuk cakupan CBAM.
 */
export function CbamPanel({ cbam, footprint }: { cbam: CbamResult; footprint: number }) {
  const t = useT();
  const KIND = { direct: t("Langsung", "Direct"), indirect: t("Tidak langsung", "Indirect"), precursor: t("Prekursor", "Precursor") };
  return (
    <section className="panel cb-panel" id="batas-cbam" aria-label={t("Batas CBAM", "CBAM boundary")}>
      <div className="db-phead">
        <div>
          <span className="db-k">Reg. (EU) 2023/956 · Annex IV</span>
          <h2>{t("Emisi tertanam menurut batas CBAM", "Embedded emissions within the CBAM boundary")}</h2>
          <p className="cb-sub">{t("Hanya instalasi (pabrik). Gas sesuai sektor: CO₂, ditambah N₂O untuk pupuk dan PFC untuk aluminium. Produk bersama dibagi menurut massa. Dilaporkan berdampingan dengan jejak karbon produk di atas.",
            "Installation only. Gases by sector: CO₂, plus N₂O for fertilisers and PFCs for aluminium. Co-products split by mass. Reported alongside the product footprint above.")}</p>
        </div>
        <div className="cb-total"><b>{num(cbam.embedded_total_t)}</b><span>t CO₂e · {num(footprint > 0 ? (cbam.embedded_total_t / footprint) * 100 : 0, 1)}% {t("dari jejak karbon", "of the footprint")}</span></div>
      </div>

      {cbam.scope && (
        <div className={`cb-scope ${cbam.scope.status}`} role="note">
          <Badge tone={cbam.scope.status === "mandatory" ? "ok" : "warn"} pip>
            {cbam.scope.status === "mandatory" ? t("Wajib CBAM · barang Annex I", "CBAM applies · Annex I goods")
              : cbam.scope.status === "mixed" ? t("Sebagian produk wajib CBAM", "CBAM applies to some products")
              : t("Simulasi · bukan barang Annex I", "Simulation · not Annex I goods")}
          </Badge>
          <span>{cbam.scope.note}</span>
        </div>
      )}

      <div className="cb-plain">
        <p>{t("Menurut aturan CBAM, ", "Under the CBAM rules, ")}
          {cbam.allocations.map((a, i) => (
            <span key={a.code}>{i > 0 && (i === cbam.allocations.length - 1 ? t(" dan ", " and ") : ", ")}
              {t("setiap ton ", "every tonne of ")}<b>{a.code}</b>{t(" membawa ", " carries ")}<b>{num(a.see_total, 3)} t CO₂e</b></span>
          ))}
          {t(". Inilah angka yang dikirim ke importir di Uni Eropa.", ". These are the figures sent to importers in the European Union.")}</p>
        <div className="cb-split" aria-label={t("Asal emisi", "Where emissions come from")}>
          {([[t("Bahan bakar di pabrik", "Fuel burned at the mill"), cbam.attr_dir_t, "dir"],
             [t("Listrik yang dibeli", "Purchased electricity"), cbam.attr_indir_t ?? cbam.embedded_indir_t - (cbam.precursor_indir_t ?? 0), "ind"],
             [t("Bahan baku Annex I", "Annex I precursors"), cbam.precursor_t, "pre"]] as const).map(([label, v, k]) => (
            <span key={k} className={`cb-chip ${k}`}><i />{label}<b>{num(v)} t</b>
              <small>{num(cbam.embedded_total_t > 0 ? (v / cbam.embedded_total_t) * 100 : 0, 0)}%</small></span>
          ))}
        </div>
      </div>

      {cbam.verification && (
        <div className="cb-status" aria-label={t("Status data CBAM", "CBAM data status")}>
          <span><small>{t("Metode", "Method")}</small><Badge tone="info">{cbam.determination === "default" ? t("Nilai bawaan", "Default values") : t("Data aktual instalasi", "Actual installation data")}</Badge></span>
          <span><small>{t("Verifikasi · Pasal 8(1)", "Verification · Art. 8(1)")}</small>
            {cbam.verification.verified
              ? <Badge tone="ok" pip>{t("Terverifikasi", "Verified")} · {cbam.verification.verifier_name}</Badge>
              : <Badge tone="warn" pip>{t("Belum diverifikasi", "Not verified")}</Badge>}</span>
          <span><small>{t("Harga karbon dibayar · Pasal 9", "Carbon price paid · Art. 9")}</small>
            {cbam.carbon_price?.status === "paid" ? <Badge tone="ok">EUR {num(cbam.carbon_price.paid_eur_total, 2)} · {num(cbam.carbon_price.effective_eur_per_t, 2)} EUR/t</Badge>
              : cbam.carbon_price?.status === "none" ? <Badge tone="neutral">{t("Tidak ada (nol)", "None (zero)")}</Badge>
              : <Badge tone="warn">{t("Belum dinyatakan", "Not stated")}</Badge>}</span>
          {cbam.precursor_methods && <span><small>{t("Prekursor", "Precursors")}</small><span className="tiny muted">
            {t(`${cbam.precursor_methods.supplier + cbam.precursor_methods.supplier_total} SEE pemasok · ${cbam.precursor_methods.default} nilai bawaan`,
              `${cbam.precursor_methods.supplier + cbam.precursor_methods.supplier_total} supplier SEE · ${cbam.precursor_methods.default} default`)}</span></span>}
        </div>
      )}

      {cbam.certificates && <CertificateBlock c={cbam.certificates} />}

      <div className="table-wrap" style={{ marginTop: 4 }}>
        <table className="table cards">
          <thead><tr><th>{t("Produk", "Product")}</th><th className="num">AL (t)</th><th className="num">{t("Porsi massa", "Mass share")}</th><th className="num">SEE dir</th><th className="num">SEE indir</th><th className="num">SEE total</th>{cbam.carbon_price && <th className="num">{t("Harga karbon (EUR/t)", "Carbon price (EUR/t)")}</th>}</tr></thead>
          <tbody>
            {cbam.allocations.map((a) => (
              <tr key={a.code}>
                <td className="primary"><b>{a.code}</b> <span className="muted small">{a.name}</span></td>
                <td data-label="AL (t)" className="num">{num(a.tonnes)}</td>
                <td data-label={t("Porsi massa", "Mass share")} className="num">{num(a.share * 100, 1)}%</td>
                <td data-label="SEE dir" className="num mono">{num(a.see_dir, 5)}</td>
                <td data-label="SEE indir" className="num mono">{num(a.see_indir, 5)}</td>
                <td data-label="SEE total" className="num mono"><b>{num(a.see_total, 5)}</b></td>
                {cbam.carbon_price && <td data-label={t("Harga karbon (EUR/t)", "Carbon price (EUR/t)")} className="num mono">{num(a.carbon_price_eur_per_t ?? 0, 2)}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {!!cbam.precursors?.length && <PrecursorTable rows={cbam.precursors} />}

      <details className="cb-details">
        <summary>{t("Detail perhitungan: rumus, komponen, dan yang di luar batas CBAM", "Calculation details: formulas, components, and what is outside the CBAM boundary")}</summary>
      <div className="cb-formula">
          <code>SEE<sub>g,dir</sub> = (AttrEm<sub>dir</sub> + Σ M<sub>i</sub> · SEE<sub>i,dir</sub>) / AL<sub>g</sub></code>
          <code>SEE<sub>g,indir</sub> = (AttrEm<sub>indir</sub> + Σ M<sub>i</sub> · SEE<sub>i,indir</sub>) / AL<sub>g</sub></code>
          <code>AttrEm<sub>indir</sub> = E<sub>el</sub> · EF<sub>el</sub></code>
        </div>

      <div className="cb-cols">
          <div>
            <h3>{t("Masuk batas CBAM", "Inside the boundary")}</h3>
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>{t("Komponen", "Component")}</th><th>{t("Perhitungan", "Calculation")}</th><th className="num">t CO₂e</th></tr></thead>
                <tbody>
                  {cbam.lines.map((l) => (
                    <tr key={l.key}>
                      <td><b className="small">{l.name}</b><div className="tiny muted">{KIND[l.kind]} · {l.formula}</div></td>
                      <td className="tiny mono muted wrap">{l.calc}</td>
                      <td className="num mono">{num(l.value_t, 1)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
          <div>
            <h3>{t("Di luar batas CBAM", "Outside the boundary")}</h3>
            <ul className="cb-out">
              {cbam.outside.filter((o) => o.value_t >= 0.05).map((o) => (
                <li key={o.key}><span><b>{o.name}</b><em>{o.reason}</em></span><span className="mono">{num(o.value_t, 1)} t</span></li>
              ))}
            </ul>
          </div>
        </div>

      </details>

      {!!cbam.warnings?.length && (
        <div role="alert"><ul className="cb-notes cb-warn">
          {cbam.warnings.map((w) => <li key={w}>{w}</li>)}
        </ul></div>
      )}

      <ul className="cb-notes">
        <li>{t("Produk sawit (CPO/PKO) tidak tercantum di Annex I CBAM. Angka ini adalah pembanding bila metodologi CBAM dipakai sebagai acuan, dan inilah angka yang dikirim di berkas XML komunikasi emisi.",
          "Palm products (CPO/PKO) are not listed in CBAM Annex I. These figures are a comparison when the CBAM methodology is used as a reference, and they are the figures sent in the XML emissions communication.")}</li>
        {cbam.biomass_not_zero_rated_t > 0 && <li>{t(`Fraksi biodiesel (${num(cbam.biomass_not_zero_rated_t, 1)} t CO₂) dihitung seperti fosil karena belum ada bukti kriteria keberlanjutan RED II.`,
          `The biodiesel fraction (${num(cbam.biomass_not_zero_rated_t, 1)} t CO₂) is counted as fossil because RED II sustainability evidence is not provided.`)}</li>}
        <li>{t("Emisi tidak langsung hanya dikenai CBAM untuk semen, pupuk, dan bijih besi aglomerasi; tetap dilaporkan di sini.",
          "Indirect emissions only carry a CBAM obligation for cement, fertilisers and agglomerated iron ore; they are still reported here.")}</li>
      </ul>

      <details className="cb-details cb-gloss">
        <summary>{t("Arti istilah", "Glossary")}</summary>
        <dl>
          <dt>SEE</dt><dd>{t("Emisi tertanam spesifik: t CO₂e per ton produk. Angka utama yang diminta importir.", "Specific embedded emissions: t CO₂e per tonne of product. The key figure importers ask for.")}</dd>
          <dt>{t("Langsung / tidak langsung", "Direct / indirect")}</dt><dd>{t("Langsung = bahan bakar yang dibakar di pabrik. Tidak langsung = listrik yang dibeli.", "Direct = fuel burned at the mill. Indirect = purchased electricity.")}</dd>
          <dt>AttrEm</dt><dd>{t("Emisi yang diatribusikan ke produk dari kegiatan pabrik itu sendiri.", "Emissions attributed to the product from the mill's own activities.")}</dd>
          <dt>EE<sub>InpMat</sub></dt><dd>{t("Emisi yang terbawa dari bahan baku (prekursor) yang termasuk barang Annex I.", "Emissions carried in from input materials (precursors) that are Annex I goods.")}</dd>
          <dt>AL</dt><dd>{t("Tingkat aktivitas: ton produk yang dihasilkan dalam periode.", "Activity level: tonnes of product made in the period.")}</dd>
          <dt>Annex I</dt><dd>{t("Daftar barang yang dikenai CBAM: besi & baja, aluminium, semen, pupuk, hidrogen, listrik.", "Goods covered by CBAM: iron & steel, aluminium, cement, fertilisers, hydrogen, electricity.")}</dd>
          <dt>EU ETS</dt><dd>{t("Sistem perdagangan emisi Uni Eropa. Bahan baku dari negara EU ETS tidak dihitung ulang.", "The EU emissions trading system. Inputs from EU ETS countries are not counted again.")}</dd>
        </dl>
      </details>
    </section>
  );
}

/** Prekursor: dihitung (barang Annex I asal non-EU ETS) atau dikeluarkan, beserta sumber SEE-nya (Annex IV titik 3 & 4.1). */
function PrecursorTable({ rows }: { rows: CbamPrecursor[] }) {
  const t = useT();
  const STATUS = {
    counted: { tone: "ok" as const, label: t("Dihitung", "Counted") },
    unclassified: { tone: "warn" as const, label: t("Kode CN kosong", "No CN code") },
    excluded: { tone: "neutral" as const, label: t("Dikeluarkan", "Excluded") },
  };
  const METHOD: Record<CbamPrecursor["method"], string> = {
    supplier: t("SEE pemasok", "Supplier SEE"), supplier_total: t("SEE pemasok (total)", "Supplier SEE (total)"),
    default: t("Nilai bawaan + mark-up", "Default + mark-up"), none: "—",
  };
  return (
    <div style={{ marginTop: 18 }}>
      <h3 className="cb-h3">{t("Prekursor (EE_InpMat) — hanya barang Annex I dari negara di luar EU ETS", "Precursors (EE_InpMat) — Annex I goods from outside the EU ETS only")}</h3>
      <div className="table-wrap">
        <table className="table cards">
          <thead><tr><th>{t("Material", "Material")}</th><th>{t("Kode CN · sektor", "CN code · sector")}</th><th>{t("Asal", "Origin")}</th><th className="num">{t("Massa (t)", "Mass (t)")}</th><th>Status</th><th className="num">SEE dir / indir</th><th className="num">t CO₂e</th></tr></thead>
          <tbody>
            {rows.map((p, i) => (
              <tr key={`${p.name}-${i}`}>
                <td className="primary"><b className="small wrap">{p.name}</b>{(p.reason || p.notes.length > 0) && <div className="tiny muted wrap">{[p.status === "excluded" ? p.reason : "", ...p.notes].filter(Boolean).join(" · ")}</div>}</td>
                <td data-label={t("Kode CN · sektor", "CN code · sector")} className="small"><span className="mono">{p.cn_code || "—"}</span>{p.sector_name && <div className="tiny muted">{p.sector_name}</div>}</td>
                <td data-label={t("Asal", "Origin")} className="small">{p.country || "—"}</td>
                <td data-label={t("Massa (t)", "Mass (t)")} className="num">{num(p.quantity_t, 1)}</td>
                <td data-label="Status"><Badge tone={STATUS[p.status].tone}>{STATUS[p.status].label}</Badge>{p.status !== "excluded" && <div className="tiny muted">{METHOD[p.method]}{p.default_basis && (p.default_basis.startsWith("country:") ? ` · ${p.default_basis.slice(8)}` : t(" · sektor", " · sector"))}</div>}</td>
                <td data-label="SEE dir / indir" className="num mono">{p.status === "excluded" ? "—" : `${num(p.see_dir, 3)} / ${num(p.see_indir, 3)}`}</td>
                <td data-label="t CO₂e" className="num mono">{p.status === "excluded" ? <span className="muted">({num(p.emb_dir_t, 1)})</span> : num(p.emb_dir_t + p.emb_indir_t, 1)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/** Estimasi sertifikat CBAM: 1 sertifikat = 1 t CO₂e (Pasal 3 angka 24); urutan Pasal 6(2)(c). */
function CertificateBlock({ c }: { c: CbamCertificates }) {
  const t = useT();
  const pct = (x: number) => `${num(x * 100, x < 0.1 ? 1 : 0)}%`;
  return (
    <div className="cert-box" aria-label={t("Sertifikat CBAM", "CBAM certificates")}>
      <div className="cert-head">
        <div>
          <b>{t("Sertifikat CBAM", "CBAM certificates")}</b>
          <span className="tiny muted"> · {t("1 sertifikat = 1 t CO₂e (Pasal 3 angka 24)", "1 certificate = 1 t CO₂e (Art. 3(24))")}</span>
        </div>
        <Badge tone={c.mandatory ? "info" : "neutral"}>{c.mandatory ? t("Wajib bagi importir", "Mandatory for importers") : t("Ilustrasi sukarela", "Voluntary illustration")}</Badge>
      </div>
      <div className="cert-steps">
        <div><small>{t("Emisi tertanam", "Embedded emissions")}</small><b className="mono">{num(c.gross)}</b><span className="tiny muted">{t("sertifikat", "certificates")}</span></div>
        <span aria-hidden="true">×</span>
        <div><small>{t("Porsi kewajiban · Pasal 31", "Obligation share · Art. 31")}</small><b className="mono">{pct(c.obligation_share)}</b>
          <span className="tiny muted">{c.obligation_share_source === "manual" ? t("diisi manual", "manual") : t(`jadwal ${c.year ?? ""}`, `${c.year ?? ""} schedule`)}</span></div>
        <span aria-hidden="true">−</span>
        <div><small>{t("Harga karbon dibayar · Pasal 9", "Carbon price paid · Art. 9")}</small><b className="mono">{num(c.price_reduction, 2)}</b><span className="tiny muted">{t("sertifikat", "certificates")}</span></div>
        <span aria-hidden="true">=</span>
        <div className="cert-net"><small>{t("Diserahkan importir", "To surrender")}</small><b className="mono">{num(c.net)}</b>
          <span className="tiny muted">{c.cost_eur != null ? `≈ EUR ${num(c.cost_eur, 0)}` : t("isi harga sertifikat", "set certificate price")}</span></div>
      </div>
      <div className="table-wrap">
        <table className="table cards">
          <thead><tr><th>{t("Produk", "Product")}</th><th className="num">{t("Sertifikat per t produk", "Certificates per t product")}</th><th className="num">{t("Total (sebelum penyesuaian)", "Total (before adjustment)")}</th><th className="num">{t("Setelah Pasal 31", "After Art. 31")}</th></tr></thead>
          <tbody>{c.per_product.map((p) => (
            <tr key={p.code}><td className="primary"><b>{p.code}</b> <span className="tiny muted">{p.name}</span></td>
              <td className="num mono" data-label={t("Sertifikat per t", "Certificates per t")}>{num(p.certificates_per_t, 5)}</td>
              <td className="num mono" data-label={t("Total", "Total")}>{num(p.gross)}</td>
              <td className="num mono" data-label={t("Setelah Pasal 31", "After Art. 31")}>{num(p.adjusted)}</td></tr>
          ))}</tbody>
        </table>
      </div>
      <ul className="cert-notes tiny muted">
        {c.deadlines.declaration_surrender && <li>{t(`Deklarasi & penyerahan: paling lambat ${c.deadlines.declaration_surrender} (Pasal 6, 22).`, `Declaration & surrender: by ${c.deadlines.declaration_surrender} (Art. 6, 22).`)}</li>}
        <li>{t(`Saldo minimum akhir triwulan (80%, Pasal 22(2)): ${c.quarterly_min.map((q) => num(q)).join(" · ")}`, `Minimum end-of-quarter balance (80%, Art. 22(2)): ${c.quarterly_min.map((q) => num(q)).join(" · ")}`)}</li>
        <li>{t(`Pembelian kembali ${c.deadlines.repurchase_limit}; ${c.deadlines.cancellation}.`, `Repurchase ${c.deadlines.repurchase_limit}; ${c.deadlines.cancellation}.`)}</li>
        <li>{t("Sertifikat dibeli dan diserahkan deklaran CBAM resmi (importir di UE). Angka ini estimasi untuk dibagikan ke importir.", "Certificates are bought and surrendered by the authorised CBAM declarant (EU importer). This is an estimate to share with importers.")}</li>
        {c.notes.map((n) => <li key={n}>{n}</li>)}
      </ul>
    </div>
  );
}

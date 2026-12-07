"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { IconFile, IconSearch, IconX } from "@/components/Icons";
import { MonthlyBars } from "@/components/charts";
import { Empty, ErrorBox, Loading, PageHead, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { nice, num } from "@/lib/format";
import { useT } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { ActivityData } from "@/lib/types";

const ORDER = ["material", "listrik", "bbm", "pupuk", "lahan", "produksi", "pome", "transport", "b3", "air"];

/** Angka hasil validasi yang masuk ke rumus, lengkap dengan dokumen dan baris asalnya. */
export default function DataPage() {
  const t = useT();
  const { period, isAdmin, epoch } = useSession();
  const CAT: Record<string, string> = {
    material: t("Pasokan material", "Material supply"), listrik: t("Energi & listrik", "Energy & electricity"), bbm: t("BBM energi fosil", "Fossil fuel"),
    pupuk: t("Pupuk aplikasi kebun", "Fertiliser application"), lahan: t("Lahan kebun & panen", "Plantation land & harvest"),
    produksi: t("Pabrik & produksi", "Mill & production"), pome: t("Limbah cair (POME)", "Wastewater (POME)"),
    transport: t("Transportasi & logistik", "Transport & logistics"), b3: t("Limbah padat & B3", "Solid & hazardous waste"), air: t("Air & bukti pendukung", "Water & supporting evidence"),
    proses: t("Emisi proses industri", "Industrial process emissions"),
  };
  const [q, setQ] = useState("");
  const [cat, setCat] = useState("");
  const { data, error, loading, reload } = useLoad(
    () => (period ? api<ActivityData>(`/api/periods/${period.id}/activity`) : Promise.resolve(null)), [period?.id, epoch]);

  const months = useMemo(() => {
    const out: (number | null)[] = Array(12).fill(null);
    data?.rows.filter((r) => r.category === "listrik" && r.unit === "kWh" && r.sources.some((s) => /\d{4}-\d{2}/.test(s.note || "")))
      .forEach((r) => r.sources.forEach((s) => {
        const m = /(\d{4})-(\d{2})/.exec(s.note || "");
        if (m && Number(m[1]) === period?.year) {
          const i = Number(m[2]) - 1;
          out[i] = (out[i] ?? 0) + s.value;
        }
      }));
    return out;
  }, [data, period?.year]);

  if (!period) return null;
  if (loading && !data) return <Loading rows={2} />;
  if (error) return <ErrorBox error={error} onRetry={() => reload()} />;
  if (!data) return null;

  const s = data.summary;
  const grouped = ORDER.map((c) => ({ c, rows: data.rows.filter((r) => r.category === c) })).filter((g) => g.rows.length || data.defaults_used[g.c]);
  const filled = months.filter((m) => m !== null).length;
  const procT = data.rows.filter((r) => r.category === "proses" && r.unit === "t").reduce((n, r) => n + r.value, 0);
  const totalRows = grouped.reduce((n, g) => n + g.rows.length, 0);
  const totalDocs = new Set(data.rows.flatMap((r) => r.sources.map((x) => x.doc_id))).size;
  const needle = q.trim().toLowerCase();
  const shown = grouped.filter((g) => !cat || g.c === cat)
    .map((g) => ({ ...g, rows: needle ? g.rows.filter((r) => `${r.metric} ${r.unit} ${r.sources.map((x) => x.doc_name).join(" ")}`.toLowerCase().includes(needle)) : g.rows }))
    .filter((g) => g.rows.length || (!needle && data.defaults_used[g.c]));
  const shownRows = shown.reduce((n, g) => n + g.rows.length, 0);

  const groupSources = (src: ActivityData["rows"][number]["sources"]) => {
    const m = new Map<number, { doc_id: number; doc_name: string; rows: number; value: number }>();
    src.forEach((x) => {
      const g = m.get(x.doc_id) ?? { doc_id: x.doc_id, doc_name: x.doc_name, rows: 0, value: 0 };
      g.rows += 1;
      g.value += x.value;
      m.set(x.doc_id, g);
    });
    return [...m.values()];
  };

  return (
    <>
      <PageHead title={t("Data aktivitas", "Activity data")}
        description={t("Angka dari dokumen yang sudah diajukan dan disetujui, dijumlahkan per kategori dalam satuan baku. Inilah yang dikalikan dengan faktor emisi.",
          "Figures from submitted and approved documents, summed per category in standard units. These are multiplied by the emission factors.")} />

      <div className="kpis">
        <div className="kpi">{s.ffb_processed_t > 0
          ? <><div className="k">{t("TBS diolah", "FFB processed")}</div><div className="v">{num(s.ffb_processed_t)}<small>t</small></div></>
          : <><div className="k">{t("Produksi", "Production")}</div><div className="v">{num(s.products.reduce((n, p) => n + p.tonnes, 0))}<small>t</small></div></>}<div className="d">{s.products.map((p) => `${p.code} ${num(p.tonnes)} t`).join(" · ") || "—"}</div></div>
        <div className="kpi"><div className="k">{t("Listrik dibeli", "Electricity purchased")}</div><div className="v">{num(s.electricity_mwh, 1)}<small>MWh</small></div><div className="d">{t(`${filled} dari 12 bulan`, `${filled} of 12 months`)}</div></div>
        <div className="kpi"><div className="k">{t("BBM", "Fuel")}</div><div className="v">{num(s.fuel_l)}<small>L</small></div><div className="d">{t("semua jenis", "all fuel types")}</div></div>
        {s.n_applied_t > 0
          ? <div className="kpi"><div className="k">{t("Nitrogen diaplikasikan", "Nitrogen applied")}</div><div className="v">{num(s.n_applied_t, 1)}<small>t N</small></div><div className="d">{t("pupuk kimia & organik", "chemical & organic")}</div></div>
          : <div className="kpi"><div className="k">{t("Bahan proses", "Process inputs")}</div><div className="v">{num(procT, 1)}<small>t</small></div><div className="d">{t("karbonat, reduktor, gas proses", "carbonates, reductants, process gases")}</div></div>}
      </div>

      {Object.entries(data.defaults_used).map(([k, why]) => (
        <div key={k} className="banner warn">
          <span className="grow"><b>{CAT[k] ?? k}</b> · {why}</span>
          {!isAdmin && <Link href="/dokumen#unggah" className="btn warn sm">{t("Unggah dokumen", "Upload document")}</Link>}
        </div>
      ))}

      <div className="split">
        <section className="panel" aria-label={t("Listrik per bulan", "Electricity per month")}>
          <div className="panel-head"><div><h2>{t("Listrik dibeli per bulan", "Electricity purchased per month")}</h2><div className="sub">{t(`${filled} dari 12 bulan ada tagihannya`, `${filled} of 12 months have a bill`)}</div></div></div>
          {filled ? <MonthlyBars values={months} unit="kWh" label={t("Pemakaian listrik per bulan", "Electricity use per month")} /> : <Empty title={t("Belum ada tagihan listrik tervalidasi", "No validated electricity bills yet")} />}
          {filled > 0 && filled < 12 && <p className="tiny muted" style={{ marginTop: 6 }}>{t("Kotak putus-putus adalah bulan yang belum punya tagihan.", "Dashed boxes are months without a bill.")}</p>}
        </section>
        <section className="panel" aria-label={t("Penjelasan", "Explanation")}>
          <div className="panel-head"><h2>{t("Dari dokumen ke angka baku", "From documents to standard units")}</h2></div>
          <ul className="small" style={{ margin: 0, paddingLeft: 18, display: "flex", flexDirection: "column", gap: 8, color: "var(--ink-2)" }}>
            <li>{t("Satuan diseragamkan: kg menjadi ton, kWh menjadi MWh, liter tetap liter.", "Units are standardised: kg to tonnes, kWh to MWh, litres stay litres.")}</li>
            <li>{t("Pupuk dihitung sebagai nitrogen: massa × kadar N.", "Fertiliser counts as nitrogen: mass × N content.")}</li>
            <li>{t("Biosolar dipisah bagian fosil dan biogeniknya (B40 = 60% fosil).", "Biodiesel is split into fossil and biogenic parts (B40 = 60% fossil).")}</li>
            <li>{t("Tagihan PLN dengan blok LWBP dan WBP dihitung sebagai satu tagihan per bulan.", "PLN bills with LWBP and WBP blocks count as one bill per month.")}</li>
            <li>{t("Dokumen yang belum diajukan tidak ikut dijumlah.", "Documents not yet submitted are not counted.")}</li>
          </ul>
        </section>
      </div>

      <section className="dt-card" aria-label={t("Tabel data aktivitas", "Activity data table")}>
        <div className="dt-toolbar">
          <div className="dt-title">
            <h2>{t("Rincian data aktivitas", "Activity data details")}</h2>
            <span>{t(`${totalRows} data dari ${totalDocs} dokumen`, `${totalRows} items from ${totalDocs} documents`)}</span>
          </div>
          <label className="dt-search">
            <IconSearch size={15} />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("Cari data atau dokumen…", "Search data or documents…")} aria-label={t("Cari", "Search")} />
            {q && <button type="button" onClick={() => setQ("")} aria-label={t("Hapus pencarian", "Clear search")}><IconX size={13} /></button>}
          </label>
        </div>
        {grouped.length > 1 && (
          <div className="dt-chips" role="tablist">
            <button type="button" role="tab" aria-selected={cat === ""} className={cat === "" ? "on" : ""} onClick={() => setCat("")}>{t("Semua", "All")}<b>{totalRows}</b></button>
            {grouped.map((g) => (
              <button key={g.c} type="button" role="tab" aria-selected={cat === g.c} className={cat === g.c ? "on" : ""} onClick={() => setCat(cat === g.c ? "" : g.c)}>
                {CAT[g.c] ?? g.c}<b>{g.rows.length}</b>
              </button>
            ))}
          </div>
        )}
        {grouped.length === 0 ? <Empty title={t("Belum ada data aktivitas", "No activity data yet")}>{t("Ajukan dokumen agar angkanya muncul di sini.", "Submit documents so their figures show up here.")}</Empty>
          : shown.length === 0 ? <Empty title={t("Tidak ada yang cocok", "Nothing matches")}>{t("Ubah kata kunci atau filter kategori.", "Change the keyword or category filter.")}</Empty> : (
          <div className="dt-scroll">
            <table className="dt">
              <colgroup><col style={{ width: 52 }} /><col /><col style={{ width: 190 }} /><col style={{ width: "36%" }} /></colgroup>
              <thead>
                <tr><th>#</th><th>{t("Data aktivitas", "Activity data")}</th><th className="num">{t("Jumlah", "Amount")}</th><th>{t("Dokumen sumber", "Source documents")}</th></tr>
              </thead>
              {shown.map((g) => (
                <tbody key={g.c}>
                  <tr className="dt-group">
                    <td colSpan={4}>
                      <span className={`dt-dot c-${g.c}`} />{CAT[g.c] ?? g.c}
                      <span className="dt-pill">{g.rows.length}</span>
                    </td>
                  </tr>
                  {data.defaults_used[g.c] && !g.rows.length && (
                    <tr><td /><td colSpan={3} className="dt-default">{t("Memakai nilai bawaan literatur sampai dokumen asli diunggah.", "Using literature defaults until a real document is uploaded.")}</td></tr>
                  )}
                  {g.rows.map((r, i) => (
                    <tr key={r.metric + r.unit}>
                      <td className="dt-no">{i + 1}</td>
                      <td className="dt-metric">{r.metric}</td>
                      <td className="num"><span className="dt-val">{nice(r.value)}</span><span className="dt-unit">{r.unit}</span></td>
                      <td>
                        <div className="dt-docs">
                          {groupSources(r.sources).map((x) => (
                            <Link key={x.doc_id} href={`/dokumen/${x.doc_id}`} className="dt-doc" title={`${x.doc_name} · ${nice(x.value)} ${r.unit}`}>
                              <IconFile size={13} /><span>{x.doc_name}</span>{x.rows > 1 && <em>{x.rows}×</em>}
                            </Link>
                          ))}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              ))}
            </table>
          </div>
        )}
        {grouped.length > 0 && (
          <div className="dt-foot">
            <span>{t(`Menampilkan ${shownRows} dari ${totalRows} data`, `Showing ${shownRows} of ${totalRows} items`)}</span>
            <span>{t("Klik dokumen untuk melihat baris asalnya", "Click a document to see its source rows")}</span>
          </div>
        )}
      </section>
    </>
  );
}

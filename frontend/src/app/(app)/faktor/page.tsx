"use client";

import { Fragment, useState } from "react";
import { IconPlus } from "@/components/Icons";
import { Badge, Button, Dialog, ErrorBox, Loading, PageHead, useLoad, useToast } from "@/components/ui";
import { api } from "@/lib/api";
import { sig, toDecimal, when } from "@/lib/format";
import { useT } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { Factor } from "@/lib/types";

type T = (id: string, en: string) => string;

/** Nilai bawaan prekursor CBAM: hanya dipakai bila ada prekursor Annex I tanpa SEE pemasok (Reg. 2025/2083 Annex IV titik 4.1).
 *  Kode per negara asal: prec_def_<sektor>_<dir|indir>_<ISO>, dipakai sebelum nilai bawaan sektor. */
const SECTORS = ["besi_baja", "aluminium", "semen", "pupuk", "hidrogen"] as const;
const isPrecursor = (code: string) => code.startsWith("prec_def_");
const isCountryDefault = (code: string) => /^prec_def_[a-z_]+_(dir|indir)_[A-Z]{2}$/.test(code);

/** Kelompok faktor menurut sumber emisi, beserta posisinya terhadap batas CBAM (Annex IV Reg. 2023/956). */
const GROUPS = (t: T): { key: string; title: string; codes: string[]; cbam: "in" | "out"; note: string }[] => [
  { key: "fuel", title: t("Bahan bakar", "Fuels"), codes: ["diesel_co2", "gasoline_co2", "fuel_oil_co2", "lpg_co2"], cbam: "in",
    note: t("Dalam batas CBAM untuk sumber stasioner (genset, boiler). BBM kendaraan dan alat berat di luar batas.", "Inside the CBAM boundary for stationary sources (gensets, boilers). Vehicle and machinery fuel is outside.") },
  { key: "power", title: t("Listrik", "Electricity"), codes: ["grid_ef"], cbam: "in",
    note: t("Emisi tidak langsung: E_el × EF_el. Untuk CBAM pakai nilai bawaan negara atau data aktual dengan bukti PPA/sambungan langsung.", "Indirect emissions: E_el × EF_el. For CBAM use the country default or actual data backed by a PPA/direct link.") },
  { key: "farm", title: t("Pupuk & lahan", "Fertiliser & land"), codes: ["ef1_n2o", "urea_c", "peat_co2"], cbam: "out",
    note: t("Emisi kebun. Dihitung untuk jejak karbon produk, di luar batas instalasi CBAM.", "Plantation emissions. Counted in the product footprint, outside the CBAM installation boundary.") },
  { key: "pome", title: t("Limbah cair (POME)", "Wastewater (POME)"), codes: ["pome_bo", "pome_mcf", "pome_m3_per_t_ffb", "pome_dcod_default", "biogas_ch4_fraction"], cbam: "out",
    note: t("CH₄ tidak termasuk gas rumah kaca CBAM. Dihitung untuk jejak karbon produk.", "CH₄ is not a CBAM greenhouse gas. Counted in the product footprint.") },
  { key: "precursor", title: t("Nilai bawaan prekursor CBAM", "CBAM precursor default values"), codes: [], cbam: "in",
    note: t("Hanya dipakai bila ada material Annex I (kode CN baja, aluminium, semen, pupuk, hidrogen) dari negara di luar EU ETS tanpa SEE pemasok. Nilai per negara asal dipakai lebih dulu; tanpa itu dipakai nilai sektor. Nilai × (1 + mark-up). Reg. (EU) 2025/2083 Annex IV titik 4.1.",
      "Only used for Annex I materials (steel, aluminium, cement, fertiliser, hydrogen CN codes) from outside the EU ETS without a supplier SEE. Country-of-origin values are used first; otherwise the sector value. Value × (1 + mark-up). Reg. (EU) 2025/2083 Annex IV point 4.1.") },
  { key: "logistics", title: t("Transportasi & limbah padat", "Transport & solid waste"), codes: ["truck_tkm", "waste_default"], cbam: "out",
    note: t("Transportasi antarlokasi dan pengolahan limbah di luar instalasi tidak termasuk batas CBAM.", "Transport between sites and off-site waste treatment are outside the CBAM boundary.") },
];

/** "Rujukan. Ganti dengan …" → rujukan + tindakan yang perlu dilakukan. */
function splitSource(src: string): { ref: string; action: string | null } {
  const m = src.match(/^(.*?)(?:[.;]\s*|\s+)((?:Ganti|Replace|untuk pelaporan CBAM)[^]*)$/i);
  return m ? { ref: m[1].trim(), action: m[2].trim() } : { ref: src, action: null };
}

/** Faktor emisi perusahaan. Admin peninjau mengubah & menyetujui; perusahaan melihat. */
export default function FaktorPage() {
  const t = useT();
  const { isAdmin, epoch } = useSession();
  const toast = useToast();
  const { data, error, loading, reload, setData } = useLoad(() => api<Factor[]>("/api/factors"), [epoch]);
  const [editing, setEditing] = useState<Factor | null>(null);
  const [form, setForm] = useState({ value: "", source: "" });
  const [busy, setBusy] = useState<number | null>(null);
  const [country, setCountry] = useState<{ sector: (typeof SECTORS)[number]; country: string; dir: string; indir: string; source: string } | null>(null);
  const [filter, setFilter] = useState<"all" | "action" | "draft">("all");
  const [openGroups, setOpenGroups] = useState<Record<string, boolean>>({});

  if (loading && !data) return <Loading rows={1} />;
  if (error) return <ErrorBox error={error} onRetry={() => reload()} />;
  const rows = data ?? [];
  // faktor sesuai kebutuhan (nilai bawaan prekursor) tidak dihitung sebagai draf yang menahan laporan
  const drafts = rows.filter((f) => f.status === "draft" && !isPrecursor(f.code)).length;
  const replace = (f: Factor) => setData(rows.map((x) => (x.id === f.id ? f : x)));
  const known = GROUPS(t).flatMap((g) => g.codes);
  const inGroup = (key: string, codes: string[]) => (f: Factor) => (key === "precursor" ? isPrecursor(f.code) : codes.includes(f.code));
  const others = rows.filter((f) => !known.includes(f.code) && !isPrecursor(f.code));
  const needOwn = rows.filter((f) => !isPrecursor(f.code) && splitSource(f.source).action).length;

  /** Perlu tindakan: draf, atau masih nilai awal literatur yang harus diganti data sendiri (nilai bawaan prekursor dikecualikan:
   *  hanya dipakai bila dibutuhkan). */
  const needsAction = (f: Factor) => !isPrecursor(f.code) && (f.status === "draft" || !!splitSource(f.source).action);
  const visible = (f: Factor) => filter === "all" || (filter === "draft" ? f.status === "draft" : needsAction(f));
  const actionCount = rows.filter(needsAction).length;

  /** Satu kelompok faktor: tabel dengan rujukan, catatan tindakan, status, dan aksi admin (fungsi render, bukan komponen, agar tidak dipasang ulang).
   *  Terlipat kecuali ada faktor yang perlu tindakan, atau filter sedang dipakai. */
  const renderGroup = (key: string, title: string, note: string, cbam: "in" | "out" | null, all: Factor[]) => {
    const list = all.filter(visible);
    if (!list.length) return null;
    const pending = all.filter(needsAction).length;
    const open = filter !== "all" || (openGroups[key] ?? pending > 0);
    return (
    <section key={key} className={`panel flush fx-group ${open ? "" : "closed"}`}>
      <button type="button" className="fx-head" aria-expanded={open} onClick={() => setOpenGroups({ ...openGroups, [key]: !open })}>
        <div>
          <h2><span className="fx-caret" aria-hidden="true">▸</span>{title}</h2>
          <p>{note}</p>
        </div>
        <span className="fx-meta">
          {key === "precursor" ? <Badge tone="info">{t("Dipakai bila diperlukan", "Used when needed")}</Badge>
            : pending > 0 ? <Badge tone="warn">{t(`${pending} perlu tindakan`, `${pending} need action`)}</Badge> : <Badge tone="ok">{t("Lengkap", "Complete")}</Badge>}
          <span className="tiny muted">{t(`${all.length} faktor`, `${all.length} factors`)}</span>
          {cbam && <span className={`fx-cbam ${cbam}`}>{cbam === "in" ? t("Dalam batas CBAM", "Inside CBAM boundary") : t("Di luar batas CBAM", "Outside CBAM boundary")}</span>}
        </span>
      </button>
      {open && <div className="table-wrap">
        <table className="table cards fx-table">
          <thead><tr><th>{t("Faktor", "Factor")}</th><th className="num">{t("Nilai", "Value")}</th><th>{t("Satuan", "Unit")}</th><th>{t("Rujukan", "Reference")}</th><th>Status</th>{isAdmin && <th />}</tr></thead>
          <tbody>
            {list.map((f) => {
              const src = splitSource(f.source);
              return (
                <tr key={f.id}>
                  <td className="primary"><b className="wrap">{f.name}</b><div className="tiny muted mono">{f.code} · v{f.version}</div></td>
                  <td data-label={t("Nilai", "Value")} className="num fx-val">{sig(f.value)}</td>
                  <td data-label={t("Satuan", "Unit")} className="small mono fx-unit">{f.unit}</td>
                  <td data-label={t("Rujukan", "Reference")} className="small fx-src">
                    <span className="wrap">{src.ref}</span>
                    {src.action && <span className="fx-action">{src.action}</span>}
                  </td>
                  <td data-label="Status">
                    {f.status === "approved" ? <Badge tone="ok">{t("Disetujui", "Approved")}</Badge> : <Badge tone="warn">{t("Draf", "Draft")}</Badge>}
                    {f.approved_at && <div className="tiny muted">{when(f.approved_at)}</div>}
                  </td>
                  {isAdmin && (
                    <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                      <Button size="sm" variant="ghost" onClick={() => { setEditing(f); setForm({ value: f.value, source: f.source }); }}>{t("Ubah", "Edit")}</Button>
                      {f.status === "draft" && <Button size="sm" variant="primary" loading={busy === f.id} onClick={() => approve(f)}>{t("Setujui", "Approve")}</Button>}
                      {isCountryDefault(f.code) && <Button size="sm" variant="ghost" loading={busy === -f.id} onClick={() => remove(f)}>{t("Hapus", "Delete")}</Button>}
                    </td>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>}
    </section>
    );
  };

  const approve = async (f: Factor) => {
    setBusy(f.id);
    try {
      replace(await api<Factor>(`/api/factors/${f.id}/approve`, { method: "POST" }));
      toast(t(`${f.name} disetujui. Jalankan ulang kalkulasi.`, `${f.name} approved. Run the calculation again.`));
    } catch (e) {
      toast((e as Error).message, "error");
    } finally {
      setBusy(null);
    }
  };
  const remove = async (f: Factor) => {
    setBusy(-f.id);
    try {
      await api(`/api/factors/${f.id}`, { method: "DELETE" });
      setData(rows.filter((x) => x.id !== f.id));
      toast(t(`${f.name} dihapus`, `${f.name} deleted`));
    } catch (e) {
      toast((e as Error).message, "error");
    } finally {
      setBusy(null);
    }
  };
  const saveCountry = async () => {
    if (!country) return;
    const dir = toDecimal(country.dir), indir = toDecimal(country.indir);
    if (dir === null || indir === null) return toast(t("Nilai langsung dan tidak langsung harus angka", "Direct and indirect values must be numbers"), "error");
    if (country.source.trim().length < 3) return toast(t("Tuliskan sumber nilai bawaan", "Enter the source of the default value"), "error");
    setBusy(0);
    try {
      const saved = await api<Factor[]>("/api/factors/precursor-defaults", { body: {
        sector: country.sector, country: country.country.trim(), value_dir: dir, value_indir: indir, source: country.source.trim() } });
      setData([...rows.filter((x) => !saved.some((y) => y.id === x.id)), ...saved]);
      setCountry(null);
      toast(t("Nilai bawaan per negara disimpan sebagai draf", "Country default saved as a draft"));
    } catch (e) {
      toast((e as Error).message, "error");
    } finally {
      setBusy(null);
    }
  };
  const save = async () => {
    if (!editing) return;
    const value = toDecimal(form.value);
    if (value === null) return toast(t("Nilai faktor harus angka", "The factor value must be a number"), "error");
    if (form.source.trim().length < 3) return toast(t("Tuliskan sumber faktor", "Enter the factor source"), "error");
    setBusy(editing.id);
    try {
      replace(await api<Factor>(`/api/factors/${editing.id}`, { method: "PUT", body: { value, source: form.source.trim() } }));
      setEditing(null);
      toast(t("Faktor diperbarui sebagai versi baru (draf)", "Factor updated as a new version (draft)"));
    } catch (e) {
      toast((e as Error).message, "error");
    } finally {
      setBusy(null);
    }
  };

  return (
    <>
      <PageHead title={t("Faktor emisi", "Emission factors")}
        description={isAdmin
          ? t("Nilai pengali untuk setiap sumber emisi perusahaan ini. Perubahan membuat versi baru berstatus draf yang perlu Anda setujui.",
            "Multipliers for each emission source of this company. Changes create a new draft version that you need to approve.")
          : t("Nilai pengali untuk setiap sumber emisi. Faktor dikelola dan disetujui oleh admin peninjau.",
            "Multipliers for each emission source. Factors are managed and approved by your reviewer.")}>
        {drafts ? <Badge tone="warn" pip>{t(`${drafts} draf`, `${drafts} drafts`)}</Badge> : <Badge tone="ok" pip>{t("Semua disetujui", "All approved")}</Badge>}
      </PageHead>
      <section className="db-strip fx-strip" aria-label={t("Ringkasan faktor", "Factor summary")}>
        <div className="db-cell"><span className="db-k">{t("Faktor", "Factors")}</span><b className="db-v">{rows.filter((f) => !isPrecursor(f.code)).length}</b><span className="db-u">{t(`dipakai perhitungan · +${rows.filter((f) => isPrecursor(f.code)).length} bila diperlukan`, `used in calculations · +${rows.filter((f) => isPrecursor(f.code)).length} when needed`)}</span></div>
        <div className="db-cell"><span className="db-k">{t("Disetujui", "Approved")}</span><b className="db-v">{rows.filter((f) => f.status === "approved").length}</b><span className="db-u">{t("oleh admin peninjau", "by the reviewer")}</span></div>
        <div className="db-cell"><span className="db-k">{t("Draf", "Draft")}</span><b className={`db-v ${drafts ? "warn" : ""}`}>{drafts}</b><span className="db-u">{drafts ? t("hasil kalkulasi masih draf", "results stay draft") : t("tidak ada", "none")}</span></div>
        <div className="db-cell"><span className="db-k">{t("Perlu data sendiri", "Need own data")}</span><b className={`db-v ${needOwn ? "warn" : ""}`}>{needOwn}</b><span className="db-u">{t("nilai awal literatur", "literature starting values")}</span></div>
      </section>

      <div className="inline" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: 10 }}>
        <div className="segmented" role="group" aria-label={t("Saring faktor", "Filter factors")}>
          {([["all", t("Semua", "All")], ["action", t(`Perlu tindakan (${actionCount})`, `Needs action (${actionCount})`)],
             ["draft", t("Draf", "Draft")]] as const).map(([k, l]) => (
            <button key={k} type="button" aria-pressed={filter === k} onClick={() => setFilter(k)}>{l}</button>
          ))}
        </div>
        {filter === "all" && (
          <div className="inline" style={{ gap: 6 }}>
            <Button size="sm" variant="ghost" onClick={() => setOpenGroups(Object.fromEntries(GROUPS(t).map((g) => [g.key, true]).concat([["other", true]])))}>{t("Buka semua", "Expand all")}</Button>
            <Button size="sm" variant="ghost" onClick={() => setOpenGroups(Object.fromEntries(GROUPS(t).map((g) => [g.key, false]).concat([["other", false]])))}>{t("Lipat semua", "Collapse all")}</Button>
          </div>
        )}
      </div>

      {GROUPS(t).map((g) => {
        const list = rows.filter(inGroup(g.key, g.codes)).sort((a, b) => (g.key === "precursor" ? a.code.localeCompare(b.code) : 0));
        const rendered = list.length ? renderGroup(g.key, g.title, g.note, g.cbam, list) : null;
        if (!rendered) return null;
        return (
          <Fragment key={g.key}>
            {rendered}
            {g.key === "precursor" && isAdmin && (
              <div className="inline" style={{ justifyContent: "flex-end", marginTop: -6 }}>
                <Button size="sm" onClick={() => setCountry({ sector: "besi_baja", country: "", dir: "", indir: "", source: "" })}>
                  <IconPlus size={14} />{t("Tambah nilai bawaan per negara asal", "Add a default per country of origin")}</Button>
              </div>
            )}
          </Fragment>
        );
      })}
      {others.length > 0 && renderGroup("other", t("Faktor lainnya", "Other factors"), t("Faktor tambahan perusahaan.", "Additional company factors."), null, others)}

      <Dialog open={!!country} title={t("Nilai bawaan prekursor per negara", "Precursor default per country")} onClose={() => setCountry(null)}
        actions={<><Button variant="ghost" onClick={() => setCountry(null)}>{t("Batal", "Cancel")}</Button><Button variant="primary" loading={busy === 0} onClick={saveCountry}>{t("Simpan sebagai draf", "Save as draft")}</Button></>}>
        <p className="tiny muted">{t("Isi dari Default Values Act CBAM untuk negara asal prekursor, tanpa mark-up. Dipakai untuk material dengan negara asal ini sebelum nilai bawaan sektor.",
          "Fill in from the CBAM Default Values Act for the precursor's country of origin, without mark-up. Used for materials from this country before the sector default.")}</p>
        {country && <>
          <label className="field"><span className="label">{t("Sektor", "Sector")}</span>
            <select className="select" value={country.sector} onChange={(e) => setCountry({ ...country, sector: e.target.value as (typeof SECTORS)[number] })}>
              {SECTORS.map((x) => <option key={x} value={x}>{{ besi_baja: t("Besi & baja", "Iron & steel"), aluminium: "Aluminium", semen: t("Semen", "Cement"), pupuk: t("Pupuk", "Fertilisers"), hidrogen: t("Hidrogen", "Hydrogen") }[x]}</option>)}
            </select></label>
          <label className="field"><span className="label">{t("Negara asal (kode ISO atau nama)", "Country of origin (ISO code or name)")}</span>
            <input className="input" value={country.country} placeholder="CN" onChange={(e) => setCountry({ ...country, country: e.target.value })} autoFocus /></label>
          <label className="field"><span className="label">{t("Langsung (t CO₂e/t)", "Direct (t CO₂e/t)")}</span>
            <input className="input num" inputMode="decimal" value={country.dir} onChange={(e) => setCountry({ ...country, dir: e.target.value })} /></label>
          <label className="field"><span className="label">{t("Tidak langsung (t CO₂e/t)", "Indirect (t CO₂e/t)")}</span>
            <input className="input num" inputMode="decimal" value={country.indir} onChange={(e) => setCountry({ ...country, indir: e.target.value })} /></label>
          <label className="field"><span className="label">{t("Sumber", "Source")}</span>
            <input className="input" value={country.source} placeholder={t("mis. IR (EU) 2025/2621 Annex I, CN 7318", "e.g. IR (EU) 2025/2621 Annex I, CN 7318")} onChange={(e) => setCountry({ ...country, source: e.target.value })} /></label>
        </>}
      </Dialog>

      <Dialog open={!!editing} title={editing ? t(`Ubah ${editing.name}`, `Edit ${editing.name}`) : ""} onClose={() => setEditing(null)}
        actions={<><Button variant="ghost" onClick={() => setEditing(null)}>{t("Batal", "Cancel")}</Button><Button variant="primary" loading={busy === editing?.id} onClick={save}>{t("Simpan sebagai draf", "Save as draft")}</Button></>}>
        <label className="field">
          <span className="label">{t("Nilai", "Value")} ({editing?.unit})</span>
          <input className="input num" inputMode="decimal" value={form.value} onChange={(e) => setForm({ ...form, value: e.target.value })} autoFocus />
        </label>
        <label className="field">
          <span className="label">{t("Sumber", "Source")}</span>
          <input className="input" value={form.source} onChange={(e) => setForm({ ...form, source: e.target.value })} placeholder={t("mis. Ditjen Gatrik KESDM 2024, sistem Sumatera", "e.g. KESDM grid factor 2024, Sumatra system")} />
          <span className="hint">{t("Versi baru berstatus draf dan perlu disetujui sebelum laporan dikunci.", "The new version is a draft and needs approval before the report is locked.")}</span>
        </label>
      </Dialog>
    </>
  );
}

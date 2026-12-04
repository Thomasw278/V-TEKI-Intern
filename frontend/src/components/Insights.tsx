"use client";

import { useState } from "react";
import { num, when } from "@/lib/format";
import { useT } from "@/lib/i18n";
import type { CalcPoint, Dashboard } from "@/lib/types";

type Calc = NonNullable<Dashboard["calculation"]>;
type Tone = "up" | "down" | "info" | "warn";
type Point = CalcPoint & { label: string; sub: string };

function pct(a: number, b: number) { return b ? ((a - b) / b) * 100 : 0; }

/** Kartu temuan otomatis: dihitung dari kalkulasi terakhir, riwayat versi, dan tren tahunan. */
export function InsightList({ calc, data }: { calc: Calc; data: Dashboard }) {
  const t = useT();
  const ins = data.insights;
  const items: { tone: Tone; title: string; body: string }[] = [];
  const total = calc.total_t || 0;
  const lines = [...calc.lines].filter((l) => l.value_t > 0).sort((a, b) => b.value_t - a.value_t);

  if (lines[0] && total) {
    const top = lines[0], share = (top.value_t / total) * 100;
    items.push({ tone: share >= 40 ? "warn" : "info", title: t("Sumber terbesar", "Largest source"),
      body: t(`${top.name} menyumbang ${num(share, 1)}% dari total (${num(top.value_t)} t CO₂e). Penurunan di sini paling berdampak.`,
        `${top.name} contributes ${num(share, 1)}% of the total (${num(top.value_t)} t CO₂e). Reductions here have the most impact.`) });
  }
  const vs = ins?.versions ?? [];
  if (vs.length >= 2) {
    const a = vs[vs.length - 1], b = vs[vs.length - 2], d = pct(a.total_t, b.total_t);
    if (Math.abs(d) >= 0.05) items.push({ tone: d > 0 ? "up" : "down", title: t(`Dibanding versi ${b.version}`, `Versus version ${b.version}`),
      body: t(`Total ${d > 0 ? "naik" : "turun"} ${num(Math.abs(d), 1)}% (${num(b.total_t)} → ${num(a.total_t)} t) setelah data diperbarui.`,
        `Total ${d > 0 ? "rose" : "fell"} ${num(Math.abs(d), 1)}% (${num(b.total_t)} → ${num(a.total_t)} t) after the data changed.`) });
  }
  const ys = ins?.years ?? [];
  const yi = ys.findIndex((y) => y.year === data.period.year);
  if (yi > 0) {
    const a = ys[yi], b = ys[yi - 1], d = pct(a.total_t, b.total_t);
    items.push({ tone: d > 0 ? "up" : "down", title: t(`Dibanding ${b.year}`, `Versus ${b.year}`),
      body: t(`Total emisi ${d > 0 ? "naik" : "turun"} ${num(Math.abs(d), 1)}% dari tahun sebelumnya.`,
        `Total emissions ${d > 0 ? "rose" : "fell"} ${num(Math.abs(d), 1)}% from the previous year.`) });
  }
  const defaults = lines.filter((l) => l.source === "default").reduce((s, l) => s + l.value_t, 0);
  if (defaults > 0 && total) {
    items.push({ tone: "warn", title: t("Nilai bawaan literatur", "Literature defaults"),
      body: t(`${num((defaults / total) * 100, 1)}% dari total masih memakai nilai bawaan. Unggah data aktual agar hasil lebih akurat.`,
        `${num((defaults / total) * 100, 1)}% of the total still uses default values. Upload actual data for a more accurate result.`) });
  }
  if (ins && ins.ffb_processed_t > 0 && total) {
    items.push({ tone: "info", title: t("Intensitas per ton TBS", "Intensity per tonne FFB"),
      body: t(`${num((total * 1000) / ins.ffb_processed_t, 1)} kg CO₂e untuk setiap ton TBS yang diolah (${num(ins.ffb_processed_t)} t TBS).`,
        `${num((total * 1000) / ins.ffb_processed_t, 1)} kg CO₂e per tonne of FFB processed (${num(ins.ffb_processed_t)} t FFB).`) });
  }
  if (calc.cbam && total) {
    items.push({ tone: "info", title: t("Porsi batas CBAM", "CBAM boundary share"),
      body: t(`Hanya ${num((calc.cbam.embedded_total_t / total) * 100, 1)}% dari jejak karbon yang masuk batas CBAM (pabrik).`,
        `Only ${num((calc.cbam.embedded_total_t / total) * 100, 1)}% of the footprint falls inside the CBAM (mill) boundary.`) });
  }
  if (!items.length) return null;
  const icon = { up: "▲", down: "▼", info: "i", warn: "!" } as const;
  return (
    <ul className="ix-list">
      {items.slice(0, 6).map((x) => (
        <li key={x.title} className={x.tone}>
          <span className="ix-ic" aria-hidden="true">{icon[x.tone]}</span>
          <span><b>{x.title}</b><em>{x.body}</em></span>
        </li>
      ))}
    </ul>
  );
}

/** Kolom bertumpuk langsung / listrik / hulu, per tahun atau per versi kalkulasi. */
export function TrendChart({ data }: { data: Dashboard }) {
  const t = useT();
  const ins = data.insights;
  const years: Point[] = (ins?.years ?? []).map((y) => ({ ...y, label: String(y.year), sub: `v${y.version}` }));
  const versions: Point[] = (ins?.versions ?? []).map((v) => ({ ...v, label: `v${v.version}`, sub: when(v.created_at) }));
  const [mode, setMode] = useState<"year" | "version">(years.length >= 2 ? "year" : "version");
  const [hover, setHover] = useState<number | null>(null);
  const pts = (mode === "year" ? years : versions).slice(-8);
  if (!years.length && !versions.length) return null;
  const max = Math.max(...pts.map((p) => p.total_t), 0) || 1;
  const ticks = [0, 0.5, 1].map((f) => max * f);
  const segs = [
    { k: "direct_t" as const, cls: "direct", name: t("Langsung", "Direct") },
    { k: "indirect_t" as const, cls: "indirect", name: t("Listrik", "Electricity") },
    { k: "upstream_t" as const, cls: "upstream", name: t("Hulu", "Upstream") },
  ];
  const h = hover !== null ? pts[hover] : null;

  return (
    <section className="dx-card" aria-label={t("Tren emisi", "Emission trend")}>
      <div className="dx-card-h">
        <div>
          <h2>{t("Tren emisi", "Emission trend")}</h2>
          <p>{mode === "year" ? t("Kalkulasi terakhir tiap periode, t CO₂e", "Latest calculation of each period, t CO₂e")
            : t(`Setiap versi kalkulasi periode ${data.period.year}, t CO₂e`, `Each calculation version of period ${data.period.year}, t CO₂e`)}</p>
        </div>
        <div className="dx-tabs" role="tablist" aria-label={t("Tampilan tren", "Trend view")}>
          <button role="tab" aria-selected={mode === "year"} onClick={() => { setMode("year"); setHover(null); }}>{t("Per tahun", "By year")}</button>
          <button role="tab" aria-selected={mode === "version"} onClick={() => { setMode("version"); setHover(null); }}>{t("Per versi", "By version")}</button>
        </div>
      </div>
      <div className="dx-card-b">
        {pts.length < 2 ? (
          <p className="dx-empty">{mode === "year"
            ? t("Tren tahunan muncul setelah ada kalkulasi di dua periode atau lebih.", "The yearly trend appears once two or more periods have a calculation.")
            : t("Riwayat versi muncul setelah kalkulasi dijalankan lebih dari sekali.", "Version history appears after more than one calculation run.")}</p>
        ) : null}
        {pts.length > 0 && (
          <div className="tr-chart" onMouseLeave={() => setHover(null)}>
            <div className="tr-axis" aria-hidden="true">{[...ticks].reverse().map((v, i) => <span key={i}>{num(v, 0)}</span>)}</div>
            <div className="tr-plot">
              {ticks.map((_, i) => <i key={i} className="tr-grid" style={{ bottom: `${i * 50}%` }} aria-hidden="true" />)}
              {pts.map((p, i) => (
                <button key={p.label + i} type="button" className={`tr-col ${hover === i ? "on" : ""} ${p.label === String(data.period.year) ? "cur" : ""}`}
                  onMouseEnter={() => setHover(i)} onFocus={() => setHover(i)} onBlur={() => setHover(null)}
                  aria-label={`${p.label}: ${num(p.total_t)} t CO₂e`}>
                  <span className="tr-stack" style={{ height: `${(p.total_t / max) * 100}%` }}>
                    {segs.map((s) => p[s.k] > 0 && <i key={s.k} className={s.cls} style={{ flexGrow: p[s.k] }} />)}
                  </span>
                  <span className="tr-x">{p.label}</span>
                </button>
              ))}
              {h && (
                <div className="tr-tip" role="status" style={{ left: `${((hover! + 0.5) / pts.length) * 100}%` }}>
                  <b>{h.label} <small>{h.sub}</small></b>
                  {segs.map((s) => <span key={s.k}><i className={s.cls} />{s.name}<em>{num(h[s.k])}</em></span>)}
                  <span className="tot">{t("Total", "Total")}<em>{num(h.total_t)} t</em></span>
                  {h.cbam_t != null && <span>{t("Batas CBAM", "CBAM boundary")}<em>{num(h.cbam_t)} t</em></span>}
                </div>
              )}
            </div>
          </div>
        )}
        <table className="sr-only">
          <caption>{t("Data tren emisi", "Emission trend data")}</caption>
          <thead><tr><th>{mode === "year" ? t("Tahun", "Year") : t("Versi", "Version")}</th>{segs.map((s) => <th key={s.k}>{s.name}</th>)}<th>Total</th></tr></thead>
          <tbody>{pts.map((p) => <tr key={p.label}><td>{p.label}</td>{segs.map((s) => <td key={s.k}>{num(p[s.k])}</td>)}<td>{num(p.total_t)}</td></tr>)}</tbody>
        </table>
      </div>
      <div className="dx-card-f">
        <span className="dx-legend">{segs.map((s) => <span key={s.k}><i className={s.cls} />{s.name}</span>)}</span>
      </div>
    </section>
  );
}

"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { api, superApi } from "@/lib/api";
import { UserAvatar } from "@/components/UserAvatar";
import { initials, periodLabel, roleLabel } from "@/lib/format";
import { useT } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { useSummary } from "@/lib/summary";
import type { DocumentItem } from "@/lib/types";
import {
  IconBuilding, IconCalc, IconCheck, IconChevron, IconFactor, IconFile, IconFlow, IconHistory, IconHome, IconInbox,
  IconLogout, IconMenu, IconReport, IconSeal, IconSearch, IconSend, IconSettings, IconShield, IconSidebar, IconSwap, IconTable, IconUsers, IconX,
  BrandWordmark,
} from "./Icons";
import { Badge, Toggles } from "./ui";

const COMPACT_KEY = "karbonlens.sidebar-compact";

type NavItem = { href: string; label: string; short: string; icon: ReactNode; group: string; count?: number; countTone?: "info" };

function useNav(): NavItem[] {
  const t = useT();
  const { isAdmin, isSuperadmin, company, epoch } = useSession();
  const { summary } = useSummary();
  const pathname = usePathname();
  const [pending, setPending] = useState(0);
  useEffect(() => {
    if (!isSuperadmin) return;
    superApi.exceptions("pending").then((x) => setPending(x.length)).catch(() => setPending(0));
  }, [isSuperadmin, pathname, epoch]);
  // pesan belum dibaca: diperiksa saat pindah halaman dan tiap 20 detik
  const [unread, setUnread] = useState(0);
  useEffect(() => {
    let alive = true;
    const pull = () => api<{ unread: number }>("/api/messages/unread").then((x) => alive && setUnread(x.unread)).catch(() => undefined);
    pull();
    const id = window.setInterval(pull, 20000);
    return () => { alive = false; window.clearInterval(id); };
  }, [pathname, epoch]);
  const pesan = (group: string): NavItem => ({ href: "/pesan", label: t("Pesan", "Messages"), short: t("Pesan", "Chat"), icon: <IconSend />, group, count: unread, countTone: "info" });
  const st = summary?.document_status ?? {};
  const toCheck = (st.needs_review ?? 0) + (st.rejected ?? 0);
  const submitted = st.validated ?? 0;
  const drafts = summary?.issues.find((i) => i.code === "FACTOR_DRAFT") ? Number(summary.issues.find((i) => i.code === "FACTOR_DRAFT")!.title.match(/\d+/)?.[0] ?? 0) : 0;

  if (isSuperadmin) {
    const g = t("Kebutuhan dokumen", "Document requirements");
    const a = t("Akses & jejak", "Access & trail");
    return [
      { href: "/superadmin", label: t("Ringkasan", "Overview"), short: t("Ringkasan", "Overview"), icon: <IconHome />, group: g },
      { href: "/superadmin/perusahaan", label: t("Perusahaan", "Companies"), short: t("Perusahaan", "Companies"), icon: <IconBuilding />, group: g },
      { href: "/superadmin/pengecualian", label: t("Permintaan pengecualian", "Exception requests"), short: t("Pengecualian", "Exceptions"), icon: <IconInbox />, group: g, count: pending, countTone: "info" },
      { href: "/superadmin/profil", label: t("Profil kebutuhan", "Requirement profiles"), short: t("Profil", "Profiles"), icon: <IconFlow />, group: g },
      { href: "/superadmin/katalog", label: t("Katalog dokumen", "Document catalogue"), short: t("Katalog", "Catalogue"), icon: <IconFile />, group: g },
      { href: "/superadmin/admin", label: t("Admin peninjau", "Reviewers"), short: t("Admin", "Reviewers"), icon: <IconUsers />, group: a },
      { href: "/superadmin/audit", label: t("Log audit", "Audit log"), short: t("Audit", "Audit"), icon: <IconHistory />, group: a },
      pesan(a),
      { href: "/pengaturan", label: t("Akun saya", "My account"), short: t("Akun", "Account"), icon: <IconSettings />, group: t("Pengaturan", "Settings") },
    ];
  }
  if (isAdmin) {
    const items: NavItem[] = [
      { href: "/admin", label: t("Perusahaan saya", "My companies"), short: t("Portofolio", "Portfolio"), icon: <IconBuilding />, group: t("Portofolio", "Portfolio") },
      pesan(t("Portofolio", "Portfolio")),
    ];
    if (company) {
      const g = t("Perusahaan dipilih", "Selected company");
      items.push(
        { href: "/dashboard", label: t("Ringkasan", "Overview"), short: t("Ringkasan", "Overview"), icon: <IconHome />, group: g },
        { href: "/validasi", label: t("Tinjau pengajuan", "Review submissions"), short: t("Tinjau", "Review"), icon: <IconInbox />, group: g, count: submitted, countTone: "info" },
        { href: "/dokumen", label: t("Dokumen", "Documents"), short: t("Dokumen", "Docs"), icon: <IconFile />, group: g },
        { href: "/data", label: t("Data aktivitas", "Activity data"), short: "Data", icon: <IconTable />, group: g },
        { href: "/faktor", label: t("Faktor emisi", "Emission factors"), short: t("Faktor", "Factors"), icon: <IconFactor />, group: g, count: drafts },
        { href: "/kalkulasi", label: t("Kalkulasi", "Calculation"), short: t("Hitung", "Calculate"), icon: <IconCalc />, group: g },
        { href: "/laporan", label: t("Laporan & penguncian", "Report & lock"), short: t("Laporan", "Report"), icon: <IconReport />, group: g },
        { href: "/pernyataan", label: t("Pernyataan emisi", "Emissions statement"), short: t("Pernyataan", "Statement"), icon: <IconSeal />, group: g },
      );
    }
    items.push({ href: "/pengaturan", label: company ? t("Profil & akun", "Profile & account") : t("Akun saya", "My account"), short: t("Akun", "Account"), icon: <IconSettings />, group: t("Pengaturan", "Settings") });
    return items;
  }
  const gData = t("Data & dokumen", "Data & documents");
  return [
    { href: "/dashboard", label: t("Ringkasan", "Overview"), short: t("Beranda", "Home"), icon: <IconHome />, group: t("Ikhtisar", "Overview") },
    { href: "/dokumen", label: t("Kebutuhan & unggah", "Requirements & upload"), short: t("Dokumen", "Docs"), icon: <IconFile />, group: gData },
    { href: "/validasi", label: t("Periksa & ajukan", "Check & submit"), short: t("Periksa", "Check"), icon: <IconCheck />, group: gData, count: toCheck },
    { href: "/data", label: t("Data aktivitas", "Activity data"), short: "Data", icon: <IconTable />, group: gData },
    { href: "/faktor", label: t("Faktor emisi", "Emission factors"), short: t("Faktor", "Factors"), icon: <IconFactor />, group: t("Emisi", "Emissions") },
    { href: "/kalkulasi", label: t("Kalkulasi CBAM", "CBAM calculation"), short: t("Hitung", "Calculate"), icon: <IconCalc />, group: t("Emisi", "Emissions") },
    { href: "/laporan", label: t("Tinjauan & laporan", "Review & report"), short: t("Laporan", "Report"), icon: <IconReport />, group: t("Pelaporan", "Reporting") },
    { href: "/pernyataan", label: t("Pernyataan emisi", "Emissions statement"), short: t("Pernyataan", "Statement"), icon: <IconSeal />, group: t("Pelaporan", "Reporting") },
    pesan(t("Bantuan", "Help")),
    { href: "/pengaturan", label: t("Perusahaan & akun", "Company & account"), short: t("Akun", "Account"), icon: <IconSettings />, group: t("Pengaturan", "Settings") },
  ];
}

export function AppShell({ children }: { children: ReactNode }) {
  const t = useT();
  const { user, isAdmin, isSuperadmin, company, logout } = useSession();
  const { summary, refreshSummary } = useSummary();
  const nav = useNav();
  const pathname = usePathname();
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [palette, setPalette] = useState(false);
  const [compact, setCompact] = useState(false);
  const mainRef = useRef<HTMLDivElement>(null);
  const navRef = useRef<HTMLElement>(null);
  // pil penanda menu aktif: mengikuti posisi tautan aktif dan bergeser halus saat pindah halaman
  const [pill, setPill] = useState<{ top: number; height: number; ready: boolean } | null>(null);

  // sidebar yang diciutkan diingat per peramban (pilihan tampilan, bukan data)
  useEffect(() => {
    try {
      setCompact(window.localStorage.getItem(COMPACT_KEY) === "1");
    } catch {
      /* mode privat */
    }
  }, []);
  const toggleCompact = () => setCompact((c) => {
    try {
      window.localStorage.setItem(COMPACT_KEY, c ? "0" : "1");
    } catch {
      /* mode privat */
    }
    return !c;
  });

  useEffect(() => {
    setOpen(false);
    refreshSummary();
    // konten menggulir di dalam kanvas, bukan jendela → kembalikan ke atas setiap pindah halaman
    mainRef.current?.scrollTo({ top: 0 });
  }, [pathname, refreshSummary]);

  useLayoutEffect(() => {
    const nav = navRef.current;
    if (!nav) return;
    const place = () => {
      const a = nav.querySelector<HTMLElement>('a[aria-current="page"]');
      setPill((p) => (a ? { top: a.offsetTop, height: a.offsetHeight, ready: !!p } : null));
    };
    place();
    const ro = new ResizeObserver(place);
    ro.observe(nav);
    return () => ro.disconnect();
  }, [pathname, compact, nav.length]);

  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPalette((p) => !p);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // "/superadmin" (Ringkasan) hanya aktif di halamannya sendiri; sub-halaman superadmin punya menunya masing-masing
  const isActive = (href: string) => pathname === href || (href !== "/superadmin" && pathname.startsWith(href + "/"));
  const home = isSuperadmin ? "/superadmin" : isAdmin ? "/admin" : "/dashboard";
  const current = nav.find((n) => isActive(n.href));
  const groups = nav.reduce<{ name: string; items: NavItem[] }[]>((acc, n) => {
    const g = acc.find((x) => x.name === n.group);
    if (g) g.items.push(n);
    else acc.push({ name: n.group, items: [n] });
    return acc;
  }, []);
  const tabs = isSuperadmin
    ? ["/superadmin", "/superadmin/perusahaan", "/superadmin/pengecualian", "/superadmin/admin", "/superadmin/audit"]
    : isAdmin
      ? (company ? ["/admin", "/validasi", "/dokumen", "/kalkulasi", "/laporan"] : ["/admin", "/pengaturan"])
      : ["/dashboard", "/dokumen", "/validasi", "/kalkulasi", "/laporan"];
  const tabItems = tabs.map((h) => nav.find((n) => n.href === h)).filter(Boolean) as NavItem[];
  const signOut = () => {
    logout();
    router.replace("/login");
  };

  return (
    <div className={`shell ${compact ? "compact" : ""}`}>
      {open && <div className="drawer-backdrop" onClick={() => setOpen(false)} />}
      <aside className={`sidebar ${open ? "open" : ""}`} aria-label={t("Navigasi utama", "Main navigation")}>
        <div className="inline nowrap" style={{ justifyContent: "space-between" }}>
          <Link href={home} className="brand">
            <BrandWordmark height={20} />
          </Link>
          <button className="btn ghost icon sm menu-btn" onClick={() => setOpen(false)} aria-label={t("Tutup menu", "Close menu")}><IconX size={18} /></button>
          <button className="btn ghost icon sm compact-btn" onClick={toggleCompact} aria-pressed={compact}
            aria-label={compact ? t("Lebarkan sidebar", "Expand sidebar") : t("Ciutkan sidebar", "Collapse sidebar")}
            title={compact ? t("Lebarkan sidebar", "Expand sidebar") : t("Ciutkan sidebar", "Collapse sidebar")}><IconSidebar size={17} /></button>
        </div>
        <ContextCard />
        <nav className="nav" ref={navRef}>
          {pill && <span className="nav-pill" data-ready={pill.ready} style={{ transform: `translateY(${pill.top}px)`, height: pill.height }} aria-hidden="true" />}
          {groups.map((g) => (
            <div key={g.name} style={{ display: "contents" }}>
              <div className="nav-group">{g.name}</div>
              {g.items.map((n) => (
                <Link key={n.href} href={n.href} aria-current={isActive(n.href) ? "page" : undefined} title={compact ? n.label : undefined}>
                  {n.icon}<span className="label">{n.label}</span>
                  {!!n.count && <span className={`count mono ${n.countTone ?? ""}`}>{n.count}</span>}
                </Link>
              ))}
            </div>
          ))}
        </nav>
        <div className="sidebar-foot">
          <UserAvatar name={user?.name} src={user?.avatar} size={34} />
          <span className="who"><b>{user?.name}</b><span>{roleLabel(user?.role, t)}</span></span>
          <button className="btn ghost icon sm" onClick={signOut} title={t("Keluar", "Sign out")} aria-label={t("Keluar", "Sign out")}><IconLogout size={17} /></button>
        </div>
      </aside>

      <div className="main-col" ref={mainRef}>
        <header className="topbar">
          <button className="btn ghost icon menu-btn" onClick={() => setOpen(true)} aria-label={t("Buka menu", "Open menu")}><IconMenu /></button>
          <Link href={home} className="brand-m">
            <BrandWordmark height={16} />
          </Link>
          <div className="crumbs">
            {company && <span className="hide-s ellipsis" style={{ maxWidth: 260 }}>{company.name}</span>}
            {company && <span className="sep hide-s">/</span>}
            <b className="ellipsis">{current?.label ?? "V-TEKI"}</b>
          </div>
          <span className="spacer" />
          <PeriodPicker />
          <button className="search-btn" onClick={() => setPalette(true)} aria-label={t("Cari", "Search")}>
            <IconSearch size={16} /><span>{t("Cari dokumen atau halaman", "Search documents or pages")}</span><kbd>Ctrl K</kbd>
          </button>
          <span className="hide-m"><Toggles /></span>
          <UserMenu onSignOut={signOut} />
        </header>
        <main className="content" id="main" data-area={isSuperadmin ? "superadmin" : undefined}>{children}</main>
      </div>

      <nav className="tabbar" aria-label={t("Navigasi cepat", "Quick navigation")}>
        {tabItems.map((n) => (
          <Link key={n.href} href={n.href} aria-current={isActive(n.href) ? "page" : undefined}>
            {n.icon}<span>{n.short}</span>{!!n.count && <span className="dot" />}
          </Link>
        ))}
      </nav>
      {palette && <Palette nav={nav} onClose={() => setPalette(false)} />}
    </div>
  );
}

/** Pemilih periode di topbar: tahun + status periode (teks, bukan hanya warna). */
function PeriodPicker() {
  const t = useT();
  const { periods, period, setPeriodId } = useSession();
  if (!periods.length || !period) return null;
  const st = periodLabel(period.status, t);
  return (
    <label className="period-pick" title={t("Periode pelaporan", "Reporting period")}>
      <span className="sr-only">{t("Periode pelaporan", "Reporting period")}</span>
      <span className={`pip ${st.tone}`} aria-hidden="true" />
      <select value={period.id} onChange={(e) => setPeriodId(Number(e.target.value))}>
        {periods.map((p) => (
          <option key={p.id} value={p.id}>
            {t("Periode", "Period")} {p.year}{p.version > 1 ? ` · v${p.version}` : ""}
          </option>
        ))}
      </select>
      <span className="st hide-m">{st.label}</span>
    </label>
  );
}

/** Kartu konteks: perusahaan aktif + periode. Admin dapat berganti perusahaan dari sini. */
function ContextCard() {
  const t = useT();
  const router = useRouter();
  const { user, isAdmin, isSuperadmin, company, companies, selectCompany } = useSession();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);

  const choose = async (id: number | null) => {
    setOpen(false);
    await selectCompany(id);
    router.push(id ? "/dashboard" : "/admin");
  };

  return (
    <div className="stack tight" ref={ref} style={{ position: "relative" }}>
      {isSuperadmin ? (
        <div className="ctx-card" style={{ cursor: "default" }}>
          {user?.avatar ? <UserAvatar name={user.name} src={user.avatar} size={34} /> : <span className="avatar"><IconShield size={16} /></span>}
          <span className="who"><b>{t("Pengelola sistem", "System administrator")}</b><span>{t("Semua perusahaan", "All companies")}</span></span>
        </div>
      ) : isAdmin ? (
        <button type="button" className="ctx-card" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
          <span className="avatar">{company ? initials(company.name) : <IconBuilding size={16} />}</span>
          <span className="who">
            <b>{company?.name ?? t("Pilih perusahaan", "Choose a company")}</b>
            <span>{company ? [company.city, company.province].filter(Boolean).join(", ") || t("Sedang ditinjau", "Under review") : t(`${companies.length} perusahaan ditugaskan`, `${companies.length} companies assigned`)}</span>
          </span>
          <IconSwap size={16} />
        </button>
      ) : (
        <div className="ctx-card" style={{ cursor: "default" }}>
          {user?.avatar ? <UserAvatar name={user.name} src={user.avatar} size={34} /> : <span className="avatar">{initials(company?.name ?? "?")}</span>}
          <span className="who"><b>{company?.name}</b><span>{company?.sector}</span></span>
        </div>
      )}
      {open && (
        <div className="menu-pop" style={{ left: 0, right: 0, top: "100%", minWidth: 0 }} role="menu">
          <button type="button" onClick={() => choose(null)}><IconBuilding size={16} />{t("Semua perusahaan", "All companies")}</button>
          {companies.map((c) => (
            <button key={c.id} type="button" className="opt" role="menuitemradio" aria-checked={company?.id === c.id} onClick={() => choose(c.id)}>
              <span className="avatar" style={{ width: 26, height: 26, fontSize: 11, borderRadius: 7 }}>{initials(c.name)}</span>
              <span className="wrap" style={{ flex: 1 }}>{c.name}</span>
            </button>
          ))}
          {!companies.length && <div className="tiny muted" style={{ padding: 10 }}>{t("Belum ada perusahaan yang ditugaskan.", "No companies assigned yet.")}</div>}
        </div>
      )}
    </div>
  );
}

function UserMenu({ onSignOut }: { onSignOut: () => void }) {
  const t = useT();
  const { user } = useSession();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);
  return (
    <div className="menu" ref={ref}>
      <button type="button" className="btn ghost icon" style={{ width: 40, padding: 0 }} onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        <span className="sr-only">{t("Menu akun", "Account menu")}</span>
        <span aria-hidden="true"><UserAvatar name={user?.name} src={user?.avatar} size={32} /></span>
      </button>
      {open && (
        <div className="menu-pop" role="menu">
          <div className="head"><b>{user?.name}</b><span>{user?.email}</span><div style={{ marginTop: 6 }}><Badge tone="info">{roleLabel(user?.role, t)}</Badge></div></div>
          <div className="menu-toggles only-narrow"><span className="tiny muted">{t("Bahasa & tema", "Language & theme")}</span><Toggles /></div>
          <Link href="/pengaturan#akun" onClick={() => setOpen(false)}><IconSettings size={16} />{t("Pengaturan akun", "Account settings")}</Link>
          <button type="button" onClick={onSignOut}><IconLogout size={16} />{t("Keluar", "Sign out")}</button>
        </div>
      )}
    </div>
  );
}

/** Palet perintah (Ctrl K): buka halaman atau dokumen periode aktif. */
function Palette({ nav, onClose }: { nav: NavItem[]; onClose: () => void }) {
  const t = useT();
  const router = useRouter();
  const { period } = useSession();
  const [q, setQ] = useState("");
  const [docs, setDocs] = useState<DocumentItem[]>([]);
  const [sel, setSel] = useState(0);

  useEffect(() => {
    if (!period) return;
    api<DocumentItem[]>(`/api/periods/${period.id}/documents`).then(setDocs).catch(() => setDocs([]));
  }, [period]);

  const items = useMemo(() => {
    const s = q.trim().toLowerCase();
    const pages = nav.filter((n) => !s || n.label.toLowerCase().includes(s))
      .map((n) => ({ key: n.href, label: n.label, sec: t("Halaman", "Pages"), go: n.href, icon: n.icon }));
    const ds = docs.filter((d) => !s || d.original_name.toLowerCase().includes(s) || (d.doc_number ?? "").toLowerCase().includes(s))
      .slice(0, 12).map((d) => ({ key: `d${d.id}`, label: d.original_name, sec: t("Dokumen", "Documents"), go: `/dokumen/${d.id}`, icon: <IconFile size={16} /> }));
    return [...pages, ...ds];
  }, [q, nav, docs, t]);

  const go = (href: string) => {
    onClose();
    router.push(href);
  };
  const onKey = (e: KeyboardEvent) => {
    if (e.key === "Escape") onClose();
    if (e.key === "ArrowDown") { e.preventDefault(); setSel((s) => Math.min(items.length - 1, s + 1)); }
    if (e.key === "ArrowUp") { e.preventDefault(); setSel((s) => Math.max(0, s - 1)); }
    if (e.key === "Enter" && items[sel]) go(items[sel].go);
  };

  let lastSec = "";
  return (
    <div className="palette" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="palette-box" role="dialog" aria-label={t("Cari", "Search")}>
        <input autoFocus value={q} onChange={(e) => { setQ(e.target.value); setSel(0); }} onKeyDown={onKey}
          placeholder={t("Ketik nama halaman, berkas, atau nomor dokumen…", "Type a page, file name or document number…")} aria-label={t("Cari", "Search")} />
        <div className="palette-list" role="listbox">
          {items.map((it, i) => {
            const head = it.sec !== lastSec ? <div className="sec">{it.sec}</div> : null;
            lastSec = it.sec;
            return (
              <div key={it.key}>
                {head}
                <button type="button" role="option" aria-selected={i === sel} onMouseEnter={() => setSel(i)} onClick={() => go(it.go)}>
                  {it.icon}<span className="wrap">{it.label}</span><IconChevron size={14} className="k" style={{ transform: "rotate(-90deg)" }} />
                </button>
              </div>
            );
          })}
          {!items.length && <div className="empty"><b>{t("Tidak ada hasil", "No results")}</b></div>}
        </div>
      </div>
    </div>
  );
}

"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import {
  Fragment, Suspense, useCallback, useEffect, useRef, useState, type ClipboardEvent, type DragEvent, type FormEvent, type KeyboardEvent,
} from "react";
import { IconDownload, IconFile, IconLock, IconSend, IconUpload, IconX } from "@/components/Icons";
import { Badge, Button, Dialog, Empty, ErrorBox, Loading, PageHead, useToast } from "@/components/ui";
import { api, fetchBlob, uploadWithProgress } from "@/lib/api";
import { bytes, initials, longDate, when } from "@/lib/format";
import { useT } from "@/lib/i18n";
import { mergeMessages } from "@/lib/messages";
import { useSession } from "@/lib/session";
import type { ChatMessage, MessageAttachment, MessageChannel, MessageThread, ThreadDetail } from "@/lib/types";

const key = (c: number, ch: MessageChannel) => `${c}:${ch}`;
const ACCEPT = ".pdf,.png,.jpg,.jpeg,.webp";
const OK_EXT = /\.(pdf|png|jpe?g|webp)$/i;
const MAX_MB = 10;

/** Lampiran yang sedang disiapkan di kotak tulis. */
type Pending = { tmp: string; name: string; size: number; preview: string | null; pct: number; att?: MessageAttachment; error?: string };

/** Pesan per perusahaan dalam 2 jalur. Tanpa websocket: daftar & percakapan diperbarui berkala. */
export default function PesanPage() {
  return <Suspense fallback={<Loading rows={1} />}><Pesan /></Suspense>;
}

/** Gambar lampiran: diambil dengan token login (tidak bisa lewat <img src> biasa). */
function AuthImage({ id, alt, className, onClick }: { id: number; alt: string; className?: string; onClick?: () => void }) {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    let u: string | null = null;
    fetchBlob(`/api/messages/attachments/${id}`).then(({ blob }) => { u = URL.createObjectURL(blob); setUrl(u); }).catch(() => setUrl(null));
    return () => { if (u) URL.revokeObjectURL(u); };
  }, [id]);
  return url
    // eslint-disable-next-line @next/next/no-img-element
    ? <img src={url} alt={alt} className={className} onClick={onClick} />
    : <span className={`${className ?? ""} att-skel`} aria-label={alt} />;
}

async function openAttachment(a: MessageAttachment) {
  const { blob } = await fetchBlob(`/api/messages/attachments/${a.id}`);
  const url = URL.createObjectURL(blob);
  window.open(url, "_blank", "noopener");
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

async function downloadAttachment(a: MessageAttachment) {
  const { blob } = await fetchBlob(`/api/messages/attachments/${a.id}`);
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = a.name;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

function Pesan() {
  const t = useT();
  const toast = useToast();
  const sp = useSearchParams();
  const { user, isAdmin, isSuperadmin, periods, period } = useSession();
  const isCompany = !isAdmin && !isSuperadmin;
  const [threads, setThreads] = useState<MessageThread[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [active, setActive] = useState<string | null>(null);
  const [thread, setThread] = useState<ThreadDetail | null>(null);
  const [text, setText] = useState("");
  const [docRef, setDocRef] = useState<{ id: number; name: string } | null>(null);
  const [pending, setPending] = useState<Pending[]>([]);
  const [busy, setBusy] = useState(false);
  const [sendError, setSendError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [lightbox, setLightbox] = useState<MessageAttachment | null>(null);
  const [promote, setPromote] = useState<MessageAttachment | null>(null);
  const [promotePeriod, setPromotePeriod] = useState<number | null>(null);
  const [promoting, setPromoting] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const channelName = (ch: MessageChannel) => ch === "review"
    ? (isAdmin ? t("Perusahaan ↔ Anda (peninjau)", "Company ↔ you (reviewer)") : t("Admin peninjau", "Reviewer"))
    : (isSuperadmin ? t("Dukungan sistem", "System support") : t("Dukungan sistem (superadmin)", "System support (superadmin)"));
  const channelHint = (ch: MessageChannel) => ch === "review"
    ? t("Dokumen, angka, faktor emisi, penguncian periode", "Documents, figures, emission factors, period lock")
    : t("Akun, kebutuhan dokumen, pengecualian, kendala teknis", "Account, document requirements, exceptions, technical issues");

  const loadThreads = useCallback(async () => {
    try {
      const ts = await api<MessageThread[]>("/api/messages/threads");
      setThreads(ts);
      setError(null);
      return ts;
    } catch (e) {
      setError(e);
      return null;
    }
  }, []);

  // pilihan awal: dari URL (?c=&ch=&doc=&docname=) atau percakapan teratas
  useEffect(() => {
    loadThreads().then((ts) => {
      if (!ts?.length) return;
      const c = Number(sp.get("c")), ch = sp.get("ch") as MessageChannel | null;
      const hit = ts.find((x) => x.company_id === c && x.channel === ch);
      setActive(hit ? key(hit.company_id, hit.channel) : key(ts[0].company_id, ts[0].channel));
      const doc = Number(sp.get("doc"));
      if (doc) setDocRef({ id: doc, name: sp.get("docname") ?? `#${doc}` });
    });
    const id = window.setInterval(loadThreads, 15000);
    return () => window.clearInterval(id);
  }, [loadThreads, sp]);

  const [cid, ch] = active ? [Number(active.split(":")[0]), active.split(":")[1] as MessageChannel] : [0, "review" as MessageChannel];

  // percakapan aktif: muat penuh, lalu tambahkan pesan baru tiap 8 detik
  useEffect(() => {
    if (!active) return;
    let alive = true;
    let last = 0;
    setThread(null);
    setPending([]);
    const pull = async (full: boolean) => {
      try {
        const d = await api<ThreadDetail>(`/api/messages/${cid}/${ch}?after=${full ? 0 : last}`);
        if (!alive) return;
        if (d.messages.length) last = Math.max(last, d.messages[d.messages.length - 1].id);
        setThread((prev) => (full || !prev ? d : { ...d, messages: mergeMessages(prev.messages, d.messages) }));
        if (d.messages.length) loadThreads();
      } catch (e) {
        if (alive && full) setError(e);
      }
    };
    pull(true);
    const id = window.setInterval(() => pull(false), 8000);
    return () => { alive = false; window.clearInterval(id); };
  }, [active, cid, ch, loadThreads]);

  useEffect(() => { endRef.current?.scrollIntoView({ block: "end" }); }, [thread?.messages.length]);

  // ------------------------------------------------------------------ lampiran
  const addFiles = (files: File[]) => {
    if (!thread?.can_write || !files.length) return;
    const room = 5 - pending.length;
    if (room <= 0) return toast(t("Maksimal 5 lampiran per pesan", "At most 5 attachments per message"), "error");
    files.slice(0, room).forEach((f) => {
      const tmp = Math.random().toString(36).slice(2);
      const bad = !OK_EXT.test(f.name) ? t("Hanya gambar (PNG, JPG, WEBP) atau PDF", "Images (PNG, JPG, WEBP) or PDF only")
        : f.size > MAX_MB * 1024 * 1024 ? t(`Lebih dari ${MAX_MB} MB`, `Larger than ${MAX_MB} MB`) : undefined;
      const preview = f.type.startsWith("image/") ? URL.createObjectURL(f) : null;
      setPending((p) => [...p, { tmp, name: f.name, size: f.size, preview, pct: 0, error: bad }]);
      if (bad) return;
      const form = new FormData();
      form.append("files", f, f.name);
      uploadWithProgress<MessageAttachment[]>(`/api/messages/${cid}/${ch}/attachments`, form,
        (pct) => setPending((p) => p.map((x) => (x.tmp === tmp ? { ...x, pct } : x))))
        .then(([att]) => setPending((p) => p.map((x) => (x.tmp === tmp ? { ...x, pct: 100, att } : x))))
        .catch((e) => setPending((p) => p.map((x) => (x.tmp === tmp ? { ...x, error: (e as Error).message } : x))));
    });
  };
  const removePending = (x: Pending) => {
    setPending((p) => p.filter((y) => y.tmp !== x.tmp));
    if (x.preview) URL.revokeObjectURL(x.preview);
    if (x.att) api(`/api/messages/attachments/${x.att.id}`, { method: "DELETE" }).catch(() => undefined);
  };
  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDragging(false);
    addFiles(Array.from(e.dataTransfer.files));
  };
  const onPaste = (e: ClipboardEvent<HTMLTextAreaElement>) => {
    const imgs = Array.from(e.clipboardData.files).filter((f) => f.type.startsWith("image/"));
    if (imgs.length) {
      e.preventDefault();
      // tangkapan layar dari papan klip tidak punya nama berkas yang berarti
      addFiles(imgs.map((f, i) => new File([f], f.name && f.name !== "image.png" ? f.name : `tangkapan-layar-${Date.now()}-${i + 1}.png`, { type: f.type })));
    }
  };

  const uploading = pending.some((x) => !x.att && !x.error);
  const ready = pending.filter((x) => x.att);
  const canSend = !busy && !uploading && (text.trim().length > 0 || ready.length > 0);

  const send = async (e?: FormEvent) => {
    e?.preventDefault();
    if (!canSend || !active) return;
    setBusy(true);
    setSendError(null);
    try {
      const m = await api<ChatMessage>(`/api/messages/${cid}/${ch}`, {
        body: { body: text.trim(), document_id: docRef?.id ?? null, attachment_ids: ready.map((x) => x.att!.id) } });
      // percakapan bisa sudah diganti selama pesan dikirim: jangan tampilkan di percakapan lain
      setThread((prev) => (prev && prev.company_id === cid && prev.channel === ch ? { ...prev, messages: mergeMessages(prev.messages, [m]) } : prev));
      pending.forEach((x) => x.preview && URL.revokeObjectURL(x.preview));
      setText("");
      setDocRef(null);
      setPending([]);
      loadThreads();
    } catch (err) {
      setSendError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
  };

  const doPromote = async () => {
    if (!promote || !promotePeriod) return;
    setPromoting(true);
    try {
      const r = await api<{ document_id: number; duplicate: boolean }>(`/api/messages/attachments/${promote.id}/promote`, { body: { period_id: promotePeriod } });
      const mark = (a: MessageAttachment) => (a.id === promote.id ? { ...a, promoted_document_id: r.document_id } : a);
      setThread((prev) => (prev ? { ...prev, messages: prev.messages.map((m) => ({ ...m, attachments: m.attachments.map(mark) })) } : prev));
      toast(r.duplicate ? t(`Berkas yang sama sudah ada sebagai dokumen #${r.document_id}`, `The same file already exists as document #${r.document_id}`)
        : t("Lampiran dijadikan dokumen periode dan sedang dibaca sistem", "Attachment added to the period and is being read"));
      setPromote(null);
    } catch (err) {
      toast((err as Error).message, "error");
    } finally {
      setPromoting(false);
    }
  };

  if (error && !threads) return <ErrorBox error={error} onRetry={() => loadThreads()} />;
  if (!threads) return <Loading rows={1} />;
  const roleName = (r: string) => ({ company: t("Perusahaan", "Company"), admin: t("Admin peninjau", "Reviewer"), superadmin: "Superadmin" }[r] ?? r);
  const multiCompany = isAdmin || isSuperadmin;
  const openPeriods = periods.filter((p) => p.status !== "locked");

  return (
    <>
      <PageHead title={t("Pesan", "Messages")}
        description={isSuperadmin
          ? t("Percakapan dukungan dengan setiap perusahaan.", "Support conversations with each company.")
          : isAdmin
            ? t("Percakapan dengan perusahaan yang Anda tinjau. Jalur dukungan sistem hanya bisa Anda baca.", "Conversations with the companies you review. System support threads are read-only for you.")
            : t("Hubungi admin peninjau soal dokumen dan angka, atau superadmin soal akun dan kebutuhan dokumen.", "Contact your reviewer about documents and figures, or the superadmin about your account and document requirements.")} />
      {threads.length === 0 ? (
        <section className="panel"><Empty title={t("Belum ada percakapan", "No conversations yet")}>
          {isAdmin ? t("Percakapan muncul setelah Anda ditugaskan ke perusahaan.", "Conversations appear once you are assigned to a company.") : null}
        </Empty></section>
      ) : (
        <div className="chat">
          <aside className="chat-list panel flush" aria-label={t("Daftar percakapan", "Conversations")}>
            {threads.map((x) => {
              const k = key(x.company_id, x.channel);
              return (
                <button key={k} type="button" className={`chat-item ${active === k ? "on" : ""}`} onClick={() => setActive(k)} aria-pressed={active === k}>
                  <span className={`chat-av ${x.channel}`}>{initials(multiCompany ? x.company_name : channelName(x.channel))}</span>
                  <span className="chat-meta">
                    <b>{multiCompany ? x.company_name : channelName(x.channel)}</b>
                    <small>{multiCompany ? channelName(x.channel) : channelHint(x.channel)}</small>
                    {x.last && <em>{x.last.body}</em>}
                  </span>
                  <span className="chat-side">
                    {x.last?.at && <small>{when(x.last.at)}</small>}
                    {x.unread > 0 && <span className="chat-badge">{x.unread}</span>}
                    {!x.can_write && <Badge tone="neutral">{t("baca", "read")}</Badge>}
                  </span>
                </button>
              );
            })}
          </aside>

          <section className={`chat-pane panel flush ${dragging ? "dragging" : ""}`} aria-label={t("Percakapan", "Conversation")}
            onDragOver={(e) => { if (thread?.can_write && e.dataTransfer.types.includes("Files")) { e.preventDefault(); setDragging(true); } }}
            onDragLeave={(e) => { if (e.currentTarget === e.target) setDragging(false); }} onDrop={onDrop}>
            {dragging && (
              <div className="chat-drop" aria-hidden="true"><IconUpload size={26} />
                <b>{t("Lepaskan untuk melampirkan", "Drop to attach")}</b><span>{t("Gambar atau PDF, maks. 10 MB", "Image or PDF, max 10 MB")}</span></div>
            )}
            {!thread ? <div style={{ padding: 20 }}><Loading rows={1} /></div> : (
              <>
                <header className="chat-head">
                  <span className={`chat-av ${thread.channel}`}>{initials(multiCompany ? thread.company_name : channelName(thread.channel))}</span>
                  <div className="grow"><b>{multiCompany ? thread.company_name : channelName(thread.channel)}</b>
                    <small>{multiCompany ? channelName(thread.channel) : channelHint(thread.channel)}</small></div>
                  {!thread.can_write && <Badge tone="info">{t("Hanya baca", "Read only")}</Badge>}
                </header>
                <div className="chat-body" role="log" aria-live="polite">
                  <div className="chat-trust"><IconLock size={13} />
                    {t("Percakapan ini tercatat dan hanya terlihat oleh perusahaan serta pihak yang berwenang di jalur ini.",
                      "This conversation is recorded and visible only to the company and the authorised parties of this channel.")}</div>
                  {thread.messages.length === 0 && (
                    <p className="small muted" style={{ textAlign: "center", margin: "40px 0" }}>
                      {t("Belum ada pesan. Tulis pertanyaan atau informasi pertama Anda di bawah.", "No messages yet. Write your first question or note below.")}</p>
                  )}
                  {thread.messages.map((m, i) => {
                    const mine = m.sender_id === user?.id;
                    const prev = thread.messages[i - 1];
                    const day = (m.created_at ?? "").slice(0, 10);
                    const newDay = !prev || (prev.created_at ?? "").slice(0, 10) !== day;
                    const grouped = !newDay && prev?.sender_id === m.sender_id;
                    const imgs = m.attachments.filter((a) => a.is_image);
                    const files = m.attachments.filter((a) => !a.is_image);
                    return (
                      <Fragment key={m.id}>
                        {newDay && <div className="chat-day"><span>{longDate(m.created_at)}</span></div>}
                        <div className={`bubble-row ${mine ? "mine" : ""} ${grouped ? "grouped" : ""}`}>
                          {!mine && <span className={`bubble-av ${m.sender_role}`} aria-hidden="true">{grouped ? "" : initials(m.sender_name)}</span>}
                          <div className={`bubble ${mine ? "mine" : m.sender_role}`}>
                            {!mine && !grouped && <div className="bubble-who">{m.sender_name} <span>· {roleName(m.sender_role)}</span></div>}
                            {m.document && (
                              <Link className="bubble-ref" href={`/dokumen/${m.document.id}`}><IconFile size={13} />{m.document.name}</Link>
                            )}
                            {imgs.length > 0 && (
                              <div className={`att-grid n${Math.min(imgs.length, 3)}`}>
                                {imgs.map((a) => (
                                  <div key={a.id} className="att-img">
                                    <AuthImage id={a.id} alt={a.name} className="att-thumb" onClick={() => setLightbox(a)} />
                                    <PromoteChip a={a} canPromote={isCompany} onPromote={() => { setPromote(a); setPromotePeriod(period?.id ?? openPeriods[0]?.id ?? null); }} />
                                  </div>
                                ))}
                              </div>
                            )}
                            {files.map((a) => (
                              <div key={a.id} className="att-file">
                                <span className="att-icon">PDF</span>
                                <span className="att-name"><b>{a.name}</b><small>{bytes(a.size)}</small></span>
                                <button type="button" className="btn ghost sm" onClick={() => openAttachment(a).catch((e) => toast((e as Error).message, "error"))}>{t("Buka", "Open")}</button>
                                <PromoteChip a={a} canPromote={isCompany} onPromote={() => { setPromote(a); setPromotePeriod(period?.id ?? openPeriods[0]?.id ?? null); }} />
                              </div>
                            ))}
                            {m.body && <div className="bubble-text">{m.body}</div>}
                            <div className="bubble-time">{new Date(m.created_at ?? "").toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}</div>
                          </div>
                        </div>
                      </Fragment>
                    );
                  })}
                  <div ref={endRef} />
                </div>
                {thread.can_write && (
                  <form className="chat-compose" onSubmit={send}>
                    {docRef && (
                      <div className="chat-ref"><IconFile size={13} />{t("Tentang dokumen", "About document")}: <b>{docRef.name}</b>
                        <button type="button" className="btn ghost icon sm" onClick={() => setDocRef(null)} aria-label={t("Lepas tautan dokumen", "Remove document link")}><IconX size={13} /></button></div>
                    )}
                    {pending.length > 0 && (
                      <div className="pend-list">
                        {pending.map((x) => (
                          <div key={x.tmp} className={`pend ${x.error ? "bad" : ""}`}>
                            {/* eslint-disable-next-line @next/next/no-img-element */}
                            {x.preview ? <img src={x.preview} alt="" className="pend-thumb" /> : <span className="att-icon sm">PDF</span>}
                            <span className="pend-name"><b>{x.name}</b><small>{x.error ?? (x.att ? bytes(x.size) : `${t("Mengunggah", "Uploading")} ${x.pct}%`)}</small>
                              {!x.att && !x.error && <i className="pend-bar"><i style={{ width: `${x.pct}%` }} /></i>}</span>
                            <button type="button" className="btn ghost icon sm" onClick={() => removePending(x)} aria-label={t(`Batalkan ${x.name}`, `Remove ${x.name}`)}><IconX size={13} /></button>
                          </div>
                        ))}
                      </div>
                    )}
                    {sendError && <div className="small" style={{ color: "var(--bad)" }}>{sendError}</div>}
                    <div className="chat-input">
                      <button type="button" className="btn ghost icon attach-btn" onClick={() => fileRef.current?.click()}
                        aria-label={t("Lampirkan gambar atau PDF", "Attach an image or PDF")} title={t("Lampirkan gambar atau PDF (maks. 10 MB)", "Attach an image or PDF (max 10 MB)")}>
                        <IconUpload size={17} /></button>
                      <input ref={fileRef} type="file" accept={ACCEPT} multiple hidden onChange={(e) => { addFiles(Array.from(e.target.files ?? [])); e.target.value = ""; }} />
                      <textarea className="textarea" rows={2} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} onKeyDown={onKey} onPaste={onPaste}
                        placeholder={t("Tulis pesan… (Enter kirim, Shift+Enter baris baru, tempel gambar langsung)", "Write a message… (Enter to send, Shift+Enter for a new line, paste images directly)")}
                        aria-label={t("Pesan", "Message")} />
                      <Button type="submit" variant="primary" loading={busy} disabled={!canSend}><IconSend size={15} />{t("Kirim", "Send")}</Button>
                    </div>
                    <div className="chat-foot">{t("Lampiran hanya untuk komunikasi dan tidak ikut perhitungan. Dokumen perhitungan diunggah lewat Kebutuhan & unggah, atau jadikan lampiran dokumen periode.",
                      "Attachments are for communication only and are not used in calculations. Upload calculation documents via Requirements & upload, or turn an attachment into a period document.")}</div>
                  </form>
                )}
              </>
            )}
          </section>
        </div>
      )}

      {lightbox && (
        <div className="lightbox" role="dialog" aria-modal="true" aria-label={lightbox.name} onMouseDown={(e) => e.target === e.currentTarget && setLightbox(null)}
          onKeyDown={(e) => e.key === "Escape" && setLightbox(null)} tabIndex={-1}>
          <div className="lightbox-bar">
            <span>{lightbox.name} · {bytes(lightbox.size)}</span>
            <span className="inline" style={{ gap: 6 }}>
              <button type="button" className="btn ghost sm" onClick={() => downloadAttachment(lightbox)}><IconDownload size={15} />{t("Unduh", "Download")}</button>
              <button type="button" className="btn ghost icon sm" onClick={() => setLightbox(null)} aria-label={t("Tutup", "Close")} autoFocus><IconX size={16} /></button>
            </span>
          </div>
          <AuthImage id={lightbox.id} alt={lightbox.name} className="lightbox-img" />
        </div>
      )}

      <Dialog open={!!promote} title={t("Jadikan dokumen periode", "Add to period documents")} onClose={() => setPromote(null)}
        actions={<><Button variant="ghost" onClick={() => setPromote(null)}>{t("Batal", "Cancel")}</Button>
          <Button variant="primary" loading={promoting} disabled={!promotePeriod} onClick={doPromote}>{t("Jadikan dokumen", "Add as document")}</Button></>}>
        <p className="small"><b>{promote?.name}</b></p>
        <p className="small muted">{t("Berkas disalin ke dokumen periode, lalu dibaca sistem seperti unggahan biasa. Setelah itu periksa angkanya dan ajukan ke admin peninjau dari halaman Periksa & ajukan. Lampiran di pesan tetap ada.",
          "The file is copied into the period documents and read by the system like a normal upload. Then check the figures and submit them to your reviewer from Check & submit. The attachment stays in the conversation.")}</p>
        {openPeriods.length ? (
          <label className="field"><span className="label">{t("Periode", "Period")}</span>
            <select className="select" value={promotePeriod ?? ""} onChange={(e) => setPromotePeriod(Number(e.target.value))}>
              {openPeriods.map((p) => <option key={p.id} value={p.id}>{p.year} · v{p.version}</option>)}
            </select></label>
        ) : <div className="banner warn">{t("Tidak ada periode terbuka. Buka revisi atau periode baru dulu.", "No open period. Open a revision or a new period first.")}</div>}
      </Dialog>
    </>
  );
}

/** Status lampiran terhadap perhitungan: sudah jadi dokumen (tautan) atau tombol untuk menjadikannya dokumen. */
function PromoteChip({ a, canPromote, onPromote }: { a: MessageAttachment; canPromote: boolean; onPromote: () => void }) {
  const t = useT();
  if (a.promoted_document_id) {
    return <Link className="att-chip ok" href={`/dokumen/${a.promoted_document_id}`}>✓ {t(`Dokumen #${a.promoted_document_id}`, `Document #${a.promoted_document_id}`)}</Link>;
  }
  if (!canPromote) return null;
  return <button type="button" className="att-chip" onClick={onPromote} title={t("Masukkan ke dokumen periode agar dibaca dan bisa diajukan", "Add to the period documents so it is read and can be submitted")}>
    {t("Jadikan dokumen", "Add as document")}</button>;
}

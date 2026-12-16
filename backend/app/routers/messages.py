"""Pesan antara perusahaan, admin peninjau, dan superadmin (2 jalur per perusahaan).

- review  : perusahaan ↔ admin peninjau yang ditugaskan (dokumen, angka, faktor, penguncian)
- support : perusahaan ↔ superadmin (akun, kebutuhan dokumen, pengecualian); admin peninjau hanya membaca

Tanpa websocket: frontend memeriksa pesan baru secara berkala (GET /unread dan ?after=).
"""
from __future__ import annotations

import hashlib
import uuid
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import get_db
from ..deps import admin_company_ids, current_user
from ..models import Company, Document, Message, MessageAttachment, MessageRead, ReportingPeriod, User, utcnow
from ..services import audit
from ..services.period import mark_changed
from ..services.pipeline import process_document

router = APIRouter(prefix="/api/messages", tags=["pesan"])
Channel = Literal["review", "support"]


class MessageIn(BaseModel):
    body: str = Field(default="", max_length=2000)
    document_id: int | None = None
    period_id: int | None = None
    attachment_ids: list[int] = Field(default_factory=list, max_length=5)


class PromoteIn(BaseModel):
    period_id: int


# Lampiran: hanya gambar & PDF, dicek dari isi berkas (bukan sekadar ekstensi)
MAX_MB = 10
SIGNATURES = {
    ".pdf": ("application/pdf", lambda b: b[:5] == b"%PDF-"),
    ".png": ("image/png", lambda b: b[:8] == b"\x89PNG\r\n\x1a\n"),
    ".jpg": ("image/jpeg", lambda b: b[:3] == b"\xff\xd8\xff"),
    ".jpeg": ("image/jpeg", lambda b: b[:3] == b"\xff\xd8\xff"),
    ".webp": ("image/webp", lambda b: b[:4] == b"RIFF" and b[8:12] == b"WEBP"),
}


def _access(db: Session, user: User, company_id: int, channel: str) -> tuple[bool, bool]:
    """(boleh baca, boleh tulis) untuk percakapan ini."""
    if user.role == "company":
        ok = user.company_id == company_id
        return ok, ok
    if user.role == "admin":
        if company_id not in admin_company_ids(db, user.id):
            return False, False
        return True, channel == "review"
    if user.role == "superadmin":
        ok = channel == "support" and db.get(Company, company_id) is not None
        return ok, ok
    return False, False


def _threads_for(db: Session, user: User) -> list[tuple[int, str]]:
    if user.role == "company" and user.company_id:
        return [(user.company_id, "review"), (user.company_id, "support")]
    if user.role == "admin":
        return [(c, ch) for c in admin_company_ids(db, user.id) for ch in ("review", "support")]
    if user.role == "superadmin":
        return [(c, "support") for (c,) in db.execute(select(Company.id).order_by(Company.name))]
    return []


def _last_read(db: Session, user: User, company_id: int, channel: str) -> int:
    r = db.get(MessageRead, (user.id, company_id, channel))
    return r.last_read_id if r else 0


def _unread(db: Session, user: User, company_id: int, channel: str) -> int:
    """Pesan dari pihak lain setelah penanda terakhir dibaca."""
    return db.scalar(select(func.count(Message.id)).where(
        Message.company_id == company_id, Message.channel == channel,
        Message.id > _last_read(db, user, company_id, channel), Message.sender_id != user.id)) or 0


def _att_out(a: MessageAttachment) -> dict:
    return {"id": a.id, "name": a.filename, "mime": a.mime, "size": a.size_bytes, "is_image": a.mime.startswith("image/"),
            "promoted_document_id": a.promoted_document_id}


def _out(db: Session, m: Message, names: dict[int, str]) -> dict:
    doc = db.get(Document, m.document_id) if m.document_id else None
    per = db.get(ReportingPeriod, m.period_id) if m.period_id else None
    atts = db.scalars(select(MessageAttachment).where(MessageAttachment.message_id == m.id).order_by(MessageAttachment.id)).all()
    return {"id": m.id, "body": m.body, "sender_id": m.sender_id, "sender_name": names.get(m.sender_id or 0, "Pengguna"),
            "sender_role": m.sender_role, "created_at": m.created_at.isoformat() if m.created_at else None,
            "document": {"id": doc.id, "name": doc.original_name} if doc else None,
            "period": {"id": per.id, "year": per.year} if per else None,
            "attachments": [_att_out(a) for a in atts]}


@router.get("/threads")
def list_threads(user: User = Depends(current_user), db: Session = Depends(get_db)):
    out = []
    for cid, ch in _threads_for(db, user):
        last = db.scalar(select(Message).where(Message.company_id == cid, Message.channel == ch).order_by(Message.id.desc()).limit(1))
        c = db.get(Company, cid)
        _, can_write = _access(db, user, cid, ch)
        out.append({"company_id": cid, "company_name": c.name if c else "-", "channel": ch, "can_write": can_write,
                    "unread": _unread(db, user, cid, ch),
                    "last": {"body": last.body[:140] or "📎 Lampiran", "at": last.created_at.isoformat() if last.created_at else None,
                             "sender_role": last.sender_role} if last else None})
    out.sort(key=lambda t: (t["last"] or {}).get("at") or "", reverse=True)
    return out


@router.get("/unread")
def unread_total(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"unread": sum(_unread(db, user, c, ch) for c, ch in _threads_for(db, user))}


# :int wajib: tanpa itu rute ini menangkap GET /attachments/{att_id} lebih dulu dan lampiran tidak bisa dibuka
@router.get("/{company_id:int}/{channel}")
def read_thread(company_id: int, channel: Channel, after: int = 0, user: User = Depends(current_user), db: Session = Depends(get_db)):
    can_read, can_write = _access(db, user, company_id, channel)
    if not can_read:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Anda tidak punya akses ke percakapan ini")
    rows = db.scalars(select(Message).where(Message.company_id == company_id, Message.channel == channel, Message.id > after)
                      .order_by(Message.id).limit(500)).all()
    names = {u.id: u.name for u in db.scalars(select(User).where(User.id.in_({m.sender_id for m in rows if m.sender_id})))}
    if rows:  # membuka percakapan = membaca semua pesan yang tampil
        r = db.get(MessageRead, (user.id, company_id, channel)) or MessageRead(user_id=user.id, company_id=company_id, channel=channel)
        r.last_read_id = max(r.last_read_id or 0, rows[-1].id)
        db.merge(r)
        db.commit()
    c = db.get(Company, company_id)
    return {"company_id": company_id, "company_name": c.name if c else "-", "channel": channel, "can_write": can_write,
            "messages": [_out(db, m, names) for m in rows]}


@router.post("/{company_id}/{channel}", status_code=201)
def send(company_id: int, channel: Channel, data: MessageIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _, can_write = _access(db, user, company_id, channel)
    if not can_write:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Anda tidak bisa mengirim pesan di percakapan ini")
    body = data.body.strip()
    atts = []
    if data.attachment_ids:
        atts = db.scalars(select(MessageAttachment).where(MessageAttachment.id.in_(data.attachment_ids))).all()
        if len(atts) != len(set(data.attachment_ids)) or any(
                a.uploaded_by != user.id or a.message_id is not None or a.company_id != company_id or a.channel != channel for a in atts):
            raise HTTPException(422, "Lampiran tidak valid atau sudah terkirim")
    if not body and not atts:
        raise HTTPException(422, "Pesan kosong")
    if data.document_id and not db.scalar(select(Document.id).where(Document.id == data.document_id, Document.company_id == company_id)):
        raise HTTPException(422, "Dokumen tidak ditemukan di perusahaan ini")
    if data.period_id and not db.scalar(select(ReportingPeriod.id).where(ReportingPeriod.id == data.period_id,
                                                                         ReportingPeriod.company_id == company_id)):
        raise HTTPException(422, "Periode tidak ditemukan di perusahaan ini")
    m = Message(company_id=company_id, channel=channel, sender_id=user.id, sender_role=user.role, body=body,
                document_id=data.document_id, period_id=data.period_id, created_at=utcnow())
    db.add(m)
    db.flush()
    for a in atts:
        a.message_id = m.id
    r = db.get(MessageRead, (user.id, company_id, channel)) or MessageRead(user_id=user.id, company_id=company_id, channel=channel)
    r.last_read_id = m.id  # pesan sendiri dianggap sudah dibaca
    db.merge(r)
    db.commit()
    return _out(db, m, {user.id: user.name})


# ---------------------------------------------------------------- lampiran
def _folder(company_id: int) -> Path:
    f = Path(get_settings().storage_dir) / str(company_id) / "pesan"
    f.mkdir(parents=True, exist_ok=True)
    return f


@router.post("/{company_id}/{channel}/attachments", status_code=201)
async def upload_attachments(company_id: int, channel: Channel, files: list[UploadFile] = File(...),
                             user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Unggah lampiran sebelum pesan dikirim. Gambar (PNG/JPG/WEBP) atau PDF, maksimal 10 MB, 5 berkas."""
    _, can_write = _access(db, user, company_id, channel)
    if not can_write:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Anda tidak bisa mengirim pesan di percakapan ini")
    if len(files) > 5:
        raise HTTPException(422, "Maksimal 5 lampiran per pesan")
    out = []
    for up in files:
        ext = Path(up.filename or "").suffix.lower()
        data = await up.read()
        sig = SIGNATURES.get(ext)
        if not sig or not sig[1](data[:16]):
            raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                                f"{up.filename}: lampiran harus gambar (PNG, JPG, WEBP) atau PDF")
        if len(data) > MAX_MB * 1024 * 1024:
            raise HTTPException(413, f"{up.filename} melebihi {MAX_MB} MB")
        name = Path(up.filename or "lampiran").name[:200]
        path = _folder(company_id) / f"{uuid.uuid4().hex}{ext}"
        path.write_bytes(data)
        a = MessageAttachment(company_id=company_id, channel=channel, uploaded_by=user.id, filename=name, stored_path=str(path),
                              mime=sig[0], size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
        db.add(a)
        db.flush()
        out.append(_att_out(a))
    db.commit()
    return out


def _attachment(db: Session, user: User, att_id: int) -> MessageAttachment:
    a = db.get(MessageAttachment, att_id)
    if not a:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Lampiran tidak ditemukan")
    can_read, _ = _access(db, user, a.company_id, a.channel)
    if not can_read or (a.message_id is None and a.uploaded_by != user.id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Anda tidak punya akses ke lampiran ini")
    return a


@router.get("/attachments/{att_id}")
def download_attachment(att_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    a = _attachment(db, user, att_id)
    return FileResponse(a.stored_path, media_type=a.mime, filename=a.filename, content_disposition_type="inline")


@router.delete("/attachments/{att_id}", status_code=204)
def discard_attachment(att_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Batalkan lampiran yang belum terkirim."""
    a = _attachment(db, user, att_id)
    if a.message_id is not None or a.uploaded_by != user.id:
        raise HTTPException(status.HTTP_409_CONFLICT, "Lampiran yang sudah terkirim tidak bisa dihapus")
    Path(a.stored_path).unlink(missing_ok=True)
    db.delete(a)
    db.commit()


@router.post("/attachments/{att_id}/promote", status_code=201)
def promote_attachment(att_id: int, data: PromoteIn, background: BackgroundTasks,
                       user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Perusahaan memindahkan lampiran ke dokumen periode: dibaca, diperiksa, dan diajukan seperti unggahan biasa."""
    a = _attachment(db, user, att_id)
    if user.role != "company" or user.company_id != a.company_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Hanya akun perusahaan yang bisa menjadikan lampiran dokumen periode")
    if a.message_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Kirim pesannya dulu")
    if a.promoted_document_id:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Lampiran ini sudah menjadi dokumen #{a.promoted_document_id}")
    period = db.scalar(select(ReportingPeriod).where(ReportingPeriod.id == data.period_id, ReportingPeriod.company_id == a.company_id).with_for_update())
    if not period:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Periode tidak ditemukan")
    if period.status == "locked":
        raise HTTPException(status.HTTP_409_CONFLICT, "Periode sudah dikunci. Buka revisi untuk menambah dokumen.")
    dup = db.scalar(select(Document).where(Document.period_id == period.id, Document.sha256 == a.sha256))
    if dup:
        a.promoted_document_id = dup.id
        db.commit()
        return {"document_id": dup.id, "duplicate": True}
    folder = Path(get_settings().storage_dir) / str(a.company_id) / str(period.id)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{uuid.uuid4().hex[:12]}_{Path(a.stored_path).name}"
    path.write_bytes(Path(a.stored_path).read_bytes())
    doc = Document(company_id=a.company_id, period_id=period.id, original_name=a.filename, stored_path=str(path), mime=a.mime,
                   size_bytes=a.size_bytes, sha256=a.sha256, status="uploaded", uploaded_by=user.id)
    db.add(doc)
    db.flush()
    a.promoted_document_id = doc.id
    audit.log(db, user, a.company_id, "document", doc.id, "upload", f"Menjadikan lampiran pesan {a.filename} dokumen periode {period.year}")
    mark_changed(period)
    db.commit()
    background.add_task(process_document, doc.id)
    return {"document_id": doc.id, "duplicate": False}

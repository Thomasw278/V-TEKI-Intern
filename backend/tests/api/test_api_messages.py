"""Lampiran pesan lewat HTTP: penerima bisa membuka berkas yang dikirim, orang luar tidak."""
PDF = b"%PDF-1.4\n%uji lampiran\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32


def _send(sender, company_id, channel, name="Tagihan Juli.pdf", content=PDF, mime="application/pdf") -> int:
    r = sender.post(f"/api/messages/{company_id}/{channel}/attachments", files=[("files", (name, content, mime))])
    assert r.status_code == 201, r.text
    att = r.json()[0]["id"]
    r = sender.post(f"/api/messages/{company_id}/{channel}", json={"body": "Ini berkasnya", "attachment_ids": [att]})
    assert r.status_code == 201, r.text
    return att


def test_receiver_can_open_attachment(make_company, make_reviewer, superadmin):
    op = make_company()
    adm = make_reviewer(op)
    cid = op.company_id
    for sender, receivers, channel in [(op, [adm], "review"), (adm, [op], "review"),
                                       (op, [superadmin, adm], "support"), (superadmin, [op, adm], "support")]:
        for name, content, mime in [("Tagihan Juli.pdf", PDF, "application/pdf"), ("meter.png", PNG, "image/png")]:
            att = _send(sender, cid, channel, name, content, mime)
            for who in [sender, *receivers]:
                r = who.get(f"/api/messages/attachments/{att}")
                assert r.status_code == 200, (channel, name, r.text)
                assert r.content == content and r.headers["content-type"] == mime


def test_outsiders_cannot_open_attachment(client, make_company, make_reviewer, superadmin):
    op, other = make_company(), make_company()
    adm, other_adm = make_reviewer(op), make_reviewer(other)
    review, support = _send(op, op.company_id, "review"), _send(op, op.company_id, "support")
    assert client.get(f"/api/messages/attachments/{review}").status_code == 401
    for who in (other, other_adm, superadmin):  # superadmin tidak boleh membaca jalur review
        assert who.get(f"/api/messages/attachments/{review}").status_code == 403
    for who in (other, other_adm):
        assert who.get(f"/api/messages/attachments/{support}").status_code == 403
    # berkas yang belum dikirim hanya terlihat oleh pengunggahnya
    draft = op.post(f"/api/messages/{op.company_id}/review/attachments", files=[("files", ("draf.pdf", PDF, "application/pdf"))]).json()[0]["id"]
    assert op.get(f"/api/messages/attachments/{draft}").status_code == 200
    assert adm.get(f"/api/messages/attachments/{draft}").status_code == 403
    assert op.get("/api/messages/attachments/999999").status_code == 404

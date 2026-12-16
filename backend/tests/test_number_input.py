"""Angka dengan tepat tiga desimal tidak boleh berubah 1.000 kali lipat di antara dokumen, formulir, dan database."""
import pytest

from app.services.pipeline import to_value

KEY = "see_supplier_dir"


@pytest.mark.parametrize("stored", ["2.198", "1.367", "0.87", "12000", "1533400.5", "-3.125"])
def test_stored_value_is_read_back_unchanged(stored):
    """Hasil ekstraksi sudah dinormalkan (titik = desimal), jadi bukan teks gaya Indonesia lagi."""
    text, number = to_value("material", KEY, stored)
    assert (text, str(number)) == (stored, stored)


def _see_field(op):
    for d in op.get(f"/api/periods/{op.period_id}/documents").json():
        for f in op.get(f"/api/documents/{d['id']}").json()["fields"]:
            if f["key"] == KEY:
                return f"/api/documents/{d['id']}/fields/{f['id']}", f["id"]
    raise AssertionError("dokumen contoh tanpa SEE pemasok")


def _patch(op, url, fid, body, lang="id"):
    r = op.patch(url, json=body, headers={"Accept-Language": lang})
    assert r.status_code == 200, r.text
    return next(f["value_text"] for f in r.json()["fields"] if f["id"] == fid)


@pytest.mark.parametrize("lang, typed, expected", [
    ("id", "2,198", "2.198"), ("id", "1.500", "1500"), ("id", "1.533.400,5", "1533400.5"), ("id", "1.36", "1.36"),
    ("en", "2.198", "2.198"), ("en", "1,500", "1500"), ("en", "1,533,400.5", "1533400.5"),
])
def test_typed_value_follows_interface_language(steel_ready, lang, typed, expected):
    op, _, _ = steel_ready
    url, fid = _see_field(op)
    assert _patch(op, url, fid, {"value": typed}, lang) == expected


@pytest.mark.parametrize("lang, typed", [("id", "2,198"), ("en", "2.198")])
def test_confirming_does_not_change_the_value(steel_ready, lang, typed):
    op, _, _ = steel_ready
    url, fid = _see_field(op)
    _patch(op, url, fid, {"value": typed}, lang)
    assert _patch(op, url, fid, {}, lang) == "2.198"

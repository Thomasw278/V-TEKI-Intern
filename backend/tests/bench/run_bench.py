"""Benchmark akurasi pembacaan dokumen.

    python -m tests.bench.run_bench [--out DIR] [--seeds N] [--formats pdf,xlsx,...] [--only TEMPLATE] [-v]

Mengukur:
- klasifikasi  : kategori tebakan sistem (dari ISI + nama berkas acak/menyesatkan) == kategori sebenarnya
- field        : nilai tiap field kunci jawaban terbaca benar (angka toleransi 0,5%; teks cocok sebagian)
- angka nyasar : field kuantitas yang terbaca padahal tidak ada di dokumen (ikut dihitung sebagai salah,
                 karena angka seperti ini langsung masuk ke perhitungan emisi)
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tests.bench.corpus import MISLEADING, NEUTRAL_NAMES, TEMPLATES  # noqa: E402
from tests.bench.corpus_holdout import HOLDOUT  # noqa: E402
from tests.bench.render import FORMATS, render  # noqa: E402

ADDITIVE = {"volume_l", "kwh_purchased", "kwh_sold", "mass_kg", "organic_mass_t", "area_ha", "ffb_harvested_t",
            "ffb_processed_t", "cpo_t", "pko_t", "product_t", "volume_m3", "biogas_m3", "load_t", "mass_t", "water_m3",
            "quantity_t"}
OCR_FORMATS = {"scan", "photo", "photo_exif", "heic"}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(s).lower()).strip()


def field_ok(key: str, truth, got: str | None) -> bool:
    if got is None:
        return False
    if key == "cn_code":  # "7208 51 20" = "7208.51.20" = "72085120"
        return re.sub(r"\D", "", str(truth)) == re.sub(r"\D", "", str(got))
    if isinstance(truth, (int, float)) and not isinstance(truth, bool):
        try:
            g = float(got)
        except ValueError:
            return False
        return abs(g - truth) <= max(abs(truth) * 0.005, 0.0011)
    t, g = _norm(truth), _norm(got)
    if not g:
        return False
    return t == g or t in g or (len(g) >= 3 and g in t)


def score_items(truth: list[dict], got: list[dict]) -> tuple[int, int, int, list[str]]:
    """(benar, total kunci, angka nyasar, catatan salah)"""
    used: set[int] = set()
    correct = total = spurious = 0
    errs: list[str] = []
    for ti, t in enumerate(truth):
        best, best_n = None, -1
        for gi, g in enumerate(got):
            if gi in used:
                continue
            n = sum(field_ok(k, v, g.get(k)) for k, v in t.items())
            if n > best_n:
                best, best_n = gi, n
        g = got[best] if best is not None else {}
        if best is not None:
            used.add(best)
        for k, v in t.items():
            total += 1
            if field_ok(k, v, g.get(k)):
                correct += 1
            else:
                errs.append(f"item{ti}.{k}: harus {v!r}, terbaca {g.get(k)!r}")
        for k, gv in g.items():
            if k in ADDITIVE and k not in t:
                spurious += 1
                errs.append(f"item{ti}.{k}: angka nyasar {gv!r}")
    for gi, g in enumerate(got):
        if gi not in used:  # termasuk dokumen bukti (kunci kosong): angka apa pun = nyasar
            extra = [k for k in g if k in ADDITIVE]
            if extra:
                spurious += len(extra)
                errs.append(f"baris tambahan #{gi}: {[(k, g[k]) for k in extra]}")
    return correct, total, spurious, errs


def make_cases(seeds: int, formats: list[str], only: str | None, offset: int = 0, holdout: bool = False) -> list[dict]:
    cases = []
    for ti, tmpl in enumerate(HOLDOUT if holdout else TEMPLATES):
        if only and tmpl.__name__ != only:
            continue
        for s in range(offset, offset + seeds):
            for fi, fmt in enumerate(formats):
                if fmt in OCR_FORMATS and s > offset:
                    continue  # OCR lambat: satu seed per template sudah cukup mewakili
                seed = ti * 1000 + s * 31 + fi
                rng = random.Random(seed)
                spec = tmpl(random.Random(ti * 1000 + s))
                name = rng.choice(NEUTRAL_NAMES) if rng.random() < 0.5 else MISLEADING[spec.type]
                cases.append({"template": tmpl.__name__, "seed": seed, "spec_seed": ti * 1000 + s, "fmt": fmt,
                              "name": name + FORMATS[fmt]})
    return cases


def run_case(case: dict, out: str) -> dict:
    from app.core.extraction import classify_ranked, extract  # noqa: F401
    from app.core.layout import build_layout

    tmpl = next(t for t in TEMPLATES + HOLDOUT if t.__name__ == case["template"])
    spec = tmpl(random.Random(case["spec_seed"]))
    folder = Path(out) / case["fmt"]
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{case['template']}_{case['seed']}{FORMATS[case['fmt']]}"
    if not path.exists():
        render(spec, case["fmt"], path, random.Random(case["seed"]))
    t0 = time.time()
    layout = build_layout(path)
    try:
        from app.core.extraction import layout_title
        ranked = classify_ranked(layout.text, case["name"], layout_title(layout))
    except ImportError:
        ranked = classify_ranked(layout.text, case["name"])
    pred = ranked[0][0] if ranked else None
    r = {"case": case, "truth_type": spec.type, "pred": pred, "ranked": ranked[:3], "method": layout.method,
         "secs": 0.0, "correct": 0, "total": 0, "spurious": 0, "errs": [], "path": str(path)}
    if spec.type:
        res = extract(layout, spec.type)
        got = [{k: f.value for k, f in it.items()} for it in res.items]
        r["correct"], r["total"], r["spurious"], r["errs"] = score_items(spec.truth, got)
        r["notes"] = res.notes
    r["secs"] = round(time.time() - t0, 2)
    return r


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.environ.get("BENCH_DIR", "/tmp/karbonlens_bench"))
    ap.add_argument("--seeds", type=int, default=2)
    ap.add_argument("--formats", default=",".join(FORMATS))
    ap.add_argument("--only")
    ap.add_argument("--holdout", action="store_true", help="template terpisah (corpus_holdout.py)")
    ap.add_argument("--seed-offset", type=int, default=0, help="data uji baru yang belum pernah dipakai menyetel")
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    ap.add_argument("--json")
    ap.add_argument("-v", action="store_true")
    a = ap.parse_args()
    cases = make_cases(a.seeds, a.formats.split(","), a.only, a.seed_offset, a.holdout)
    t0 = time.time()
    with ProcessPoolExecutor(a.jobs) as ex:
        results = list(ex.map(run_case, cases, [a.out] * len(cases)))
    by = {"format": defaultdict(lambda: [0, 0, 0, 0, 0]), "type": defaultdict(lambda: [0, 0, 0, 0, 0])}
    tot = [0, 0, 0, 0, 0]  # cls_ok, docs, correct, total, spurious
    for r in results:
        ok = r["pred"] == r["truth_type"]
        for key, k in (("format", r["case"]["fmt"]), ("type", str(r["truth_type"]))):
            row = by[key][k]
            row[0] += ok
            row[1] += 1
            row[2] += r["correct"]
            row[3] += r["total"]
            row[4] += r["spurious"]
        tot[0] += ok
        tot[1] += 1
        tot[2] += r["correct"]
        tot[3] += r["total"]
        tot[4] += r["spurious"]

    def pct(a_, b_):
        return f"{100 * a_ / b_:5.1f}%" if b_ else "   - "

    print(f"\n{len(results)} dokumen dalam {time.time() - t0:.0f} dtk\n")
    for key in ("format", "type"):
        print(f"{key:<10} {'klasifikasi':>12} {'field':>8} {'nyasar':>7}  dok")
        for k, (c, n, fc, ft, sp) in sorted(by[key].items()):
            print(f"{k:<10} {pct(c, n):>12} {pct(fc, ft + sp):>8} {sp:>7}  {n}")
        print()
    print(f"TOTAL      klasifikasi {pct(tot[0], tot[1])}   field {pct(tot[2], tot[3] + tot[4])}   "
          f"(benar {tot[2]}/{tot[3]}, nyasar {tot[4]})")
    if a.v:
        print("\n--- kesalahan")
        for r in results:
            bad_cls = r["pred"] != r["truth_type"]
            if bad_cls or r["errs"]:
                c = r["case"]
                print(f"\n[{c['fmt']}] {c['template']} seed={c['seed']} name={c['name']!r} → {r['path']}")
                if bad_cls:
                    print(f"   KLASIFIKASI: harus {r['truth_type']}, tebakan {r['pred']} {r['ranked']}")
                for e in r["errs"][:8]:
                    print("   " + e)
    if a.json:
        Path(a.json).write_text(json.dumps(results, indent=1, default=str))


if __name__ == "__main__":
    main()

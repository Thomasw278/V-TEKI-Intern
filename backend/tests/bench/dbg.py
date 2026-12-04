"""Debug satu berkas: python -m tests.bench.dbg FILE TYPE"""
import sys

from app.core.extraction import extract
from app.core.layout import build_layout

L = build_layout(sys.argv[1])
for p in L.pages:
    for ln in p.lines:
        print(f"{ln.y0:7.1f} | " + " ‖ ".join(f"{s.text}@{s.x0:.0f}-{s.x1:.0f}" for s in ln.segments))
res = extract(L, sys.argv[2])
print("mode", res.mode, res.notes)
for it in res.items:
    print({k: (v.value, v.confidence, v.method) for k, v in it.items()})

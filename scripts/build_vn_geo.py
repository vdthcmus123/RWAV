"""Tạo web/public/geo/vn34.json — ranh giới 34 tỉnh/thành (từ 1/7/2025) đã đơn giản hoá cho bản đồ web.

Nguồn: Nguyễn Duy Liêm (2025), Vietnam GIS Data — https://github.com/nguyenduy1133/Free-GIS-Data
       (thư mục "Vietnam Administrative Divisions (Post-2025)", file Provinces.geojson; gồm QĐ Hoàng Sa, Trường Sa).

Đơn giản hoá giữ topology: đường biên chung giữa hai tỉnh được cắt thành "cung" và đơn giản hoá đúng một lần,
nên hai tỉnh kề nhau không bị hở/chồng. Xuất 3 lớp: provinces (đa giác), borders (biên giới tỉnh), outline (bờ biển + biên giới quốc gia).
Sửa dữ liệu: một đa giác ở ĐBSCL bị gán nhầm tên "Lạng Sơn" -> Đồng Tháp.

    python scripts/build_vn_geo.py Provinces.geojson web/public/geo/vn34.json 0.005
"""
import json, math, sys
import numpy as np
SRC, OUT = sys.argv[1], sys.argv[2]
TOL = float(sys.argv[3]) if len(sys.argv) > 3 else 0.004
d = json.load(open(SRC))
feats = d["features"]
# data fix: feature mislabeled as 'Lạng Sơn' (Ma 31) lies in the Mekong delta -> Đồng Tháp
for f in feats:
    p = f["properties"]
    xs = [c[0] for poly in f["geometry"]["coordinates"] for c in poly[0]]
    if p["TinhThanh"] == "Lạng Sơn" and max(xs) < 107 and min(c[1] for poly in f["geometry"]["coordinates"] for c in poly[0]) < 12:
        p.update(TinhThanh="Đồng Tháp", SapNhap="Đồng Tháp, Tiền Giang", STT=10)
names = [f["properties"]["TinhThanh"] for f in feats]
assert len(set(names)) == 34, sorted(names)

def key(c): return (round(c[0], 6), round(c[1], 6))

def ring_area(r):
    a = np.asarray(r); x, y = a[:, 0], a[:, 1]
    return 0.5 * abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))

OFFSHORE = lambda r: np.mean([c[0] for c in r]) > 110.5   # Hoàng Sa / Trường Sa
MIN_AREA = 0.0004  # deg^2 (~5 km^2) for ordinary islets
# 1) choose polygons to keep
kept = []
for fi, f in enumerate(feats):
    polys = []
    for poly in f["geometry"]["coordinates"]:
        outer = poly[0]; A = ring_area(outer)
        if A >= MIN_AREA or OFFSHORE(outer):
            polys.append([outer] + [h for h in poly[1:] if ring_area(h) >= MIN_AREA])
    kept.append(polys)
# 2) vertex -> set of features
owners = {}
for fi, polys in enumerate(kept):
    for poly in polys:
        for ring in poly:
            for c in ring: owners.setdefault(key(c), set()).add(fi)

def dp(pts, tol):
    pts = np.asarray(pts); n = len(pts)
    if n < 3: return pts
    keep = np.zeros(n, bool); keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        i, j = stack.pop()
        if j <= i + 1: continue
        a, b = pts[i], pts[j]; seg = pts[i+1:j]
        ab = b - a; L = math.hypot(*ab)
        if L == 0: dist = np.hypot(*(seg - a).T)
        else: dist = np.abs(ab[0]*(seg[:,1]-a[1]) - ab[1]*(seg[:,0]-a[0])) / L
        k = int(np.argmax(dist))
        if dist[k] > tol:
            m = i + 1 + k; keep[m] = True; stack += [(i, m), (m, j)]
    return pts[keep]

def canon(chunk):
    """direction-independent key so a shared arc is simplified identically from both sides"""
    a, b = key(chunk[0]), key(chunk[-1])
    return (a, b, len(chunk)) if a <= b else (b, a, len(chunk))

cache = {}; border_arcs = {}; outline_arcs = {}
def simplify_ring(ring, tol):
    ring = ring[:-1] if key(ring[0]) == key(ring[-1]) else ring
    n = len(ring)
    sets = [frozenset(owners[key(c)]) for c in ring]
    fixed = [i for i in range(n) if len(sets[i]) > 1 and (sets[i-1] != sets[i] or sets[(i+1) % n] != sets[i])]
    if not fixed:
        # free ring: anchor at first and farthest point
        a = np.asarray(ring); far = int(np.argmax(np.hypot(*(a - a[0]).T)))
        fixed = [0, far] if far else [0]
    out = []
    for t, s in enumerate(fixed):
        e = fixed[(t + 1) % len(fixed)]
        chunk = ring[s:e + 1] if e > s else ring[s:] + ring[:e + 1]
        ck = canon(chunk)
        if ck not in cache:
            fwd = key(chunk[0]) <= key(chunk[-1])
            base = chunk if fwd else chunk[::-1]
            simp = dp(base, tol)
            cache[ck] = simp
        simp = cache[ck]
        simp = simp if key(chunk[0]) <= key(chunk[-1]) else simp[::-1]
        # classify arc: shared by 2 provinces -> internal border; else outline
        mid = chunk[len(chunk)//2]; own = owners[key(mid)]
        tgt = border_arcs if len(own) > 1 else outline_arcs
        tgt.setdefault(ck, simp)
        out.extend(simp[:-1].tolist())
    out.append(out[0])
    return [[round(x, 4), round(y, 4)] for x, y in out]

prov_features = []
for fi, polys in enumerate(kept):
    p = feats[fi]["properties"]
    newpolys = []
    for poly in polys:
        off = OFFSHORE(poly[0]); tol = TOL * (0.25 if off else 1)
        rings = [simplify_ring(r, tol) for r in poly]
        if len(rings[0]) >= 4: newpolys.append(rings)
    # label point: area-weighted centroid of the largest polygon
    big = max(newpolys, key=lambda pl: ring_area(pl[0]))[0]
    a = np.asarray(big); x, y = a[:, 0], a[:, 1]
    cross = x[:-1]*y[1:] - x[1:]*y[:-1]; A = cross.sum() / 2
    cx = ((x[:-1]+x[1:])*cross).sum()/(6*A); cy = ((y[:-1]+y[1:])*cross).sum()/(6*A)
    prov_features.append({"type": "Feature", "id": fi,
        "properties": {"name": p["TinhThanh"], "code": p["Ma"], "kind": p["Loai"], "merged": p["SapNhap"],
                       "area_km2": p["Dtich_km2"], "population": p["DanSo_ng"], "lx": round(cx, 3), "ly": round(cy, 3)},
        "geometry": {"type": "MultiPolygon", "coordinates": newpolys}})

def lines(arcs):
    return {"type": "Feature", "properties": {}, "geometry": {"type": "MultiLineString",
            "coordinates": [[[round(x, 4), round(y, 4)] for x, y in s] for s in arcs.values() if len(s) >= 2]}}
out = {"provinces": {"type": "FeatureCollection", "features": prov_features},
       "borders": {"type": "FeatureCollection", "features": [lines(border_arcs)]},
       "outline": {"type": "FeatureCollection", "features": [lines(outline_arcs)]}}
json.dump(out, open(OUT, "w"), ensure_ascii=False, separators=(",", ":"))
npts = sum(len(r) for f in prov_features for pl in f["geometry"]["coordinates"] for r in pl)
print("points", npts, "bytes", len(open(OUT).read().encode()), "arcs b/o", len(border_arcs), len(outline_arcs))

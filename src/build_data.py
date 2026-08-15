import argparse, json, math, os

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ne50.geojson')

GAP_DEG = 4.0           # union-find linkage threshold, approx great-circle degrees
DP_TOL_DEFAULT = 0.045  # douglas-peucker tolerance in degrees, gentle, keeps coastline detail
TINY_AREA_DEG2 = 0.25   # area cutoff in square degrees below which an entity is tiny, gets a circle marker

# three level-of-detail tiers, each a policy for which entities to keep
# --all keeps everything with zero filtering
# the default simple tier drops dependencies, non-UN states, and small islands, but hand-keeps a few notable microstates
# --minimal drops those microstates too, on top of everything simple already drops
#
# everything else is kept only if it governs itself and is a UN member, simple and minimal only
# --all skips this check and every merge below entirely

# kept no matter what, regardless of tier
# Antarctica so the globe has no hole at the south pole
# Kosovo, Taiwan, Palestine, contested sovereignty rather than microstates, so minimal keeps them too
KEEP_ASIS = {'Antarctica', 'Kosovo', 'Taiwan', 'Palestine'}
# notable microstates worth keeping in the simple tier, dropped in minimal instead, see below
MICROSTATE_KEEP = {
    'Luxembourg', 'Andorra', 'Monaco', 'Malta', 'Hong Kong S.A.R.',
    'Singapore', 'Bahrain', 'Liechtenstein', 'Macao S.A.R', 'San Marino',
}
# folds a territory into the country that controls it, through a real geometric dissolve
# shared-edge neighbors such as Western Sahara and Morocco cancel the shared boundary edges and rejoin
# fully-enclosed enclaves such as Vatican in Italy delete the hole the source ring exactly matches
# falls back to a same-name separate piece if a pair does not dissolve cleanly either way
MERGE_INTO = {
    'Western Sahara': 'Morocco',
    'Northern Cyprus': 'Cyprus',
    'Somaliland': 'Somalia',
    'Siachen Glacier': 'India',
    'Vatican': 'Italy',
}
# same idea, for the microstates the simple tier keeps, used only by the minimal tier
# San Marino is a fully-enclosed enclave like Vatican, the rest are shared-edge neighbors
# island microstates with no land border fall through to the normal small-area drop instead
MINIMAL_MICROSTATE_MERGE = {
    'Luxembourg': 'Belgium',
    'Andorra': 'Spain',
    'Monaco': 'France',
    'Liechtenstein': 'Switzerland',
    'San Marino': 'Italy',
}

# ---- command line API ----
parser = argparse.ArgumentParser()
tier_group = parser.add_mutually_exclusive_group()
tier_group.add_argument('--all', action='store_true',
                         help='keep everything: every dependency, disputed territory, microstate, tiny island.')
tier_group.add_argument('--minimal', action='store_true',
                         help='default tier minus all microstates too (non-island ones merge into their closest neighbor).')
parser.add_argument('--min-area', type=float, default=None,
                     help='in the default/--minimal tiers, drop entities/pieces smaller than this, '
                          'in square degrees. Default: %.2f' % TINY_AREA_DEG2)
parser.add_argument('--simplify-tolerance', type=float, default=DP_TOL_DEFAULT,
                     help='douglas-peucker simplification tolerance in degrees. Lower keeps more '
                          'coastline detail (bigger output), higher is coarser (smaller output). '
                          'Default: %.3f' % DP_TOL_DEFAULT)
parser.add_argument('--out', default=None,
                     help='output path. Default: entities.json, or entities.all.json/entities.minimal.json.')
args = parser.parse_args()

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
TIER = 'minimal' if args.minimal else ('all' if args.all else 'simple')
SIMPLE = TIER != 'all'
DP_TOL = args.simplify_tolerance
EFFECTIVE_KEEP_ASIS = KEEP_ASIS | (MICROSTATE_KEEP if TIER == 'simple' else set())
EFFECTIVE_MERGE_INTO = dict(MERGE_INTO)
if TIER == 'minimal':
    EFFECTIVE_MERGE_INTO.update(MINIMAL_MICROSTATE_MERGE)
MIN_AREA_DEG2 = args.min_area if args.min_area is not None else TINY_AREA_DEG2
OUT = args.out or os.path.join(SCRIPT_DIR, {
    'all': 'entities.all.json', 'minimal': 'entities.minimal.json', 'simple': 'entities.json',
}[TIER])

d = json.load(open(SRC))

def lonlat_to_xyz(lon, lat):
    lo = math.radians(lon); la = math.radians(lat)
    return (math.cos(la)*math.cos(lo), math.cos(la)*math.sin(lo), math.sin(la))

def norm3(v):
    n = math.sqrt(sum(c*c for c in v)) or 1e-9
    return (v[0]/n, v[1]/n, v[2]/n)

def add3(a,b): return (a[0]+b[0], a[1]+b[1], a[2]+b[2])

def ang_dist(v1, v2):
    dot = max(-1.0, min(1.0, v1[0]*v2[0]+v1[1]*v2[1]+v1[2]*v2[2]))
    return math.degrees(math.acos(dot))

def ring_area_centroid(ring):
    pts = ring[:-1] if ring[0] == ring[-1] else ring
    xyz = [lonlat_to_xyz(p[0], p[1]) for p in pts]
    c = (0.0,0.0,0.0)
    for v in xyz: c = add3(c, v)
    c = norm3(c)
    radius = max(ang_dist(c, v) for v in xyz) if xyz else 0.0
    n = len(pts)
    area = 0.0
    for i in range(n):
        x1,y1 = pts[i]; x2,y2 = pts[(i+1)%n]
        area += x1*y2 - x2*y1
    area = abs(area)/2.0
    mean_lat = sum(p[1] for p in pts)/max(1,len(pts))
    area *= max(0.05, math.cos(math.radians(mean_lat)))
    return c, radius, area

def poly_outer_rings(geom):
    # entity index and outer ring for a Polygon or MultiPolygon, ignores holes
    if geom['type'] == 'MultiPolygon':
        return [(i, poly[0]) for i, poly in enumerate(geom['coordinates'])]
    return [(0, geom['coordinates'][0])]

def ring_edges(ring, nd=6):
    pts = [(round(p[0], nd), round(p[1], nd)) for p in ring]
    if pts[0] == pts[-1]:
        pts = pts[:-1]
    n = len(pts)
    return [(pts[i], pts[(i + 1) % n]) for i in range(n)]

def dissolve_shared_boundary(ring_a, ring_b):
    # union of two rings sharing an exact boundary chain
    # cancels edges present in both, in opposite directions, then rechains what is left into one ring
    # returns none if there is no shared boundary or the leftover edges do not form one closed loop
    ea, eb = ring_edges(ring_a), ring_edges(ring_b)
    eb_rev, ea_rev = set((y, x) for x, y in eb), set((y, x) for x, y in ea)
    remaining = [e for e in ea if e not in eb_rev] + [e for e in eb if e not in ea_rev]
    if len(remaining) == len(ea) + len(eb):
        return None
    nxt = {}
    for a, b in remaining:
        if a in nxt:
            return None
        nxt[a] = b
    start = remaining[0][0]
    loop = [start]
    seen = {start}
    cur = nxt[start]
    while cur != start:
        if cur in seen or cur not in nxt:
            return None
        loop.append(cur)
        seen.add(cur)
        cur = nxt[cur]
    if len(seen) != len(nxt):
        return None
    loop.append(start)
    return [[x, y] for x, y in loop]

def rings_coincide(ring_a, ring_b):
    # true if the two rings trace the identical closed loop in opposite directions
    # the fully-enclosed-enclave case, as opposed to the shared-edge partial overlap case above
    ea, eb = set(ring_edges(ring_a)), set(ring_edges(ring_b))
    eb_rev = set((y, x) for x, y in eb)
    return len(ea) > 0 and ea == eb_rev

def union_find(n):
    parent = list(range(n))
    def find(x):
        while parent[x]!=x:
            parent[x]=parent[parent[x]]
            x=parent[x]
        return x
    def union(a,b):
        ra,rb=find(a),find(b)
        if ra!=rb: parent[ra]=rb
    return find, union

def perp_dist(p, a, b):
    if a == b:
        return math.hypot(p[0]-a[0], p[1]-a[1])
    dx, dy = b[0]-a[0], b[1]-a[1]
    t = ((p[0]-a[0])*dx + (p[1]-a[1])*dy) / (dx*dx+dy*dy)
    t = max(0.0, min(1.0, t))
    projx, projy = a[0]+t*dx, a[1]+t*dy
    return math.hypot(p[0]-projx, p[1]-projy)

def douglas_peucker(points, tol):
    if len(points) < 3:
        return points[:]
    dmax = 0.0; idx = 0
    a, b = points[0], points[-1]
    for i in range(1, len(points)-1):
        dist = perp_dist(points[i], a, b)
        if dist > dmax:
            idx = i; dmax = dist
    if dmax > tol:
        left = douglas_peucker(points[:idx+1], tol)
        right = douglas_peucker(points[idx:], tol)
        return left[:-1] + right
    else:
        return [a, b]

def simplify_ring(ring, tol):
    closed = ring[0] == ring[-1]
    pts = ring[:-1] if closed else ring[:]
    if len(pts) <= 8:
        return [[round(x,4), round(y,4)] for x,y in pts]
    simplified = douglas_peucker(pts, tol)
    if len(simplified) < 4:
        simplified = pts
    return [[round(x,4), round(y,4)] for x,y in simplified]

def simplify_open(pts, tol):
    # douglas-peucker for an open polyline, both endpoints always kept, minimum 2 points out
    # the open-segment equivalent of the ring simplifier above, for border pieces that are part of a ring
    if len(pts) <= 8:
        return [[round(x,4), round(y,4)] for x,y in pts]
    simplified = douglas_peucker(pts, tol)
    if len(simplified) < 2:
        simplified = pts
    return [[round(x,4), round(y,4)] for x,y in simplified]

# dissolve the merge pairs into their target geometry
# skipped entirely in --all, that tier keeps every territory as its own separate entity
merged_away = set()
# only meaningful when a dissolve is actually attempted below
# relabels a source entity under its target name if the geometric dissolve fails,
# so it still visually groups with the target instead of appearing as an unrelated entity
# must stay empty in --all, where no dissolve is ever attempted
merge_fallback = dict(EFFECTIVE_MERGE_INTO) if SIMPLE else {}

if SIMPLE:
    features_by_name = {}
    for f in d['features']:
        n = f['properties'].get('ADMIN') or f['properties'].get('NAME')
        if n and n not in features_by_name:
            features_by_name[n] = f

    for src_name, dst_name in EFFECTIVE_MERGE_INTO.items():
        src_f, dst_f = features_by_name.get(src_name), features_by_name.get(dst_name)
        if not src_f or not dst_f:
            continue
        src_rings = poly_outer_rings(src_f['geometry'])
        if len(src_rings) != 1:
            print('NOTE: %s has multiple polygons - skipping geometric dissolve, falling back to labeled piece' % src_name)
            continue
        _, src_ring = src_rings[0]
        # dst may be a MultiPolygon such as India with offshore islands
        # try every one of its polygons, dissolve into whichever actually shares a boundary or hole
        dst_geom = dst_f['geometry']
        dst_is_multi = dst_geom['type'] == 'MultiPolygon'
        dst_polys = [list(p) for p in (dst_geom['coordinates'] if dst_is_multi else [dst_geom['coordinates']])]
        done = False
        for pi, poly in enumerate(dst_polys):
            candidate = dissolve_shared_boundary(src_ring, poly[0])
            if candidate is not None:
                dst_polys[pi] = [candidate] + poly[1:]  # keep any holes on that polygon
                done = True
                break
        if not done:
            # not a shared-edge neighbor, try the fully-enclosed enclave case instead
            # if the source ring exactly matches one of dst holes, merging is just deleting that hole
            for pi, poly in enumerate(dst_polys):
                for hi in range(1, len(poly)):
                    if rings_coincide(src_ring, poly[hi]):
                        dst_polys[pi] = poly[:hi] + poly[hi + 1:]
                        done = True
                        break
                if done:
                    break
        if not done:
            print('NOTE: could not cleanly dissolve %s into %s - falling back to labeled piece' % (src_name, dst_name))
            continue
        dst_f['geometry'] = ({'type': 'MultiPolygon', 'coordinates': dst_polys} if dst_is_multi
                              else {'type': 'Polygon', 'coordinates': dst_polys[0]})
        merged_away.add(src_name)
        del merge_fallback[src_name]

# pass A, decide which clusters survive as entities
# keeps each entity raw pre-simplify pieces around, since pass B needs the raw rings
# to detect exactly where two countries borders coincide before either side simplifies
entities_meta = []
entity_pieces = []  # parallel to the list above, list of pieces, each a rings list plus a tolerance
dropped_dependency, dropped_small = [], []

for f in d['features']:
    props = f['properties']
    name = props.get('ADMIN') or props.get('NAME') or 'Unknown'
    g = f['geometry']
    if g is None:
        continue
    if SIMPLE and name in merged_away:
        continue

    if SIMPLE and name not in EFFECTIVE_KEEP_ASIS and name not in EFFECTIVE_MERGE_INTO:
        sovereignt = props.get('SOVEREIGNT')
        if name != sovereignt:
            dropped_dependency.append(name)
            continue

    polys = g['coordinates'] if g['type'] == 'MultiPolygon' else [g['coordinates']]
    stats = [ring_area_centroid(p[0]) for p in polys]
    n = len(polys)
    find, union = union_find(n)
    for i in range(n):
        ci, ri, _ = stats[i]
        for j in range(i+1, n):
            cj, rj, _ = stats[j]
            if ang_dist(ci, cj) - ri - rj < GAP_DEG:
                union(i, j)
    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)

    cluster_list = []
    for idxs in groups.values():
        total_area = sum(stats[i][2] for i in idxs)
        main_idx = max(idxs, key=lambda i: stats[i][2])
        c = stats[main_idx][0]
        lon = math.degrees(math.atan2(c[1], c[0]))
        lat = math.degrees(math.asin(max(-1,min(1,c[2]))))
        cluster_list.append({'idxs': idxs, 'area': total_area, 'centroid': [round(lon,3), round(lat,3)]})

    cluster_list.sort(key=lambda c: -c['area'])

    force_keep = SIMPLE and (name in EFFECTIVE_KEEP_ASIS or name in EFFECTIVE_MERGE_INTO)
    for ci, cl in enumerate(cluster_list):
        if SIMPLE and not force_keep and cl['area'] < MIN_AREA_DEG2:
            dropped_small.append(name if ci == 0 else name + ' (piece)')
            continue
        idxs = cl['idxs']
        pieces = []
        for i in idxs:
            poly = polys[i]
            _, radius, _ = stats[i]
            tol = min(DP_TOL, max(radius/10.0, 0.008))
            pieces.append({'rings': poly, 'tol': tol})
        merged_into = merge_fallback.get(name)
        entities_meta.append({
            'n': merged_into or name,
            'main': (ci == 0) and not merged_into,
            'tiny': cl['area'] < TINY_AREA_DEG2,
            'c': cl['centroid'],
            'a': round(cl['area'], 4),
        })
        entity_pieces.append(pieces)

# edge ownership, which entity and piece each raw boundary edge belongs to
# every ring, outer and holes, is indexed, so this doubles as the adjacency source too,
# keeping who is a neighbor and whose vertices get glued together from ever disagreeing
edge_owner = {}
for eidx, pieces in enumerate(entity_pieces):
    for pidx, piece in enumerate(pieces):
        for ring in piece['rings']:
            for e in ring_edges(ring):
                edge_owner.setdefault(e, []).append((eidx, pidx))

adjacency = [set() for _ in entities_meta]
for eidx, pieces in enumerate(entity_pieces):
    for piece in pieces:
        for ring in piece['rings']:
            for a, b in ring_edges(ring):
                for oeidx, _opidx in edge_owner.get((b, a), ()):
                    if oeidx != eidx:
                        adjacency[eidx].add(oeidx)
                        adjacency[oeidx].add(eidx)

# pass B, shared-vertex topology
# each ring is walked edge by edge and split into alternating segments, shared with one
# neighbor or private coastline, a shared segment is simplified once, by whichever owning
# entity is reached first, then cached, the second owner reuses the same result reversed
# that is what guarantees both sides end up with the literal same vertex indices along
# their border, the foundation for any future border editing feature
VERTS = []
POOL = {}
def pool_idx(pt):
    key = (round(pt[0], 4), round(pt[1], 4))
    i = POOL.get(key)
    if i is None:
        i = len(VERTS)
        POOL[key] = i
        VERTS.append([key[0], key[1]])
    return i

segment_cache = {}  # key is the entity pair plus endpoints, value is this side points and index list
def shared_segment_indices(eidx, pidx, oeidx, opidx, seg_pts, closed):
    if closed:
        key = (min(eidx, oeidx), max(eidx, oeidx), 'closed')
    else:
        endpoints = tuple(sorted([tuple(seg_pts[0]), tuple(seg_pts[-1])]))
        key = (min(eidx, oeidx), max(eidx, oeidx), endpoints)
    cached = segment_cache.get(key)
    if cached is not None:
        cached_pts, cached_idx = cached
        return cached_idx if seg_pts == cached_pts else list(reversed(cached_idx))
    tol = min(entity_pieces[eidx][pidx]['tol'], entity_pieces[oeidx][opidx]['tol'])
    if closed:
        simplified = simplify_ring(seg_pts + [seg_pts[0]], tol)
    else:
        simplified = simplify_open(seg_pts, tol)
    idx_list = [pool_idx(p) for p in simplified]
    segment_cache[key] = (seg_pts, idx_list)
    return idx_list

entities = []
for eidx, meta in enumerate(entities_meta):
    rings_out = []
    for pidx, piece in enumerate(entity_pieces[eidx]):
        piece_tol = piece['tol']
        piece_rings_out = []
        for ring in piece['rings']:
            pts = [(round(p[0], 6), round(p[1], 6)) for p in ring]
            if pts[0] == pts[-1]:
                pts = pts[:-1]
            n = len(pts)
            owners = []
            for i in range(n):
                a, b = pts[i], pts[(i + 1) % n]
                owner = None
                for oeidx, opidx in edge_owner.get((b, a), ()):
                    if oeidx != eidx:
                        owner = (oeidx, opidx)
                        break
                owners.append(owner)

            # rotate to a point where ownership changes, so the walk below never wraps a segment across the seam
            start = None
            for i in range(n):
                if owners[i - 1] != owners[i]:
                    start = i
                    break

            ring_idx_list = []
            if start is None:
                # every edge has the same owner, either a fully private ring or one fully shared with a neighbor
                owner = owners[0]
                if owner is None:
                    simplified = simplify_ring([list(p) for p in pts] + [list(pts[0])], piece_tol)
                    ring_idx_list = [pool_idx(p) for p in simplified]
                else:
                    oeidx, opidx = owner
                    ring_idx_list = shared_segment_indices(eidx, pidx, oeidx, opidx, [list(p) for p in pts], True)
            else:
                pts_r = pts[start:] + pts[:start]
                owners_r = owners[start:] + owners[:start]
                nn = len(pts_r)
                segs = []
                g_start = 0
                owner_g = owners_r[0]
                for i in range(1, nn):
                    if owners_r[i] != owner_g:
                        segs.append((owner_g, pts_r[g_start:i + 1]))
                        g_start = i
                        owner_g = owners_r[i]
                segs.append((owner_g, pts_r[g_start:] + [pts_r[0]]))

                for owner, seg_pts in segs:
                    seg_pts_l = [list(p) for p in seg_pts]
                    if owner is None:
                        simplified = simplify_open(seg_pts_l, piece_tol)
                        idx_list = [pool_idx(p) for p in simplified]
                    else:
                        oeidx, opidx = owner
                        idx_list = shared_segment_indices(eidx, pidx, oeidx, opidx, seg_pts_l, False)
                    if ring_idx_list and ring_idx_list[-1] == idx_list[0]:
                        ring_idx_list.extend(idx_list[1:])
                    else:
                        ring_idx_list.extend(idx_list)
                if len(ring_idx_list) > 1 and ring_idx_list[-1] == ring_idx_list[0]:
                    ring_idx_list.pop()

            piece_rings_out.append(ring_idx_list)
        rings_out.append(piece_rings_out)

    entities.append(dict(meta, rings=rings_out, nb=sorted(adjacency[eidx])))

with open(OUT, 'w') as fh:
    json.dump({'verts': VERTS, 'entities': entities}, fh, separators=(',', ':'))

print('tier:', TIER, '(min-area=%.3f, simplify-tolerance=%.3f)' % (MIN_AREA_DEG2, DP_TOL) if SIMPLE else '(simplify-tolerance=%.3f)' % DP_TOL)
print('entities:', len(entities))
print('tiny:', sum(1 for e in entities if e['tiny']))
print('territories (non-main):', sum(1 for e in entities if not e['main']))
if SIMPLE:
    print('dropped as dependency/territory (%d):' % len(dropped_dependency), sorted(set(dropped_dependency)))
    print('dropped as too small (%d):' % len(dropped_small), sorted(set(dropped_small)))
print('adjacency: %d entities with 0 neighbors, avg %.1f neighbors' % (
    sum(1 for e in entities if not e['nb']), sum(len(e['nb']) for e in entities) / max(1, len(entities))))
print('vertices: %d total, %d shared border segments' % (len(VERTS), len(segment_cache)))
print('output size bytes:', os.path.getsize(OUT))

"""Study 4: placing and shaping clusters in 3D.

  python layout.py <labels-name> [--out layout.json]

Layouts (cluster centres, normalised so the scene fits [-1,1]^3):
  umap-mean      mean of member positions in the existing BL 3D UMAP (coords3d)
  umap-relaxed   umap-mean + collision relaxation (weak anchor to the start)
  centroid-umap  fresh 3D UMAP of the k embedding centroids + relaxation
  centroid-mds   metric MDS of centroid cosine distances + relaxation
  force          seeded from umap-mean: springs to embedding neighbours + collision
Shapes (all equal volume per cluster, radius ~ cbrt(count)):
  sphere, ellipsoid (axes from member covariance in the BL layout), cube (rounded cube proxy),
  blob (42-direction support radii, 90th percentile of member extent; star-shaped low-poly)
Metrics: overlap share, empty share, overlapping pairs, neighbour agreement, distance
Spearman, sightlines (visible / occluded clusters from typical viewpoints).
"""
import argparse
import numpy as np
from scipy.stats import spearmanr
from common import *


def icosphere_dirs():
    t = (1 + 5 ** .5) / 2
    v = np.array([[-1, t, 0], [1, t, 0], [-1, -t, 0], [1, -t, 0], [0, -1, t], [0, 1, t], [0, -1, -t], [0, 1, -t],
                  [t, 0, -1], [t, 0, 1], [-t, 0, -1], [-t, 0, 1]], dtype=np.float64)
    f = [(0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11), (1, 5, 9), (5, 11, 4), (11, 10, 2), (10, 7, 6), (7, 1, 8),
         (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8), (3, 8, 9), (4, 9, 5), (2, 4, 11), (6, 2, 10), (8, 6, 7), (9, 8, 1)]
    mids = {}
    for a, b, c in f:
        for i, j in ((a, b), (b, c), (c, a)):
            mids[tuple(sorted((i, j)))] = v[i] + v[j]
    return unit(np.concatenate([v, np.array(list(mids.values()))]))  # 42 directions


DIRS = icosphere_dirs()


def normalise(pos, radii=None):
    """Centre and scale so centres (plus radii) fit [-1,1]^3."""
    c = (pos.max(0) + pos.min(0)) / 2
    p = pos - c
    ext = np.abs(p).max() if radii is None else (np.abs(p) + radii[:, None]).max()
    return p / ext, 1 / ext


def radii_for(counts, pos, fill):
    """Sphere radii ~ cbrt(count), scaled so total sphere volume = fill x volume of the centres' bounding box."""
    box = np.prod(np.maximum(pos.max(0) - pos.min(0), 1e-6))
    w = np.cbrt(counts / counts.mean())
    r0 = (fill * box / (4 / 3 * np.pi * (w ** 3).sum())) ** (1 / 3)
    return r0 * w


def relax(pos, radii, margin=1.08, anchor=0.02, iters=400):
    """Push overlapping spheres apart; weak spring back to the start."""
    p = pos.copy()
    for _ in range(iters):
        d = p[:, None] - p[None]
        dist = np.linalg.norm(d, axis=2) + 1e-9
        need = (radii[:, None] + radii[None]) * margin - dist
        np.fill_diagonal(need, 0)
        push = np.where(need > 0, need, 0)
        if push.max() < 1e-5:
            break
        # lighter clusters move more
        wgt = radii[None] ** 3 / (radii[:, None] ** 3 + radii[None] ** 3)
        p += ((d / dist[..., None]) * (push * wgt)[..., None]).sum(1) * 0.5
        p += (pos - p) * anchor
    return p


def force(pos, radii, cent, m=6, iters=500):
    """Seeded from `pos`. Springs pull each cluster toward its m embedding neighbours (rest length
    2x touching), a soft all-pairs repulsion out to 3x touching stops the scene collapsing into a
    ball, a weak anchor keeps the seed's geography, collisions are resolved last."""
    sim = cent @ cent.T
    np.fill_diagonal(sim, -1)
    nb = np.argsort(-sim, axis=1)[:, :m]
    p = pos.copy()
    rr = radii[:, None] + radii[None]
    for it in range(iters):
        step = 0.08 * (1 - it / iters) + 0.01
        f = np.zeros_like(p)
        for j in range(m):
            o = nb[:, j]
            d = p[o] - p
            dist = np.linalg.norm(d, axis=1, keepdims=True) + 1e-9
            rest = (radii + radii[o])[:, None] * 2.0
            pull = d / dist * (dist - rest) * (1.0 / (j + 1))
            f += pull
            np.add.at(f, o, -pull * 0.5)
        d = p[:, None] - p[None]
        dist = np.linalg.norm(d, axis=2) + 1e-9
        rep = np.maximum(3.0 * rr - dist, 0) * 0.15
        np.fill_diagonal(rep, 0)
        f += ((d / dist[..., None]) * rep[..., None]).sum(1)
        f += (pos - p) * 0.03
        p += f * step
    return relax(p, radii, anchor=0.0)


def ellipsoids(coords, labels, k, radii):
    """Unit-volume-normalised axes from member covariance in the BL layout, rescaled to sphere volume."""
    axes = np.zeros((k, 3))
    rot = np.zeros((k, 3, 3))
    for c in range(k):
        x = coords[labels == c]
        # robust: drop the 10% of members farthest from the median (UMAP strays)
        med = np.median(x, 0)
        d = np.linalg.norm(x - med, axis=1)
        x = x[d <= np.percentile(d, 90)]
        w, v = np.linalg.eigh(np.cov(x.T) + 1e-9 * np.eye(3))
        s = np.sqrt(np.maximum(w, 1e-9))[::-1]
        v = v[:, ::-1]
        s = np.clip(s / s[0], 0.35, 1.0)          # cap elongation at ~3:1 so shapes stay readable
        s = s / np.cbrt(np.prod(s))                # unit volume
        axes[c] = s * radii[c]
        rot[c] = v
    return axes, rot


def blobs(coords, labels, k, radii):
    """42 support radii per cluster (90th pct of member projection), normalised to sphere volume."""
    out = np.zeros((k, len(DIRS)))
    for c in range(k):
        x = coords[labels == c]
        x = x - np.median(x, 0)
        proj = x @ DIRS.T
        r = np.percentile(np.maximum(proj, 0), 90, axis=0)
        r = np.clip(r / max(r.mean(), 1e-9), 0.45, 1.8)
        r = r / np.cbrt((r ** 3).mean())
        out[c] = r * radii[c]
    return out


def inside(points, pos, shape, radii, axes=None, rot=None, blob=None, chunk=20000):
    """Count of shapes containing each sample point, and pair overlap counts."""
    k = len(pos)
    cnt = np.zeros(len(points), np.int32)
    pair = np.zeros((k, k), np.int32)
    for s in range(0, len(points), chunk):
        p = points[s:s + chunk]
        d = p[:, None] - pos[None]                     # m x k x 3
        if shape == 'sphere':
            m = (d ** 2).sum(2) <= radii[None] ** 2
        elif shape == 'cube':
            h = radii * (4 / 3 * np.pi) ** (1 / 3) / 2   # equal volume
            m = (np.abs(d) <= h[None, :, None]).all(2)
        elif shape == 'ellipsoid':
            loc = np.einsum('mkj,kji->mki', d, rot)      # into each ellipsoid's frame
            m = ((loc / axes[None]) ** 2).sum(2) <= 1
        elif shape == 'blob':
            dist = np.linalg.norm(d, axis=2) + 1e-12
            m = np.zeros(dist.shape, bool)
            cand = dist <= blob.max(1)[None]
            ii, kk = np.nonzero(cand)
            dirs = d[ii, kk] / dist[ii, kk][:, None]
            j = np.argmax(dirs @ DIRS.T, axis=1)         # nearest support direction
            m[ii, kk] = dist[ii, kk] <= blob[kk, j]
        cnt[s:s + chunk] = m.sum(1)
        multi = m[m.sum(1) >= 2].astype(np.int32)
        pair += multi.T @ multi
    np.fill_diagonal(pair, 0)
    return cnt, pair


def sightlines(pos, radii, axes, rot, shape, rng, views=120, rays=3000):
    """First-hit ray casting. Viewpoints: half on a shell outside the scene looking in (70 deg cone),
    half at free interior points looking in random directions (90 deg cone).
    Returns mean clusters visible (>=0.5% of rays), mean clusters in frustum, mean occluded share."""
    k = len(pos)
    centre = pos.mean(0)
    scene_r = np.linalg.norm(pos - centre, axis=1).max()
    res = {'outside': [], 'inside': []}
    for v in range(views):
        outside = v % 2 == 0
        if outside:
            eye = centre + unit(rng.normal(size=(1, 3)))[0] * scene_r * 1.6
            fwd = unit((centre - eye)[None])[0]
            half = np.deg2rad(35)
        else:
            for _ in range(200):
                eye = centre + rng.uniform(-1, 1, 3) * scene_r * 0.7
                if (np.linalg.norm(pos - eye, axis=1) > radii * 1.3).all():
                    break
            fwd = unit(rng.normal(size=(1, 3)))[0]
            half = np.deg2rad(45)
        # rays uniformly in the cone
        u = rng.uniform(np.cos(half), 1, rays)
        phi = rng.uniform(0, 2 * np.pi, rays)
        a = unit(np.cross(fwd, [0.3, 1, 0.2])[None])[0]
        b = np.cross(fwd, a)
        s = np.sqrt(1 - u ** 2)
        dirs = u[:, None] * fwd + (s * np.cos(phi))[:, None] * a + (s * np.sin(phi))[:, None] * b
        if shape == 'ellipsoid':
            o = np.einsum('kj,kji->ki', eye[None] - pos, rot) / axes       # k x 3
            dl = np.einsum('rj,kji->rki', dirs, rot) / axes[None]          # r x k x 3
            A = (dl ** 2).sum(2)
            B = (dl * o[None]).sum(2)
            C = (o ** 2).sum(1)[None] - 1
        else:
            o = eye[None] - pos
            A = np.ones((rays, 1))
            B = dirs @ o.T
            C = (o ** 2).sum(1)[None] - radii[None] ** 2
        disc = B ** 2 - A * C
        t = np.where(disc > 0, (-B - np.sqrt(np.maximum(disc, 0))) / A, np.inf)
        t = np.where(t > 0, t, np.inf)
        hits = np.isfinite(t)                       # rays that would hit cluster j if alone
        first = np.argmin(t, axis=1)
        any_hit = hits.any(1)
        would = hits.sum(0)                         # per cluster unoccluded ray count
        got = np.bincount(first[any_hit], minlength=k)
        infr = would >= max(3, rays * 0.001)        # big enough on screen to matter
        vis = got >= np.maximum(3, 0.5 * would)     # at least half of its silhouette showing
        res['outside' if outside else 'inside'].append(
            (int(infr.sum()), int((infr & vis).sum()), int((infr & (got == 0)).sum()), float(any_hit.mean())))
    out = {}
    for key, rows in res.items():
        r = np.array(rows, dtype=np.float64)
        out[key] = {'inFrustum': round(r[:, 0].mean(), 1), 'mostlyVisible': round(r[:, 1].mean(), 1),
                    'fullyHidden': round(r[:, 2].mean(), 1), 'screenCoverage': round(r[:, 3].mean(), 3)}
    return out


def nbr_agreement(cent, pos, radii, m=5):
    sim = cent @ cent.T
    np.fill_diagonal(sim, -2)
    e = np.argsort(-sim, axis=1)[:, :m]
    d = np.linalg.norm(pos[:, None] - pos[None], axis=2)
    np.fill_diagonal(d, np.inf)
    l = np.argsort(d, axis=1)[:, :m]
    agree = float(np.mean([len(set(a) & set(b)) / m for a, b in zip(e, l)]))
    iu = np.triu_indices(len(cent), 1)
    rho = float(spearmanr(np.arccos(np.clip(sim[iu], -1, 1)), d[iu]).statistic)
    top1 = float(np.mean([e[i, 0] in l[i] for i in range(len(cent))]))
    return agree, rho, top1, e


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('name')
    ap.add_argument('--out', default=None)
    ap.add_argument('--fills', default='0.04,0.08,0.16')
    a = ap.parse_args()
    labels = np.load(WORK / 'labels' / f'{a.name}.i32.npy')
    z = load_z(128)
    coords = load_coords().astype(np.float64)
    k = int(labels.max()) + 1
    counts = np.bincount(labels[labels >= 0], minlength=k).astype(np.float64)
    cent = centroids_of(z, labels, k).astype(np.float64)
    rng = np.random.default_rng(SEED)

    mean_pos = np.stack([coords[labels == c].mean(0) for c in range(k)])
    base, _ = normalise(mean_pos)

    # member interpenetration in the existing layout (before any shape is drawn)
    import faiss
    ix = faiss.IndexFlatL2(3)
    ix.add(coords.astype(np.float32))
    q = rng.choice(np.flatnonzero(labels >= 0), 20000, replace=False)
    _, nn = ix.search(coords[q].astype(np.float32), 9)
    mixing = 1 - float((labels[nn[:, 1:]] == labels[q][:, None]).mean())

    import umap
    from sklearn.manifold import MDS
    um = umap.UMAP(n_components=3, n_neighbors=min(15, k - 1), min_dist=0.3, metric='cosine', random_state=7).fit_transform(cent)
    um, _ = normalise(um.astype(np.float64))
    dist = np.arccos(np.clip(cent @ cent.T, -1, 1))
    mds = MDS(n_components=3, dissimilarity='precomputed', random_state=7, n_init=4, normalized_stress='auto').fit_transform(dist)
    mds, _ = normalise(mds)

    results, geometry = [], {}
    fills = [float(x) for x in a.fills.split(',')]
    for fill in fills:
        variants = {}
        r_base = radii_for(counts, base, fill)
        variants['umap-mean'] = (base, r_base)
        variants['umap-relaxed'] = (relax(base, r_base), r_base)
        r_um = radii_for(counts, um, fill)
        variants['centroid-umap'] = (relax(um, r_um), r_um)
        r_mds = radii_for(counts, mds, fill)
        variants['centroid-mds'] = (relax(mds, r_mds), r_mds)
        variants['force'] = (force(base, r_base, cent), r_base)
        for lname, (pos, radii) in variants.items():
            pos, scale = normalise(pos, radii)
            radii = radii * scale
            axes, rot = ellipsoids(coords, labels, k, radii)
            blob = blobs(coords, labels, k, radii)
            agree, rho, top1, emb_nb = nbr_agreement(cent, pos, radii)
            pts = rng.uniform(-1, 1, (200000, 3))
            moved = float(np.linalg.norm(pos - normalise(variants['umap-mean'][0], variants['umap-mean'][1])[0], axis=1).mean())
            for shape in ('sphere', 'ellipsoid', 'cube', 'blob'):
                cnt, pair = inside(pts, pos, shape, radii, axes, rot, blob)
                filled = float((cnt >= 1).mean())
                over = float((cnt >= 2).mean())
                row = {'layout': lname, 'shape': shape, 'fill': fill, 'k': k,
                       'filledShare': round(filled, 4), 'emptyShare': round(1 - filled, 4),
                       'overlapShareOfFilled': round(over / max(filled, 1e-9), 4),
                       'overlappingPairs': int((pair > 0).sum() // 2),
                       'clustersTouchingAnother': int((pair.sum(1) > 0).sum()),
                       'nbrAgreement5': round(agree, 3), 'nearestNbrAdjacent': round(top1, 3), 'distanceSpearman': round(rho, 3),
                       'meanDisplacementFromUmapMean': round(moved, 3)}
                if shape in ('sphere', 'ellipsoid'):
                    row['sightlines'] = sightlines(pos, radii, axes, rot, shape, np.random.default_rng(SEED), views=80, rays=2500)
                results.append(row)
                print(row, flush=True)
            if fill == fills[len(fills) // 2]:
                geometry[lname] = {'pos': np.round(pos, 4).tolist(), 'radius': np.round(radii, 4).tolist(),
                                   'axes': np.round(axes, 4).tolist(), 'rot': np.round(rot, 3).tolist(),
                                   'blob': np.round(blob, 4).tolist()}
    out = {'labels': a.name, 'k': k, 'n': int((labels >= 0).sum()), 'counts': counts.astype(int).tolist(),
           'memberMixingInBlLayout': round(mixing, 4), 'blobDirections': np.round(DIRS, 4).tolist(),
           'geometryFill': fills[len(fills) // 2], 'results': results, 'geometry': geometry,
           'embeddingNeighbours': emb_nb.tolist()}
    dump(a.out or STUDY / f'layout-{a.name}.json', out)


if __name__ == '__main__':
    main()

"""
raster_preview.py - fast display of PostGIS rasters in "View map" (used by map_routes.py).

Like ArcGIS Pro's display cache: the raster is read from PostGIS ONCE, tile by tile, already
projected to Web Mercator on a grid of at most MAP_MAX_PX pixels (default 2048) - so PostgreSQL
never has to merge the full-resolution image in memory. All bands are kept in memory (and on
disk in server/.map_cache/, so a restart does not read them again). Choosing other bands or
another stretch is then done here with numpy and takes well under a second.

The cache is rebuilt automatically when the table changes (row count / size on disk).
"""
import os
import struct
import threading
import time
import zlib

import numpy as np

MAX_PX = int(os.environ.get("MAP_MAX_PX", "2048"))
CACHE_DIR = os.environ.get("MAP_CACHE_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), ".map_cache")
_MEM = {}                    # fqn -> dict(data, valid, bounds, sig)
_LOCKS = {}
_LOCKS_GUARD = threading.Lock()

# PostGIS WKB pixel types -> numpy dtype
_PIX = {0: "u1", 1: "u1", 2: "u1", 3: "i1", 4: "u1", 5: "<i2", 6: "<u2", 7: "<i4", 8: "<u4",
        10: "<f4", 11: "<f8"}


def _lock(fqn):
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(fqn, threading.Lock())


def _parse_wkb(buf):
    """PostGIS raster WKB -> (ulx, uly, width, height, [(array, nodata or None), ...])."""
    buf = bytes(buf)
    little = buf[0] == 1
    e = "<" if little else ">"
    _ver, nb, sx, sy, ulx, uly, kx, ky, srid, w, h = struct.unpack_from(e + "HHddddddiHH", buf, 1)
    off = 61
    bands = []
    for _ in range(nb):
        flags = buf[off]; off += 1
        pt = flags & 0x0F
        dt = np.dtype(_PIX[pt]).newbyteorder(e)
        size = dt.itemsize
        nod = np.frombuffer(buf, dt, 1, off)[0] if flags & 0x40 else None
        off += size
        if flags & 0x80:                                  # out-db band: not supported here
            raise ValueError("out-of-database raster bands cannot be previewed")
        a = np.frombuffer(buf, dt, w * h, off).reshape(h, w)
        off += w * h * size
        bands.append((a, None if nod is None else float(nod)))
    return ulx, uly, w, h, bands


def _signature(cur, tb):
    cur.execute(f"SELECT count(*), pg_total_relation_size('{tb}'::regclass) FROM {tb}")
    n, size = cur.fetchone()
    return f"{n}:{size}"


def _file(fqn):
    safe = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in fqn)
    return os.path.join(CACHE_DIR, safe + ".npz")


QUICK_PX = int(os.environ.get("MAP_QUICK_PX", "768"))     # the first, quick preview


def load(fqn, conn, schema, name, rast, log=print, px=None):
    """All bands of the raster on a Web Mercator grid: dict(data[h,w,nb], valid[h,w], bounds4326).
    px: longest side of the grid (MAX_PX = full detail; QUICK_PX = the quick first preview)."""
    px = px or MAX_PX
    if px != MAX_PX:
        fqn = f"{fqn}@{px}"                    # a separate cache for each size
    tb = f'"{schema}"."{name}"'
    r = f'"{rast}"'
    with _lock(fqn):
        cur = conn.cursor()
        sig = _signature(cur, tb)
        hit = _MEM.get(fqn)
        if hit and hit["sig"] == sig:
            hit["checked"] = time.time()
            return hit
        path = _file(fqn)
        if os.path.exists(path):
            try:
                z = np.load(path, allow_pickle=False)
                if str(z["sig"]) == sig:
                    hit = {"data": z["data"], "valid": z["valid"], "bounds": [float(v) for v in z["bounds"]], "sig": sig,
                           "checked": time.time()}
                    _MEM[fqn] = hit
                    log(f"[map] {name}: image read from the display cache")
                    return hit
            except Exception as e:
                log(f"[map] {name}: cache file unreadable ({e}); reading the raster again")

        t0 = time.time()
        # the grid: the raster's extent in Web Mercator, longest side MAX_PX pixels
        cur.execute(f"""SELECT ST_XMin(e), ST_YMin(e), ST_XMax(e), ST_YMax(e), n FROM (
                          SELECT ST_Transform(ST_SetSRID(ST_Extent(ST_Envelope({r}))::geometry, min(ST_SRID({r}))), 3857) e,
                                 max(ST_NumBands({r})) n
                          FROM {tb} WHERE {r} IS NOT NULL) q""")
        x1, y1, x2, y2, nb = cur.fetchone()
        if x1 is None:
            raise ValueError("the raster table is empty")
        cur.execute(f"SELECT min(ST_ScaleX({r})), min(ST_SRID({r})) FROM {tb} WHERE {r} IS NOT NULL")
        native_px, srid = cur.fetchone()
        if not srid:
            raise ValueError("the raster has no coordinate system (SRID 0); reload it with load_raster.py --srid <EPSG>")
        s = max(x2 - x1, y2 - y1) / px
        W = max(1, int(np.ceil((x2 - x1) / s)))
        H = max(1, int(np.ceil((y2 - y1) / s)))
        log(f"[map] {name}: reading {nb} bands into a {W} x {H} preview (one-time, please wait) ...")
        data = None
        valid = np.zeros((H, W), bool)
        ref = f"ST_MakeEmptyRaster({W}, {H}, {x1!r}, {y2!r}, {s!r}, {-s!r}, 0, 0, 3857)"
        # each tile is projected onto the preview grid by PostGIS (small), then placed here
        cur.execute(f"SELECT ST_AsBinary(ST_Transform({r}, {ref}, 'Bilinear')) FROM {tb} WHERE {r} IS NOT NULL")
        n_tiles = 0
        while True:
            rows = cur.fetchmany(200)
            if not rows:
                break
            for (wkb,) in rows:
                if wkb is None:
                    continue
                ulx, uly, w, h, bands = _parse_wkb(wkb)
                if data is None:
                    dt = np.result_type(*[a.dtype for a, _ in bands])
                    data = np.zeros((H, W, len(bands)), dt)
                c0 = int(round((ulx - x1) / s))
                r0 = int(round((y2 - uly) / s))
                ca, ra = max(0, c0), max(0, r0)
                cb, rb = min(W, c0 + w), min(H, r0 + h)
                if ca >= cb or ra >= rb:
                    continue
                sl = (slice(ra - r0, rb - r0), slice(ca - c0, cb - c0))
                ok = np.zeros((rb - ra, cb - ca), bool)
                for a, nod in bands:
                    v = a[sl]
                    ok |= (v != (0 if nod is None else nod)) & np.isfinite(v)
                for i, (a, nod) in enumerate(bands):
                    tgt = data[ra:rb, ca:cb, i]
                    tgt[ok] = a[sl][ok]
                valid[ra:rb, ca:cb] |= ok
                n_tiles += 1
        if data is None:
            raise ValueError("no tiles could be read")
        cur.execute(f"""SELECT ST_XMin(g), ST_YMin(g), ST_XMax(g), ST_YMax(g) FROM (
                          SELECT ST_Transform(ST_MakeEnvelope({x1!r}, {y2 - H * s!r}, {x1 + W * s!r}, {y2!r}, 3857), 4326) g) q""")
        bounds = [float(v) for v in cur.fetchone()]
        hit = {"data": data, "valid": valid, "bounds": bounds, "sig": sig, "checked": time.time()}
        _MEM[fqn] = hit
        try:
            os.makedirs(CACHE_DIR, exist_ok=True)
            tmp = path + ".tmp.npz"
            np.savez(tmp, data=data, valid=valid, bounds=np.array(bounds), sig=np.array(sig))
            os.replace(tmp, path)
        except Exception as e:
            log(f"[map] {name}: could not save the display cache ({e})")
        log(f"[map] {name}: {n_tiles} tiles read into a {W} x {H} {'preview' if px == MAX_PX else 'quick preview'} "
            f"in {time.time() - t0:.1f}s")
        return hit


def band_stats(hit):
    """[(min, max)] per band over the valid pixels (sampled)."""
    d, v = hit["data"], hit["valid"]
    step = max(1, int(np.sqrt(v.size / 250000)))
    dv, vv = d[::step, ::step], v[::step, ::step]
    out = []
    for i in range(d.shape[2]):
        x = dv[..., i][vv]
        out.append((float(x.min()), float(x.max())) if x.size else (None, None))
    return out


def _sample(hit, i):
    """Sorted sample (~250 000 valid pixels) of band i (0-based), kept for later stretches."""
    cache = hit.setdefault("samples", {})
    if i not in cache:
        d, v = hit["data"], hit["valid"]
        step = max(1, int(np.sqrt(v.size / 250000)))
        cache[i] = np.sort(d[::step, ::step, i][v[::step, ::step]].astype("f8"))
    return cache[i]


def _range(x, stretch, clip, sd, is8):
    """(low, high) of the stretch, from the sorted sample x."""
    if x.size == 0:
        return 0.0, 1.0
    if stretch == "none":
        if is8:
            return 0.0, 255.0
        stretch = "minmax"                    # 16-bit / float data would be all white
    if stretch == "percent":
        lo = x[int((x.size - 1) * clip / 100.0)]
        hi = x[int((x.size - 1) * (1 - clip / 100.0))]
    elif stretch == "stddev":
        m, st = float(x.mean()), float(x.std())
        lo, hi = m - sd * st, m + sd * st
    else:
        lo, hi = x[0], x[-1]
    lo, hi = float(lo), float(hi)
    if not np.isfinite(lo) or not np.isfinite(hi) or hi <= lo:
        hi = lo + 1
    return lo, hi


def _to8(band, lo, hi):
    """Band values -> 0..255. Integer bands use a lookup table (much faster than arithmetic)."""
    if band.dtype.kind in "ui" and band.dtype.itemsize <= 2:
        info = np.iinfo(band.dtype)
        vals = np.arange(info.min, info.max + 1, dtype="f4")
        lut = np.clip((vals - lo) * (255.0 / (hi - lo)), 0, 255).astype(np.uint8)
        return lut[band.astype(np.int64) - info.min] if info.min else lut[band]
    return np.clip((band.astype("f4") - lo) * (255.0 / (hi - lo)), 0, 255).astype(np.uint8)


def render(hit, bands, stretch="percent", clip=2.0, sd=2.0):
    """(image bytes, media type, ranges): 3 bands (1-based numbers), transparent outside the image.
    WebP (8x smaller than PNG, 3x faster to make); PNG if this Pillow has no WebP."""
    d, v = hit["data"], hit["valid"]
    is8 = d.dtype.itemsize == 1
    rgba = np.empty(v.shape + (4,), np.uint8)
    ranges = []
    done = {}
    for k, b in enumerate(bands):
        lo, hi = _range(_sample(hit, b - 1), stretch, clip, sd, is8)
        ranges.append((lo, hi))
        if b not in done:
            done[b] = _to8(d[..., b - 1], lo, hi)
        rgba[..., k] = done[b]
    rgba[..., 3] = np.where(v, 255, 0)
    try:
        from PIL import Image, features
        if features.check("webp"):
            import io
            out = io.BytesIO()
            Image.fromarray(rgba, "RGBA").save(out, "WEBP", quality=88, method=0)
            return out.getvalue(), "image/webp", ranges
    except ImportError:
        pass
    return _png(rgba), "image/png", ranges


def _png(rgba):
    """Minimal PNG encoder (RGBA), used when Pillow has no WebP."""
    h, w, _ = rgba.shape
    raw = np.empty((h, w * 4 + 1), np.uint8)
    raw[:, 0] = 0
    raw[:, 1:] = rgba.reshape(h, w * 4)

    def chunk(tag, body):
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw.tobytes(), 3)) + chunk(b"IEND", b""))


def peek(fqn):
    """The display cache of a raster if it is in memory or on disk (no database check)."""
    hit = _MEM.get(fqn)
    if hit is not None:
        return hit
    path = _file(fqn)
    if os.path.exists(path):
        try:
            z = np.load(path, allow_pickle=False)
            return {"data": z["data"], "valid": z["valid"], "bounds": [float(v) for v in z["bounds"]],
                    "sig": str(z["sig"]), "checked": 0}
        except Exception:
            return None
    return None


def cached(fqn, max_age=60):
    """The in-memory image if it was checked against the table less than max_age seconds ago
    (band changes then need no database at all)."""
    hit = _MEM.get(fqn)
    if hit and time.time() - hit.get("checked", 0) < max_age:
        return hit
    return None


def building(fqn):
    """True while the full-detail image is being read."""
    return _lock(fqn).locked()


def warm(fqn, connect, schema, name, rast, log=print):
    """Start reading the full-detail raster in the background (when the map window opens)."""
    if fqn in _MEM or _lock(fqn).locked():
        return

    def run():
        conn = None
        try:
            conn = connect()
            load(fqn, conn, schema, name, rast, log)
        except Exception as e:
            log(f"[map] {name}: background read failed: {type(e).__name__}: {e}")
        finally:
            if conn is not None:
                conn.close()
    threading.Thread(target=run, daemon=True).start()

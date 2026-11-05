"""
data_package.py - builds the file a requester downloads once a data request is approved.

    every dataset           ->  <name>.zip    metadata.json + README.md (with the API token)
    table without geometry  ->    + <name>.xlsx   sheet "Data"  + sheet "Metadata"
    layer with geometry     ->    + <name>.geojson
                                    shapefile/<name>.shp/.shx/.dbf/.prj/.cpg  (one set per geometry kind)
    raster / imagery        ->    + <name>.tif    GeoTIFF, from a PostGIS raster table
                                    (or the original file: custom property filePath, or RASTER_DIR)

Everything is built in memory from the same sources access_api.py already reads
(PostGIS, the exported layer files, ArcGIS Online, raster files), so nothing is stored
on disk. Vector coordinates are delivered in WGS 84 (EPSG:4326); rasters keep their
own projection (it is in the GeoTIFF and in metadata.json).

Needs:  pip install openpyxl pyshp
"""
import datetime as _dt
import decimal
import gzip
import html
import io
import json
import sys
import os
import re
import time
import zipfile

MAX_ROWS = int(os.environ.get("PACKAGE_MAX_ROWS", "200000"))
INSTITUTION = "Rwanda Space Agency"
PORTAL = "Geospatial Data Portal"
WGS84_PRJ = ('GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984",SPHEROID["WGS_1984",6378137.0,298.257223563]],'
             'PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]]')


class PackageError(Exception):
    """A problem the requester or admin should read (missing source, unsupported type)."""


# ------------------------------------------------------------------ values
def _plain(v):
    """Database values -> JSON/Excel/DBF friendly values."""
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, (_dt.datetime, _dt.date, _dt.time)):
        return v.isoformat()
    if isinstance(v, (bytes, memoryview)):
        return None
    if isinstance(v, (list, dict)):
        return json.dumps(v, default=str)
    return str(v)


def _strip_html(text):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text or ""))).strip()


def safe_name(name):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name).strip("._") or "dataset"


# ------------------------------------------------------------------ reading
def read_dataset(table):
    """Return {"columns": [...], "rows": [[...]], "geometries": [geojson|None] or None}.
    `geometries` is None for tables without a geometry column."""
    import access_api as A
    item = (table.get("extension") or {}).get("agolItemId")
    if item and is_agol_raster(table):
        try:
            return {"raster": agol_raster(table)}
        except PackageError:
            raise
        except MemoryError:
            raise PackageError("the image is too large for the server's memory; lower RASTER_EXPORT_MAX_MB "
                               "in ~/.geohub.env and restart")
        except Exception as ex:                   # never a bare 500: say what went wrong
            import traceback
            print("[image]", table.get("fullyQualifiedName"), _no_token(traceback.format_exc()), file=sys.stderr)
            raise PackageError(f"{type(ex).__name__}: {_no_token(str(ex))[:300]}")
    if item:
        return _read_agol(A, table)
    path = raster_file(table)
    if path:
        return {"raster": {"path": path, "ext": os.path.splitext(path)[1].lower() or ".tif"}}
    if os.environ.get("PG_ENABLED", "1") == "0":
        return _read_export(A, table["name"])
    fqn = table.get("fullyQualifiedName")
    if not A.is_postgres(fqn):
        raise PackageError(A.where_text(fqn, A.schema_of(fqn), table["name"]))
    return _read_postgis(A, table["name"], A.schema_of(table.get("fullyQualifiedName")),
                         table.get("fullyQualifiedName"))


def _read_postgis(A, name, schema="public", fqn=None):
    if not A.pg_target(fqn)["password"]:
        raise PackageError("PG_PASSWORD is not set on the data service.")
    try:
        conn = A.pg_connect(fqn)      # psycopg2, or pg8000 where Windows blocks psycopg2's DLL
    except Exception as e:
        pg = A.pg_target(fqn)
        raise PackageError(f'could not connect to database "{pg["dbname"]}" on {pg["host"]}:{pg["port"]} as '
                           f'{pg["user"]}: {type(e).__name__}: {getattr(e, "detail", e)}')
    try:
        cur = conn.cursor()
        cur.execute("SET statement_timeout = 120000")
        cur.execute("""SELECT column_name, udt_name FROM information_schema.columns
                       WHERE table_schema=%s AND table_name=%s ORDER BY ordinal_position""", (schema, name))
        info = cur.fetchall()
        if not info:                  # missing, or this login may not read it
            raise PackageError(A.diagnose(conn, fqn, schema, name))
        rast = next((c for c, t in info if t == "raster"), None)
        if rast:                      # imagery: deliver it as a GeoTIFF
            return _read_raster(cur, schema, name, rast)
        cols = [c for c, t in info if t not in ("geometry", "geography")]
        geom = next((c for c, t in info if t in ("geometry", "geography")), None)
        select = ", ".join(f'"{c}"' for c in cols) or "NULL"
        src = f'FROM "{schema}"."{name}" LIMIT %s'
        out = None
        if geom:
            g = f'"{geom}"::geometry'
            # 1) as WGS 84; 2) as stored (unknown or odd projection); 3) attributes only
            for expr in (f"ST_AsGeoJSON(CASE WHEN ST_SRID({g}) IN (0, 4326) THEN {g} "
                         f"ELSE ST_Transform({g}, 4326) END, 7)", f"ST_AsGeoJSON({g}, 7)"):
                try:
                    cur.execute(f"SELECT {select}, {expr} {src}", (MAX_ROWS,))
                    out = cur.fetchall()
                    break
                except Exception as e:
                    print(f"[package] {schema}.{name}: geometry read failed ({type(e).__name__}: {e}); "
                          "trying another way", file=sys.stderr)
            if out is None:
                geom = None
        if out is None:
            cur.execute(f"SELECT {select} {src}", (MAX_ROWS,))
            out = cur.fetchall()
    except PackageError:
        raise
    except Exception as e:
        raise PackageError(f"reading {schema}.{name} failed: {type(e).__name__}: {e}")
    finally:
        conn.close()
    if geom:
        return {"columns": cols, "rows": [[_plain(v) for v in r[:-1]] for r in out],
                "geometries": [_geo(r[-1]) for r in out]}
    return {"columns": cols, "rows": [[_plain(v) for v in r] for r in out], "geometries": None}


def _geo(v):
    if not v:
        return None
    if isinstance(v, dict):
        return v
    try:
        return json.loads(v)
    except (TypeError, ValueError):
        return None


RASTER_EXT = (".tif", ".tiff", ".img", ".jp2", ".vrt", ".nc", ".ecw", ".sid", ".png", ".jpg")
RASTER_MAX_TILES = int(os.environ.get("PACKAGE_MAX_TILES", "5000"))


def raster_file(table):
    """A raster kept as a file instead of in PostGIS: the table's custom property
    filePath (or rasterPath / sourceFile), or <RASTER_DIR>/<name>.tif|.tiff|..."""
    ext = table.get("extension") or {}
    for key in ("filePath", "rasterPath", "sourceFile", "path"):
        p = ext.get(key)
        if isinstance(p, str) and p.strip() and os.path.isfile(os.path.expanduser(p.strip())):
            return os.path.expanduser(p.strip())
    folder = os.environ.get("RASTER_DIR")
    if folder and table.get("name"):
        for root in [folder] + [os.path.join(folder, d) for d in ("tif", "tiff", "raster", "imagery")]:
            for e in RASTER_EXT:
                for n in (table["name"], table["name"].lower()):
                    f = os.path.join(root, n + e)
                    if os.path.isfile(f):
                        return f
    return None


def tiff_band_names(blob, names):
    """Write band names into a GeoTIFF (GDAL_METADATA tag, which QGIS/ArcGIS/rasterio read):
    the first directory is copied to the end of the file with the tag added. Pure Python,
    classic TIFF and BigTIFF; returns the input unchanged if anything looks unusual."""
    import struct
    from xml.sax.saxutils import escape
    if not names:
        return blob
    try:
        end = {b"II": "<", b"MM": ">"}[blob[:2]]
        big = struct.unpack(end + "H", blob[2:4])[0] == 43
        if big:
            off = struct.unpack(end + "Q", blob[8:16])[0]
            n = struct.unpack(end + "Q", blob[off:off + 8])[0]
            esz, ent, cnt, nxt, inline = 20, end + "HHQQ", end + "Q", end + "Q", 8
            first = off + 8
        else:
            off = struct.unpack(end + "I", blob[4:8])[0]
            n = struct.unpack(end + "H", blob[off:off + 2])[0]
            esz, ent, cnt, nxt, inline = 12, end + "HHII", end + "H", end + "I", 4
            first = off + 2
        entries = [blob[first + i * esz:first + (i + 1) * esz] for i in range(n)]
        tags = [struct.unpack(ent, e)[0] for e in entries]
        if 42112 in tags:
            return blob
        next_ifd = blob[first + n * esz:first + n * esz + struct.calcsize(nxt)]
        xml = ("<GDALMetadata>" + "".join(
            f'<Item name="DESCRIPTION" sample="{b - 1}" role="description">{escape(str(t))}</Item>'
            for b, t in sorted(names.items())) + "</GDALMetadata>").encode() + b"\0"
        out = bytearray(blob)
        if len(out) % 2:
            out += b"\0"
        xml_at = len(out)
        out += xml
        if len(out) % 2:
            out += b"\0"
        new = struct.pack(ent, 42112, 2, len(xml), xml_at) if len(xml) > inline else None
        entries.append(new)
        entries.sort(key=lambda e: struct.unpack(ent, e)[0])
        ifd_at = len(out)
        out += struct.pack(cnt, len(entries)) + b"".join(entries) + next_ifd
        if big:
            out[8:16] = struct.pack(end + "Q", ifd_at)
        else:
            if ifd_at > 0xFFFFFFFF:
                return blob
            out[4:8] = struct.pack(end + "I", ifd_at)
        return bytes(out)
    except Exception as e:
        print(f"[package] band names not written into the GeoTIFF ({type(e).__name__}: {e})", file=sys.stderr)
        return blob


def _bytes(v):
    return bytes(v) if isinstance(v, (bytes, bytearray, memoryview)) else v


def _read_raster(cur, schema, name, col):
    """PostGIS raster -> GeoTIFF bytes. Tiles are merged into one image when they line up;
    otherwise each tile becomes its own GeoTIFF (tiles/<name>_0001.tif ...)."""
    for setting in ("SET postgis.gdal_enabled_drivers = 'GTiff'", "SET postgis.enable_outdb_rasters = true"):
        try:
            cur.execute(setting)
        except Exception:
            pass
    r, t = f'"{col}"', f'"{schema}"."{name}"'
    info = {}
    try:
        cur.execute(f"""SELECT count(*), min(ST_SRID({r})), max(ST_NumBands({r})),
                               min(ST_ScaleX({r})), min(abs(ST_ScaleY({r}))),
                               ST_AsGeoJSON(ST_Transform(ST_SetSRID(ST_Extent(ST_Envelope({r}))::geometry,
                                            min(ST_SRID({r}))), 4326), 6)
                        FROM {t} WHERE {r} IS NOT NULL""")
        n, srid, bands, px, py, ext = cur.fetchone()
        info = {"tileCount": n, "srid": srid, "bandCount": bands, "pixelSize": [px, py],
                "extentWGS84": _geo(ext)}
        cur.execute(f"""SELECT n, (ST_BandMetaData(rast, n)).pixeltype, (ST_BandMetaData(rast, n)).nodatavalue
                        FROM (SELECT {r} AS rast FROM {t} WHERE {r} IS NOT NULL LIMIT 1) x,
                             generate_series(1, ST_NumBands(rast)) n ORDER BY n""")
        bands = cur.fetchall()
        names = {}
        try:                                      # band names kept by load_raster.py
            cur.execute("SELECT col_description(%s::regclass, attnum) FROM pg_attribute "
                        "WHERE attrelid = %s::regclass AND attname = %s", (t, t, col))
            row = cur.fetchone()
            if row and row[0] and row[0].startswith("Bands:"):
                for part in row[0][6:].split(","):
                    num, _, label = part.strip().partition(" ")
                    if num.isdigit() and label and label != f"band {num}":
                        names[int(num)] = label
        except Exception:
            pass
        info["bands"] = [{"band": n, "name": names.get(n), "pixelType": pt, "noData": nd} for n, pt, nd in bands]
        types = sorted({b["pixelType"] for b in info["bands"] if b["pixelType"]})
        info["pixelType"] = types[0] if len(types) == 1 else ", ".join(types)
    except Exception as e:
        print(f"[package] {schema}.{name}: raster summary skipped ({type(e).__name__}: {e})", file=sys.stderr)
    errors = []
    for sql in (f"SELECT ST_AsTIFF(ST_Union({r})) FROM {t} WHERE {r} IS NOT NULL",
                f"SELECT ST_AsGDALRaster(ST_Union({r}), 'GTiff') FROM {t} WHERE {r} IS NOT NULL"):
        try:
            cur.execute(sql)
            blob = _bytes(cur.fetchone()[0])
            if blob:
                return {"raster": {"bytes": blob, "ext": ".tif", "info": info}}
        except Exception as e:
            errors.append(f"{type(e).__name__}: {e}")
    try:                                          # tiles that can't be merged: one GeoTIFF each
        cur.execute(f"SELECT ST_AsTIFF({r}) FROM {t} WHERE {r} IS NOT NULL LIMIT %s", (RASTER_MAX_TILES,))
        tiles = [_bytes(x[0]) for x in cur.fetchall() if x[0]]
        if tiles:
            return {"raster": {"tiles": tiles, "ext": ".tif", "info": info}}
    except Exception as e:
        errors.append(f"{type(e).__name__}: {e}")
    hint = ""
    if any("GDAL" in x or "driver" in x.lower() for x in errors):
        hint = (" The database does not allow GeoTIFF export: as a superuser run "
                "ALTER SYSTEM SET postgis.gdal_enabled_drivers = 'GTiff'; SELECT pg_reload_conf();")
    raise PackageError(f"could not export raster {schema}.{name} as GeoTIFF ({errors[-1] if errors else 'empty'}).{hint}")


PREVIEW_MAX_PX = int(os.environ.get("RASTER_PREVIEW_MAX_PX", "2048"))
PREVIEW_MAX_MB = float(os.environ.get("RASTER_PREVIEW_MAX_MB", "80"))


def raster_preview(table, max_px=None):
    """A light GeoTIFF of an image for the portal map (the browser draws it like ArcGIS Pro does):
    at most max_px pixels on its longest side, all bands, original pixel values.
    Raster file -> rasterio overview read (or the file itself when small enough);
    PostGIS raster -> tiles shrunk and merged in the database, in WGS 84 when possible."""
    import access_api as A
    max_px = max_px or PREVIEW_MAX_PX
    if is_agol_raster(table):
        return agol_raster(table, max_px)["bytes"]
    path = raster_file(table)
    if path:
        return _file_preview(path, max_px)
    fqn = table.get("fullyQualifiedName")
    if os.environ.get("PG_ENABLED", "1") == "0" or not A.is_postgres(fqn):
        raise PackageError("this image is not available to the map on this server yet")
    schema, name = A.schema_of(fqn), table["name"]
    conn = A.pg_connect(fqn)
    try:
        cur = conn.cursor()
        cur.execute("SET statement_timeout = 120000")
        for setting in ("SET postgis.gdal_enabled_drivers = 'GTiff'", "SET postgis.enable_outdb_rasters = true"):
            try:
                cur.execute(setting)
            except Exception:
                pass
        cur.execute("""SELECT column_name FROM information_schema.columns
                       WHERE table_schema=%s AND table_name=%s AND udt_name='raster'""", (schema, name))
        row = cur.fetchone()
        if not row:
            raise PackageError(f"{schema}.{name} has no raster column")
        r, t = f'"{row[0]}"', f'"{schema}"."{name}"'
        cur.execute(f"""SELECT ST_XMax(e) - ST_XMin(e), ST_YMax(e) - ST_YMin(e), sx, sy, tw
                        FROM (SELECT ST_Extent(ST_Envelope({r}))::geometry AS e, min(abs(ST_ScaleX({r}))) AS sx,
                                     min(abs(ST_ScaleY({r}))) AS sy, max(ST_Width({r})) AS tw
                              FROM {t} WHERE {r} IS NOT NULL) x""")
        w, h, sx, sy, tile = cur.fetchone()
        if not w or not sx:
            raise PackageError(f"{schema}.{name} is empty")
        full_w, full_h = w / sx, h / sy
        f = min(1.0, max_px / max(full_w, full_h))
        out_w, out_h = max(1, round(full_w * f)), max(1, round(full_h * f))
        merged = (f"ST_Union(ST_Resize({r}, {f}, {f}))" if f < 1 and (tile or 0) * f >= 8
                  else f"ST_Union({r})")
        sized = merged if f >= 1 or "ST_Resize" in merged else f"ST_Resize({merged}, {out_w}, {out_h})"
        tries = [f"ST_AsTIFF(ST_Transform({sized}, 4326))", f"ST_AsTIFF({sized})",
                 f"ST_AsGDALRaster({sized}, 'GTiff')"]
        errors = []
        for expr in tries:
            try:
                cur.execute(f"SELECT {expr} FROM {t} WHERE {r} IS NOT NULL")
                blob = _bytes(cur.fetchone()[0])
                if blob:
                    return blob
            except Exception as e:
                errors.append(f"{type(e).__name__}: {e}")
                try:
                    conn.rollback()
                except Exception:
                    pass
        raise PackageError(f"could not draw {schema}.{name} ({errors[-1] if errors else 'empty'})")
    finally:
        conn.close()


def _file_preview(path, max_px):
    try:
        import rasterio
        from rasterio.enums import Resampling
        from rasterio.io import MemoryFile
        with rasterio.open(path) as src:
            if src.crs is None:
                raise PackageError("the image has no coordinate system (it is not georeferenced)")
            f = min(1.0, max_px / max(src.width, src.height))
            small = os.path.getsize(path) <= PREVIEW_MAX_MB * 1024 * 1024
            web_crs = src.crs.to_epsg() in (4326, 3857)
            if f >= 1 and small and web_crs and os.path.splitext(path)[1].lower() in (".tif", ".tiff"):
                with open(path, "rb") as fh:            # already light enough: the file as it is
                    return fh.read()
            if not web_crs:                              # any projection: warp to WGS 84 for the map
                return _warp_preview(src, max_px)
            w, h = max(1, round(src.width * f)), max(1, round(src.height * f))
            arr = src.read(out_shape=(src.count, h, w), resampling=Resampling.nearest)
            prof = src.profile.copy()
            prof.update(driver="GTiff", width=w, height=h, compress="deflate", tiled=False,
                        transform=src.transform @ src.transform.scale(src.width / w, src.height / h))
            for k in ("blockxsize", "blockysize", "interleave"):
                prof.pop(k, None)
            with MemoryFile() as mem:
                with mem.open(**prof) as dst:
                    dst.write(arr)
                    for i in range(1, src.count + 1):
                        if src.descriptions[i - 1]:
                            dst.set_band_description(i, src.descriptions[i - 1])
                    if src.count == 1:                  # keep a land-cover style colour table
                        try:
                            dst.write_colormap(1, src.colormap(1))
                        except ValueError:
                            pass
                return mem.read()
    except ImportError:
        pass
    if os.path.splitext(path)[1].lower() not in (".tif", ".tiff"):
        raise PackageError("install rasterio on the server to show this image format on the map")
    if os.path.getsize(path) > PREVIEW_MAX_MB * 1024 * 1024:
        raise PackageError(f"the image is larger than {PREVIEW_MAX_MB:g} MB; install rasterio on the server "
                           "so the map gets a light copy")
    with open(path, "rb") as fh:
        return fh.read()


def _warp_preview(src, max_px):
    """The image reprojected to WGS 84 (EPSG:4326), at most max_px on its longest side, so the
    portal map can draw a raster whatever projection it was stored in."""
    import numpy as np
    from rasterio.enums import Resampling
    from rasterio.io import MemoryFile
    from rasterio.warp import calculate_default_transform, reproject
    transform, w, h = calculate_default_transform(src.crs, "EPSG:4326", src.width, src.height, *src.bounds)
    f = min(1.0, max_px / max(w, h))
    if f < 1:
        w, h = max(1, round(w * f)), max(1, round(h * f))
        transform, w, h = calculate_default_transform(src.crs, "EPSG:4326", src.width, src.height, *src.bounds,
                                                      dst_width=w, dst_height=h)
    # Outside the image must stay transparent. With the image's own no-data value that is easy;
    # without one, every value is real data, so the preview uses a slightly larger pixel type whose
    # no-data value cannot be a real pixel (GDAL would otherwise change real pixels equal to it).
    dtype, nodata = src.dtypes[0], src.nodata
    if nodata is None:
        dtype, nodata = {"uint8": ("uint16", 65535), "int8": ("int16", -32768), "uint16": ("uint32", 4294967295),
                         "int16": ("int32", -2147483648)}.get(dtype, ("float32", float("nan")))
    prof = dict(driver="GTiff", width=w, height=h, count=src.count, dtype=dtype, crs="EPSG:4326",
                transform=transform, nodata=nodata, compress="deflate")
    with MemoryFile() as mem:
        with mem.open(**prof) as dst:
            for i in range(1, src.count + 1):
                reproject(source=rasterio_band(src, i), destination=rasterio_band(dst, i), src_transform=src.transform,
                          src_crs=src.crs, dst_transform=transform, dst_crs="EPSG:4326", dst_nodata=nodata,
                          resampling=Resampling.nearest)
                if src.descriptions[i - 1]:
                    dst.set_band_description(i, src.descriptions[i - 1])
            if src.count == 1:
                try:
                    dst.write_colormap(1, src.colormap(1))
                except ValueError:
                    pass
        return mem.read()


def rasterio_band(ds, i):
    import rasterio
    return rasterio.band(ds, i)


def _read_export(A, name):
    path = A._export_dir() / f"{name}.geojson.gz"
    if not path.exists():
        raise PackageError(f"{name} has not been exported to this server yet (export_layers.py).")
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        feats = json.load(fh).get("features", [])[:MAX_ROWS]
    return _from_features(feats)


# ------------------------------------------------- images published on ArcGIS (GeoHub, DISA)
RASTER_EXPORT_MAX_PX = int(os.environ.get("RASTER_EXPORT_MAX_PX", "8000"))        # image services (pixel values)
RASTER_PICTURE_MAX_PX = int(os.environ.get("RASTER_PICTURE_MAX_PX", "4096"))      # map image layers (a drawing)
# Memory budget for one image download (uncompressed pixels x bands x bytes per value). The whole file
# is held in memory while the ZIP is made, and shared hosting stops a process that uses too much,
# which the browser only sees as "500 Internal Server Error".
RASTER_EXPORT_MAX_MB = float(os.environ.get("RASTER_EXPORT_MAX_MB", "120"))
_BYTES = {"U1": 1, "U2": 1, "U4": 1, "U8": 1, "S8": 1, "U16": 2, "S16": 2, "U32": 4, "S32": 4, "F32": 4, "F64": 8}


def ext_says_raster(ext):
    """The custom properties say this is an image: agolKind = raster (agol_ingest.py, Catalogue
    GeoHub) or agolGeometryType = Raster (older cataloguing, which did not set agolKind)."""
    for key in ("agolKind", "agolGeometryType"):
        v = (ext or {}).get(key)
        v = (v[0] if v else "") if isinstance(v, list) else v
        if str(v or "").strip("[]'\" ").lower() == "raster":
            return True
    # An ArcGIS image service (e.g. a satellite scene on GeoHub Enterprise) even when agolKind
    # was never filled in: its address ends in /ImageServer (or /ImageServer/<n>).
    url = (ext or {}).get("agolUrl")
    url = (url[0] if url else "") if isinstance(url, list) else url
    if re.search(r"/ImageServer(/\d+)?/?$", str(url or ""), re.I):
        return True
    return False


def is_agol_raster(table):
    """An image catalogued from ArcGIS: its custom properties say so, or (when they were never
    filled in) ArcGIS itself says the layer is an image (asked once, then remembered)."""
    ext = table.get("extension") or {}
    if not ext.get("agolItemId"):
        return False
    return ext_says_raster(ext) or _arcgis_says_raster(table)


_probe_cache = {}
PROBE_SECONDS = int(os.environ.get("ARCGIS_KIND_CACHE_SECONDS", "3600"))


def _arcgis_says_raster(table):
    """Ask ArcGIS what the layer is, with the same rule as the internal portal's map
    (map_routes.map_info): an image service (/ImageServer), an imagery item, a "Map Service"
    item that is not a feature service (a map image layer of a raster), or a raster layer.
    Any error (offline, no access) counts as "not an image"; the answer is remembered."""
    ext = table.get("extension") or {}
    first = lambda v: (v[0] if v else None) if isinstance(v, list) else v       # noqa: E731
    item_id, url = first(ext.get("agolItemId")), str(first(ext.get("agolUrl")) or "").rstrip("/")
    key = table.get("fullyQualifiedName") or item_id
    hit = _probe_cache.get(key)
    if hit and time.time() - hit[0] < PROBE_SECONDS:
        return hit[1]
    answer = False
    try:
        import requests
        import arcgis_sources
        src = arcgis_sources.for_table(table)
        tok = arcgis_sources.token(src)
        H = arcgis_sources.headers(src)

        def get(u):
            return requests.get(u, params={"f": "json", "token": tok}, headers=H, timeout=30).json() or {}

        item = get(f"{src.base}/sharing/rest/content/items/{item_id}") if item_id else {}
        itype = str(item.get("type") or "")
        url = (item.get("url") or url or "").rstrip("/")
        if re.search(r"/ImageServer(/\d+)?$", url, re.I) or re.search(r"image|imagery|raster|tiff", itype, re.I):
            answer = True
        elif itype == "Map Service" and not re.search(r"/FeatureServer", url, re.I):
            answer = True                                  # internal portal: a map image layer = an image
        elif url and not re.search(r"/FeatureServer", url, re.I):
            lurl = f"{url}/{arcgis_sources.layer_of(table)}" if re.search(r"/MapServer$", url, re.I) else url
            info = get(lurl)
            answer = bool(re.search(r"raster|mosaic|esriImageService",
                                    f"{info.get('type') or ''} {info.get('serviceDataType') or ''}", re.I))
    except Exception as e:                                 # noqa: BLE001
        print(f"[kind] could not ask ArcGIS about {key}: {e}", file=sys.stderr)
        return False                                       # not remembered: asked again next time
    _probe_cache[key] = (time.time(), answer)
    return answer


def _wgs84_box(item):
    e = item.get("extent")
    if isinstance(e, list) and len(e) == 2:
        (x0, y0), (x1, y1) = e
        return {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}
    return None


def agol_raster(table, max_px=None):
    """A GeoTIFF of an image published on ArcGIS, read with the server's account for that
    organisation (the token never leaves it). Tried in this order, like the internal portal's map:
      image service      exportImage: the original pixel values and bands, in its own projection
                         (also the image service published next to a map service, if there is one)
      map image layer    export: the image as drawn on ArcGIS (colours, not the pixel values)
    At most max_px (default RASTER_EXPORT_MAX_PX, and the service's own limit) on the longest side.
    When every way fails, the error says what each one answered."""
    import arcgis_sources
    ext = table.get("extension") or {}
    item_id = ext.get("agolItemId")
    item_id = item_id[0] if isinstance(item_id, list) else item_id
    src = arcgis_sources.for_table(table)
    try:
        tok = arcgis_sources.token(src)
    except arcgis_sources.SignInError as e:
        raise PackageError(str(e))
    H = arcgis_sources.headers(src)
    item = _agol_json(f"{src.base}/sharing/rest/content/items/{item_id}", tok, H, src, "item")
    url = (item.get("url") or "").rstrip("/")
    if not url:
        raise PackageError("the ArcGIS item has no image service behind it")
    if arcgis_sources.for_url(url) is not src:
        raise PackageError(f"the image is published on another server ({url.split('/')[2]}); it cannot be read from here")
    # .../MapServer/3 or .../ImageServer/0 -> the service itself (the layer number is kept for export)
    m = re.match(r"(?i)^(.*/(?:MapServer|ImageServer))(?:/(\d+))?$", url)
    service, lid = (m.group(1), m.group(2)) if m else (url, None)
    tries = []
    if service.lower().endswith("imageserver"):
        tries.append(("image", service))
    elif service.lower().endswith("mapserver"):
        tries.append(("image", service[:-len("MapServer")] + "ImageServer"))     # published as both?
        tries.append(("map", service))
    else:
        tries.append(("map", service))
    problems = []
    for mode, address in tries:
        try:
            return _agol_export(item, address, mode, lid, table, tok, H, src, max_px)
        except PackageError as e:
            problems.append(f"{'image service' if mode == 'image' else 'map image'} ({address.rsplit('/', 2)[-2]}): {e}")
    raise PackageError("; ".join(problems))


def _agol_json(url, tok, H, src, what, **params):
    """GET an ArcGIS address as JSON; an ArcGIS error becomes a sentence with its details."""
    import requests
    try:
        d = requests.get(url, params={"f": "json", "token": tok, **params}, headers=H, timeout=120).json()
    except requests.RequestException as ex:
        raise PackageError(f"{src.label} did not answer for the {what} ({type(ex).__name__})")
    except ValueError:
        raise PackageError(f"{src.label} did not answer with data for the {what}")
    if isinstance(d, dict) and d.get("error"):
        err = d["error"]
        detail = "; ".join(str(x) for x in (err.get("details") or []) if x)
        raise PackageError(f"{src.label}, {what}: {err.get('message') or 'error'}"
                           + (f" ({detail})" if detail else "") + (f" [code {err.get('code')}]" if err.get("code") else ""))
    return d if isinstance(d, dict) else {}


def _agol_export(item, url, mode, lid, table, tok, H, src, max_px):
    import arcgis_sources
    want = max_px or RASTER_EXPORT_MAX_PX
    if mode == "image":
        info = _agol_json(url, tok, H, src, "image service")
        if "bandCount" not in info and "pixelType" not in info and "extent" not in info:
            raise PackageError("not an image service")
        e, sr = info.get("extent") or {}, (info.get("extent") or {}).get("spatialReference") or {}
        if not e:
            raise PackageError("the image service has no extent")
        px, py = float(info.get("pixelSizeX") or 0), float(info.get("pixelSizeY") or 0)
        w = (e["xmax"] - e["xmin"]) / px if px else want
        h = (e["ymax"] - e["ymin"]) / py if py else want
        capw, caph = min(want, int(info.get("maxImageWidth") or want)), min(want, int(info.get("maxImageHeight") or want))
        how, op, extra = "image service: original pixel values", "exportImage", {
            # LZ77 (deflate) is lossless and makes the transfer several times smaller
            "interpolation": "RSP_NearestNeighbor", "format": "tiff", "compression": "LZ77"}
        bands = [{"band": b, "name": None, "pixelType": info.get("pixelType"), "noData": None}
                 for b in range(1, int(info.get("bandCount") or 1) + 1)]
        per_px = len(bands) * _BYTES.get(str(info.get("pixelType") or "U8").upper(), 4)
        side = int((RASTER_EXPORT_MAX_MB * 1048576 / per_px) ** 0.5)     # square budget, scaled below
        capw, caph = min(capw, side), min(caph, side)
    else:                                          # map image layer made of a raster
        want = min(want, RASTER_PICTURE_MAX_PX)     # a drawing: bigger only takes longer, adds no data
        lid = lid or arcgis_sources.layer_of(table)
        svc = _agol_json(url, tok, H, src, "map service")
        try:
            lyr = _agol_json(f"{url}/{lid}", tok, H, src, f"layer {lid}")
        except PackageError:
            lyr = {}                               # the service extent is enough to draw it
        e = lyr.get("extent") or svc.get("fullExtent") or svc.get("initialExtent") or {}
        if not e:
            raise PackageError("the map service has no extent")
        sr = e.get("spatialReference") or svc.get("spatialReference") or {}
        w, h = e["xmax"] - e["xmin"], e["ymax"] - e["ymin"]
        capw, caph = min(want, int(svc.get("maxImageWidth") or 4096)), min(want, int(svc.get("maxImageHeight") or 4096))
        how, op, extra = "map image: colours as drawn on ArcGIS, not the original pixel values", "export", {
            # PNG: compressed, 5-10x smaller than ArcGIS's uncompressed TIFF, so the transfer does not
            # break half-way; the portal writes the GeoTIFF (deflate) from it.
            "layers": f"show:{lid}", "format": "png32", "transparent": "true", "dpi": 96}
        bands = [{"band": b, "name": n, "pixelType": "U8", "noData": None}
                 for b, n in ((1, "red"), (2, "green"), (3, "blue"), (4, "alpha"))]
        side = min(capw, caph)                      # a drawing has no native cell size: fill the size limit
        w, h = (side, side * h / w) if w >= h else (side * w / h, side)
        capw = caph = side
    scale = max(w / capw, h / caph, 1.0)
    W, Hh = max(1, int(round(w / scale))), max(1, int(round(h / scale)))
    wkid = sr.get("latestWkid") or sr.get("wkid")
    params = {"bbox": f"{e['xmin']},{e['ymin']},{e['xmax']},{e['ymax']}", "bboxSR": wkid, "imageSR": wkid,
              "size": f"{W},{Hh}", "token": tok, **extra}
    blob, box, picture = _export_image(f"{url}/{op}", params, H, src, arcgis_sources)
    if box:                                       # the extent ArcGIS actually drew (it may adjust it)
        e = {**e, **box}
    if not _is_tiff(blob):
        # The server gave a PNG / JPEG (some ArcGIS Servers do not write TIFF for map images):
        # make the GeoTIFF here, from the picture and its exact extent and coordinate system.
        blob = geotiff_from_picture(blob, e, wkid)
        how += " (made into a GeoTIFF by the portal)"
    note = (f"Source: {how}." + (f" Reduced to {W} x {Hh} pixels (the full image is larger than the "
                                 f"{max(capw, caph)} px this download allows); ask the owner for the full file."
                                 if scale > 1.0 else ""))
    return {"bytes": blob, "ext": ".tif", "note": note,
            "info": {"srid": wkid, "bandCount": len(bands), "bands": bands, "source": how,
                     "pixelSize": [(e["xmax"] - e["xmin"]) / W, (e["ymax"] - e["ymin"]) / Hh], "size": [W, Hh],
                     "extentWGS84": _wgs84_box(item)}}


def _no_token(text):
    """Hide access tokens in error text (a requests error can quote the whole URL)."""
    return re.sub(r"(?i)(token=)[^&\s'\"]+", r"\1***", text or "")


TIFF_MAGIC = (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+")


def _is_tiff(blob):
    return bool(blob) and blob[:4] in TIFF_MAGIC


def _is_picture(blob):
    return bool(blob) and (blob[:8] == b"\x89PNG\r\n\x1a\n" or blob[:3] == b"\xff\xd8\xff")


def _fetch(url, params, H, attempts=3):
    """GET with retries: a large image can be cut off mid-way ("Connection broken: IncompleteRead")."""
    import time as _t
    import requests
    last = None
    for i in range(attempts):
        try:
            r = requests.get(url, params=params, headers=H, timeout=300)
            r.content                                   # read it all now, inside the retry
            want = (getattr(r, "headers", None) or {}).get("Content-Length")
            if want and want.isdigit() and int(want) != len(r.content):
                raise requests.exceptions.ChunkedEncodingError("incomplete body")
            return r
        except (requests.exceptions.ChunkedEncodingError, requests.ConnectionError, requests.Timeout) as ex:
            last = ex
            _t.sleep(2 * (i + 1))
    raise last


def _export_image(endpoint, params, H, src, arcgis_sources):
    """(bytes, extent or None, kind) from ArcGIS export / exportImage.
    First f=json: ArcGIS writes the file and answers with its address (href) and the extent it
    used; that is how ArcGIS clients ask, and it gives TIFF where f=image may not. Then f=image."""
    import requests
    errors = []
    try:
        d = _fetch(endpoint, {**params, "f": "json"}, H).json()
        if isinstance(d, dict) and d.get("error"):
            errors.append(d["error"].get("message") or "error")
        elif isinstance(d, dict) and d.get("href"):
            href = d["href"]
            if arcgis_sources.for_url(href) is not src and not href.startswith("/"):
                errors.append("the image was written on another server")
            else:
                if href.startswith("/"):
                    href = endpoint.split("/rest/")[0].rsplit("/", 1)[0] + href
                r = _fetch(href, None, H)
                ext = d.get("extent") or {}
                box = {k: ext[k] for k in ("xmin", "ymin", "xmax", "ymax") if k in ext} or None
                if r.status_code == 200 and (_is_tiff(r.content) or _is_picture(r.content)):
                    return r.content, box, "href"
                errors.append(f"output file HTTP {r.status_code}")
    except (requests.RequestException, ValueError) as ex:
        errors.append(type(ex).__name__)
    try:
        r = _fetch(endpoint, {**params, "f": "image"}, H)
    except requests.RequestException as ex:
        raise PackageError(f"{src.label} did not answer ({type(ex).__name__})")
    if r.status_code == 200 and (_is_tiff(r.content) or _is_picture(r.content)):
        return r.content, None, "image"
    try:
        errors.append(r.json().get("error", {}).get("message") or "")
    except ValueError:
        errors.append(f"HTTP {r.status_code}, {(getattr(r, 'headers', None) or {}).get('Content-Type', 'unknown type')}")
    raise PackageError(f"{src.label} did not return an image ({'; '.join(x for x in errors if x)})")


def geotiff_from_picture(blob, e, wkid):
    """A PNG / JPEG of a known extent -> GeoTIFF (RGBA, deflate) with GeoTIFF tags: pixel scale,
    tie point and the EPSG code (geographic or projected), so QGIS / ArcGIS place it exactly."""
    try:
        from PIL import Image, TiffImagePlugin
    except ImportError:
        raise PackageError("GeoHub sent a PNG for this image; turning it into a GeoTIFF needs Pillow on the "
                           "server (pip install Pillow in the app's virtual environment)")
    import io
    im = Image.open(io.BytesIO(blob)).convert("RGBA")
    w, h = im.size
    epsg = {102100: 3857, 102113: 3857}.get(int(wkid or 0), int(wkid or 0))
    geographic = 4000 <= epsg < 5000
    tags = TiffImagePlugin.ImageFileDirectory_v2()
    tags[33550] = ((e["xmax"] - e["xmin"]) / w, (e["ymax"] - e["ymin"]) / h, 0.0)    # ModelPixelScale
    tags.tagtype[33550] = 12
    tags[33922] = (0.0, 0.0, 0.0, float(e["xmin"]), float(e["ymax"]), 0.0)           # ModelTiepoint
    tags.tagtype[33922] = 12
    keys = [1, 1, 0, 3,
            1024, 0, 1, 2 if geographic else 1,           # GTModelType: geographic / projected
            1025, 0, 1, 1,                                 # GTRasterType: pixel is area
            2048 if geographic else 3072, 0, 1, epsg]      # GeographicType / ProjectedCSType
    tags[34735] = tuple(keys)                                                          # GeoKeyDirectory
    tags.tagtype[34735] = 3
    out = io.BytesIO()
    im.save(out, format="TIFF", tiffinfo=tags, compression="tiff_adobe_deflate")
    return out.getvalue()


def _read_agol(A, table):
    import requests
    import arcgis_sources
    try:
        src, token, url = arcgis_sources.open_layer(table)
    except (arcgis_sources.SignInError, LookupError) as e:
        raise PackageError(str(e))
    feats, offset = [], 0
    while len(feats) < MAX_ROWS:
        page = requests.get(f"{url}/query", timeout=120, headers=arcgis_sources.headers(src), params={
            "where": "1=1", "outFields": "*", "returnGeometry": "true", "outSR": 4326,
            "resultOffset": offset, "resultRecordCount": 2000, "f": "geojson", "token": token}).json()
        if page.get("error"):
            raise PackageError(f"{src.label}: {page['error'].get('message')}")
        batch = page.get("features") or []
        feats += batch
        offset += len(batch)
        if not batch or not (page.get("exceededTransferLimit") or page.get("properties", {}).get("exceededTransferLimit")):
            break
    return _from_features(feats[:MAX_ROWS])


def _from_features(feats):
    cols = []
    for f in feats[:500]:
        cols += [k for k in (f.get("properties") or {}) if k not in cols]
    rows = [[_plain((f.get("properties") or {}).get(c)) for c in cols] for f in feats]
    geoms = [f.get("geometry") for f in feats]
    return {"columns": cols, "rows": rows,
            "geometries": geoms if any(geoms) else None}


# ------------------------------------------------------------------ metadata
def _public_props(ext):
    import dataset_package
    return dataset_package.labelled_properties(ext)


def _public_meta(meta):
    """The metadata as written to metadata.json / metadata.txt / Excel: no internal keys."""
    return {k: v for k, v in meta.items() if not k.startswith("_")}


def metadata_text(meta):
    """metadata.txt: the metadata as plain text, every field under its display name."""
    rule = "-" * 60
    out = [meta["title"], "=" * min(max(len(meta["title"]), 20), 80), ""]
    for label, k in (("Description", "description"), ("Theme", "theme"), ("Data type", "dataType"),
                     ("Tags", "tags"), ("Owners", "owners"), ("Publisher", "publisher"),
                     ("Last updated", "lastUpdated"), ("Dataset page", "datasetUrl"), ("Data format", "dataFormat")):
        v = meta.get(k)
        if k == "theme" and "Theme" in (meta.get("properties") or {}):
            continue                                          # the Theme property says it
        if isinstance(v, list):
            v = ", ".join(map(str, v))
        if v:
            out.append(f"{label}: {v}")
    if meta.get("properties"):
        out += ["", "PROPERTIES", rule]
        for label, v in meta["properties"].items():
            v = str(v).strip()
            out.append(f"{label}:" + (f"\n{v}" if "\n" in v or len(v) > 70 else f" {v}"))
    if meta.get("columns"):
        out += ["", "COLUMNS", rule]
        for i, c in enumerate(meta["columns"], 1):
            out.append(f"{i}. {c['name']} ({c.get('type') or '-'})" + (f": {c['description']}" if c.get("description") else ""))
    if meta.get("access"):
        out += ["", "ACCESS", rule]
        for k, v in meta["access"].items():
            if v:
                out.append(f"{re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', k).capitalize()}: {v}")
    out += ["", "HOW TO CITE", rule, meta.get("citation") or ""]
    return "\n".join(out) + "\n"


def build_metadata(table, *, title, url, request=None):
    """Everything the catalogue knows about the dataset, plus how to cite it."""
    tags = [t.get("tagFQN", "") for t in table.get("tags") or []]
    now = _dt.date.today()
    updated = table.get("updatedAt")
    year = _dt.datetime.fromtimestamp(updated / 1000).year if updated else now.year
    data_type = next((t.split(".", 1)[1] for t in tags if t.startswith("DataType.")), None)
    label = {"Point": "Geospatial data set; point features", "Line": "Geospatial data set; line features",
             "Polygon": "Geospatial data set; polygon features", "Raster": "Raster data set"}.get(data_type, "Data set")
    service = table.get("service") or {}
    meta = {
        "title": title,
        "name": table.get("name"),
        "description": _strip_html(table.get("description")),
        "theme": next((t.split(".", 1)[1] for t in tags if t.startswith("Theme.")), "Other"),
        "dataType": data_type,
        "tier": next((t.split(".", 1)[1] for t in tags if t.startswith("Tier.")), None),
        "tags": [t for t in tags if not t.startswith(("Theme.", "Tier.", "DataType."))],
        "owners": [o.get("displayName") or o.get("name") for o in table.get("owners") or []],
        "lastUpdated": _dt.datetime.fromtimestamp(updated / 1000).isoformat(timespec="seconds") if updated else None,
        "columns": [{"name": c.get("name"), "type": c.get("dataTypeDisplay") or c.get("dataType"),
                     "description": _strip_html(c.get("description"))} for c in table.get("columns") or []],
        # only the public custom properties, under their display names (dataset_package.PUBLIC_TABLE_FIELDS)
        "properties": _public_props(table.get("extension")),
        "publisher": INSTITUTION,
        "portal": PORTAL,
        "datasetUrl": url,
        "citation": (f"{INSTITUTION}. ({year}). {title} [{label}]. {PORTAL}. "
                     f"Retrieved {now.strftime('%B')} {now.day}, {now.year}, from {url}"),
        "packagedAt": _dt.datetime.now().isoformat(timespec="seconds"),
    }
    meta["_fqn"] = table.get("fullyQualifiedName")        # for the API links in README only, never written out
    if request:
        meta["access"] = {
            "reference": request.get("group") or request.get("id"),
            "grantedTo": request.get("name"),
            "institution": request.get("organisation"),
            "validUntil": (_dt.datetime.fromtimestamp(request["expires"]).date().isoformat()
                           if request.get("expires") else None),
            "terms": "Cite the source. Do not redistribute without permission from the Rwanda Space Agency.",
        }
    return meta


# ------------------------------------------------------------------ Excel
def build_xlsx(data, meta):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "Data"
    head = Font(bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor="0B3C5D")
    ws.append(data["columns"])
    for c in ws[1]:
        c.font, c.fill = head, fill
    for r in data["rows"]:
        ws.append([v[:32000] if isinstance(v, str) else v for v in r])
    ws.freeze_panes = "A2"
    for i, col in enumerate(data["columns"], 1):
        ws.column_dimensions[get_column_letter(i)].width = min(max(len(str(col)) + 4, 12), 40)

    m = wb.create_sheet("Metadata")
    m.column_dimensions["A"].width = 22
    m.column_dimensions["B"].width = 90
    m.append(["Field", "Value"])
    for c in m[1]:
        c.font, c.fill = head, fill
    simple = {k: v for k, v in meta.items() if k not in ("columns", "properties", "access") and not k.startswith("_")}
    simple["rowCount"] = len(data["rows"])
    for k, v in simple.items():
        m.append([k, ", ".join(map(str, v)) if isinstance(v, list) else ("" if v is None else str(v))])
    for k, v in (meta.get("properties") or {}).items():          # display names, never internal keys
        m.append([k, str(v)])
    for k, v in (meta.get("access") or {}).items():
        m.append([f"access: {k}", "" if v is None else str(v)])
    m.append([])
    m.append(["Column", "Type", "Description"])
    for c in m[m.max_row]:
        c.font, c.fill = head, fill
    m.column_dimensions["C"].width = 70
    for c in meta.get("columns") or []:
        m.append([c["name"], c["type"], c["description"]])
    for row in m.iter_rows(min_col=2, max_col=3):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ zip (GeoJSON + Shapefile)
_KINDS = {"Point": "points", "MultiPoint": "multipoints", "LineString": "lines", "MultiLineString": "lines",
          "Polygon": "polygons", "MultiPolygon": "polygons"}


def _shp_fields(columns, rows):
    """Shapefile field names are at most 10 characters and must be unique."""
    names, fields = set(), []
    for i, col in enumerate(columns):
        base = re.sub(r"[^A-Za-z0-9_]", "_", str(col))[:10] or f"f{i}"
        name, n = base, 1
        while name.lower() in names:
            suffix = str(n)
            name, n = base[:10 - len(suffix)] + suffix, n + 1
        names.add(name.lower())
        values = [r[i] for r in rows if r[i] is not None]
        if values and all(isinstance(v, bool) for v in values):
            fields.append((name, "L", 1, 0))
        elif values and all(isinstance(v, int) and not isinstance(v, bool) for v in values):
            fields.append((name, "N", 18, 0))
        elif values and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values):
            fields.append((name, "F", 19, 8))
        else:
            fields.append((name, "C", 254, 0))
    return fields


def _write_shapefile(zf, base, columns, rows, geoms):
    import shapefile

    class _Geo:
        def __init__(self, g):
            self.__geo_interface__ = g

    groups, nulls, unsupported = {}, [], 0
    for row, g in zip(rows, geoms):
        kind = _KINDS.get((g or {}).get("type"))
        if kind:
            groups.setdefault(kind, []).append((row, g))
        elif not g:
            nulls.append((row, None))          # kept, as an empty shape, so rows match the GeoJSON
        else:
            unsupported += 1                   # e.g. GeometryCollection: GeoJSON only
    real = groups
    if not real:
        return []
    real[next(iter(real))] += nulls
    shape_types = {"points": shapefile.POINT, "multipoints": shapefile.MULTIPOINT,
                   "lines": shapefile.POLYLINE, "polygons": shapefile.POLYGON}
    fields = _shp_fields(columns, rows)
    written = []
    for kind, items in real.items():
        name = base if len(real) == 1 else f"{base}_{kind}"
        shp, shx, dbf = io.BytesIO(), io.BytesIO(), io.BytesIO()
        w = shapefile.Writer(shp=shp, shx=shx, dbf=dbf, shapeType=shape_types[kind], encoding="utf-8")
        for f in fields:
            w.field(*f)
        for row, g in items:
            if g is None:
                w.null()
            else:
                w.shape(_Geo(g))
            rec = []
            for (fname, ftype, size, _), v in zip(fields, row):
                if v is None:
                    rec.append(None)
                elif ftype == "C":
                    rec.append(str(v)[:254])
                else:
                    rec.append(v)
            w.record(*rec)
        w.close()
        zf.writestr(f"shapefile/{name}.shp", shp.getvalue())
        zf.writestr(f"shapefile/{name}.shx", shx.getvalue())
        zf.writestr(f"shapefile/{name}.dbf", dbf.getvalue())
        zf.writestr(f"shapefile/{name}.prj", WGS84_PRJ)
        zf.writestr(f"shapefile/{name}.cpg", "UTF-8")
        written.append(f"{name}.shp ({len(items)} {kind})")
    if nulls:
        written.append(f"{len(nulls)} feature(s) without geometry are kept as empty shapes")
    if unsupported:
        written.append(f"{unsupported} feature(s) with a geometry collection are in the GeoJSON only")
    return written


def _api_lines(meta, request):
    """README section: how to read the same data from code with the request's token."""
    if not request or not request.get("token"):
        return []
    api = os.environ.get("ACCESS_PUBLIC_URL", "http://localhost:8030").rstrip("/")
    fqn = meta.get("_fqn")
    tok = request["token"]
    until = (_dt.datetime.fromtimestamp(request["expires"]).strftime("%d %B %Y")
             if request.get("expires") else "further notice")
    lines = ["", "## API access", "",
             f"Your access token (valid until **{until}**; keep it private, every call is logged):", "",
             f"    {tok}", ""]
    if meta.get("dataFormat") == "GeoTIFF":
        lines += ["This dataset is an image (raster), so it comes as the GeoTIFF above. The token opens the "
                  "data API (rows as JSON or CSV) for the tables and map layers of this request.", ""]
    else:
        lines += ["| What | URL |", "|---|---|",
                  f"| Rows as JSON (page by page) | `{api}/data/{fqn}?token={tok}&page=1&limit=100` |",
                  f"| Whole table as CSV | `{api}/data/{fqn}/download.csv?token={tok}` |", "",
                  "In Python:", "", "```python", "import requests, pandas as pd",
                  f'r = requests.get("{api}/data/{fqn}",',
                  f'                 params={{"token": "{tok}", "page": 1, "limit": 1000}})',
                  'df = pd.DataFrame(r.json()["data"])', "```", ""]
    lines += ["The token stops working if the Rwanda Space Agency revokes this access or when it expires."]
    return lines


def _readme(meta, files, request=None, notice=None):
    """README.md: what is in the zip, the API token, how to cite, terms."""
    access = meta.get("access") or {}
    granted = access.get("grantedTo") or "-"
    if access.get("institution"):
        granted += f" ({access['institution']})"
    out = [f"# {meta['title']}", "",
           f"{INSTITUTION} - {PORTAL}  ",
           f"Reference **{access.get('reference') or '-'}** - granted to {granted}", ""]
    if meta.get("description"):
        out += [meta["description"], ""]
    if notice:
        out += ["## Data not included yet", "", *notice, ""]
    out += ["## Files", "", "| File | Contents |", "|---|---|",
            *[f"| `{f}` | {d} |" for f, d in files],
            "| `metadata.json` | catalogue metadata: description, owners, columns, tags, citation |",
            "| `metadata.txt` | the same metadata as plain text |",
            "| `README.md` | this file |"]
    if meta.get("dataFormat") == "GeoTIFF":
        r = meta.get("raster") or {}
        facts = [("Projection", f"EPSG:{r['srid']}" if r.get("srid") else None),
                 ("Bands", r.get("bandCount")), ("Pixel type", r.get("pixelType")),
                 ("Pixel size", " x ".join(str(x) for x in r["pixelSize"]) if r.get("pixelSize") else None),
                 ("Tiles in the database", r.get("tileCount"))]
        facts = [(k, v) for k, v in facts if v not in (None, "")]
        if facts:
            out += ["", "## Image", "", *[f"- **{k}:** {v}" for k, v in facts]]
        if r.get("bands"):
            out += ["", "| Band | Name | Pixel type | No data |", "|---|---|---|---|",
                    *[f"| {b['band']} | {b.get('name') or '-'} | {b.get('pixelType') or '-'} | "
                      f"{'-' if b.get('noData') is None else b['noData']} |" for b in r["bands"]]]
        if facts or r.get("bands"):
            out += ["", "Open the `.tif` in QGIS, ArcGIS Pro or with Python (`rasterio`, `rioxarray`)."]
    out += _api_lines(meta, request)
    out += ["", "## How to cite", "", meta["citation"], "",
            "## Terms", "",
            "Cite the source; do not redistribute without permission from the Rwanda Space Agency; "
            "use the data only for the purpose stated in your request.", ""]
    return "\n".join(out)


def build_zip(data, meta, request=None):
    """One zip per dataset: the data, metadata.json and README.md (with API access).
       table without geometry -> <name>.xlsx (Data + Metadata sheets)
       map layer              -> <name>.geojson + shapefile/
       raster / imagery       -> <name>.tif (GeoTIFF)"""
    base = safe_name(meta.get("name") or "dataset")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        if data.get("raster"):
            rs = data["raster"]
            ext = rs.get("ext") or ".tif"
            meta = dict(meta, dataFormat="GeoTIFF" if ext in (".tif", ".tiff") else ext.lstrip(".").upper(),
                        raster=rs.get("info") or {})
            if ext in (".tif", ".tiff"):
                meta["dataFormat"] = "GeoTIFF"
            if rs.get("path"):
                zf.write(rs["path"], f"{base}{ext}")
                files = [(f"{base}{ext}", "the image, as stored by the Rwanda Space Agency")]
            elif rs.get("bytes"):
                names = {b["band"]: b["name"] for b in (rs.get("info") or {}).get("bands") or [] if b.get("name")}
                zf.writestr(f"{base}{ext}", tiff_band_names(rs["bytes"], names))
                files = [(f"{base}{ext}", "the image as one GeoTIFF (all tiles merged, original projection)")]
            else:
                for i, t in enumerate(rs["tiles"], 1):
                    zf.writestr(f"tiles/{base}_{i:04d}.tif", t)
                files = [(f"tiles/{base}_0001.tif ...", f"the image as {len(rs['tiles'])} GeoTIFF tiles "
                          "(they could not be merged; in QGIS: Raster > Miscellaneous > Build Virtual Raster)")]
        else:
            cols, rows, geoms = data["columns"], data["rows"], data["geometries"]
            if geoms is not None:
                meta = dict(meta, dataFormat="GeoJSON + Shapefile", coordinateSystem="EPSG:4326 (WGS 84)",
                            featureCount=len(rows), geometryTypes=sorted({g["type"] for g in geoms if g}))
                fc = {"type": "FeatureCollection", "name": base,
                      "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
                      "features": [{"type": "Feature", "properties": dict(zip(cols, r)), "geometry": g}
                                   for r, g in zip(rows, geoms)]}
                zf.writestr(f"{base}.geojson", json.dumps(fc, ensure_ascii=False, default=str))
                try:
                    shp_note = _write_shapefile(zf, base, cols, rows, geoms)
                except Exception as e:                # GeoJSON is still delivered
                    print(f"[package] {base}: shapefile skipped ({type(e).__name__}: {e})", file=sys.stderr)
                    shp_note = ["not included this time (the layer could not be converted); use the GeoJSON"]
                files = [(f"{base}.geojson", f"all {len(rows)} features with their attributes (WGS 84, EPSG:4326)"),
                         ("shapefile/", "the same features as an ESRI Shapefile: " + "; ".join(shp_note)
                          + ". Field names are cut to 10 characters; full names are in the GeoJSON")]
            else:
                meta = dict(meta, dataFormat="Excel", rowCount=len(rows))
                zf.writestr(f"{base}.xlsx", build_xlsx(data, meta))
                files = [(f"{base}.xlsx", f"{len(rows)} rows: sheet *Data* (the rows) and sheet *Metadata*")]
        zf.writestr("metadata.json", json.dumps(_public_meta(meta), indent=2, ensure_ascii=False, default=str))
        zf.writestr("metadata.txt", metadata_text(meta))
        zf.writestr("README.md", _readme(meta, files, request))
    return buf.getvalue()


def build_unavailable(table, *, title, url, request=None, fqn=None):
    """When the data can't be read (source offline, layer not linked yet): a zip with the
    metadata, the API token and a note, so the download never ends on an error page."""
    if table:
        import access_api as A
        table = A.without_hidden(table)
    meta = build_metadata(table or {"name": (fqn or "dataset").split(".")[-1], "fullyQualifiedName": fqn},
                          title=title, url=url, request=request)
    meta["dataIncluded"] = False
    base = safe_name(meta.get("name") or "dataset")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("metadata.json", json.dumps(_public_meta(meta), indent=2, ensure_ascii=False, default=str))
        zf.writestr("metadata.txt", metadata_text(meta))
        zf.writestr("README.md", _readme(meta, [], request, notice=[
            "The data of this dataset could not be read from its source when this file was made. "
            "The Rwanda Space Agency team has been told. Download it again later from **My data access** "
            "on the portal; your access stays valid until the date in `metadata.json`."]))
    return f"{base}.zip", "application/zip", buf.getvalue()


# ------------------------------------------------------------------ entry point
def build(table, *, title, url, request=None):
    """Returns (filename, media_type, bytes): always a zip with the data, metadata.json and README.md."""
    data = read_dataset(table)
    # Sensitive columns (PII.Sensitive, ...) never go into a package: not in the rows, not in the metadata
    import access_api as A
    hide = A.hidden_columns(table)
    if hide:
        keep = [i for i, c in enumerate(data["columns"]) if c not in hide]
        data = dict(data, columns=[data["columns"][i] for i in keep],
                    rows=[[r[i] for i in keep] for r in data["rows"]])
        table = A.without_hidden(table)
    meta = build_metadata(table, title=title, url=url, request=request)
    base = safe_name(table.get("name") or "dataset")
    return f"{base}.zip", "application/zip", build_zip(data, meta, request)

"""Values, sizes and package errors.
Moved from data_package.py."""
import datetime as _dt
import decimal
import html
import json
import os
import re
import sys
from data_package import MAX_ROWS

# Defined further down data_package.py (or in a later section); data_package fills these in
# (see _wire there), so they are the same objects data_package itself uses.
LATE = ('_no_token', '_read_agol', '_read_export', 'agol_raster', 'is_agol_raster')
_no_token = None
_read_agol = None
_read_export = None
agol_raster = None
is_agol_raster = None

# The names this section defines; data_package re-exports them (data_package.<name> works).
__all__ = (
    'PackageError', '_plain', '_strip_html', 'safe_name', 'read_dataset', '_read_postgis', '_geo',
    'RASTER_EXT', 'RASTER_MAX_TILES', 'raster_file', 'tiff_band_names', '_bytes', '_read_raster',
    'PREVIEW_MAX_PX', 'PREVIEW_MAX_MB',
)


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

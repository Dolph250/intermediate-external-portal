"""Raster previews and reading exported files.
Moved from data_package.py."""
import gzip
import json
import os
from data_package import MAX_ROWS
from data_package_values import PREVIEW_MAX_MB, PREVIEW_MAX_PX, PackageError, _bytes, raster_file

# Defined further down data_package.py (or in a later section); data_package fills these in
# (see _wire there), so they are the same objects data_package itself uses.
LATE = ('_from_features', 'agol_raster', 'is_agol_raster')
_from_features = None
agol_raster = None
is_agol_raster = None

# The names this section defines; data_package re-exports them (data_package.<name> works).
__all__ = (
    'raster_preview', '_file_preview', '_warp_preview', 'rasterio_band', '_read_export',
)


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

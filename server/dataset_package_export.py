"""The ZIP, in a chosen format.
Moved from dataset_package.py."""
import io
import json
import zipfile
from dataset_package_values import attributes_csv
from dataset_package_formats import EXPORTS, _walk, column_profile, geometry_summary
from dataset_package_metadata import metadata, metadata_text, readme
from dataset_package_convert import (
    _Flat,
    _cell_value,
    _csv_text,
    _features_table,
    _vector_csv,
    to_gpkg,
    to_kml,
    to_xlsx,
)

LATE = ()

# The names this section defines; dataset_package re-exports them (dataset_package.<name> works).
__all__ = (
    'build_export', '_bbox_of',
)


# ------------------------------------------------------------------ the ZIP, in a chosen format
def build_export(table, fmt, *, features=None, cols=None, rows=None, raster=None, total=None, req=None,
                 note=None, max_rows=None):
    """Returns (zip bytes, file name, record count) with the data in format `fmt` (a key of EXPORTS).
    Give features (map layers), cols + rows (tables) or raster (from data_package.read_dataset)."""
    if fmt not in EXPORTS:
        raise ValueError(f"unknown format {fmt}")
    req = req or {}
    name = table.get("name") or (table.get("fullyQualifiedName") or "dataset").split(".")[-1]
    title = table.get("displayName") or name
    ext = EXPORTS[fmt]["ext"]
    data = {}                                  # file name in the ZIP -> bytes
    files = {}                                 # file name -> what it holds (README / metadata)
    geometry = profile = raster_info = geometry_in = None

    if fmt == "geotiff":
        if not raster:
            raise ValueError("this dataset is not an image")
        import data_package
        raster_info = raster.get("info") or None
        src_ext = raster.get("ext") or ".tif"
        if raster.get("path"):
            with open(raster["path"], "rb") as fh:
                data[f"{name}{src_ext}"] = fh.read()
            files[f"{name}{src_ext}"] = "the image, as stored by the Rwanda Space Agency"
        elif raster.get("bytes"):
            names = {b["band"]: b["name"] for b in (raster_info or {}).get("bands") or [] if b.get("name")}
            data[f"{name}.tif"] = data_package.tiff_band_names(raster["bytes"], names)
            files[f"{name}.tif"] = "the image as one GeoTIFF (all tiles merged, original projection)"
        else:
            for i, t in enumerate(raster.get("tiles") or [], 1):
                data[f"tiles/{name}_{i:04d}.tif"] = t
            files[f"tiles/{name}_0001.tif ..."] = (f"the image as {len(raster.get('tiles') or [])} GeoTIFF tiles "
                                                   "(merge them in QGIS: Raster > Miscellaneous > Build Virtual Raster; "
                                                   "in ArcGIS Pro: Mosaic To New Raster)")
        records = 1 if not raster.get("tiles") else len(raster["tiles"])
        total = records
        if raster_info and raster_info.get("extentWGS84"):
            geometry = {"crs": f"EPSG:{raster_info.get('srid')}" if raster_info.get("srid") else "see the GeoTIFF",
                        "geometryTypes": {"Raster": 1}, "boundingBox": _bbox_of(raster_info["extentWGS84"])}
    elif features is not None:
        feats = [{"type": "Feature", "geometry": f.get("geometry"), "properties": f.get("properties") or {}}
                 for f in features if f.get("geometry")]
        records, geometry = len(feats), geometry_summary(feats)
        fc, fr, _ = _features_table(feats)
        profile = column_profile(fc, fr)
        if fmt == "geojson":
            data[f"{name}.geojson"] = json.dumps({"type": "FeatureCollection", "name": name, "features": feats},
                                                 default=str, ensure_ascii=False).encode("utf-8")
        elif fmt == "shapefile":
            import data_package
            try:
                import shapefile  # noqa: F401
            except ImportError:
                raise RuntimeError("Shapefile export needs pyshp on the server (pip install pyshp).")
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as tmp:
                written = data_package._write_shapefile(_Flat(tmp), name, fc, [[_cell_value(v) for v in r] for r in fr],
                                                        [f["geometry"] for f in feats])
            with zipfile.ZipFile(io.BytesIO(buf.getvalue())) as tmp:
                for n in tmp.namelist():
                    data[n] = tmp.read(n)
            for n in data:
                if n.endswith(".shp"):
                    files[n] = "the features (with .shx index, .dbf attributes, .prj WGS 84, .cpg UTF-8)"
            if written:
                note = ((note + " ") if note else "") + "Shapefile: " + "; ".join(written) + "."
        elif fmt == "gpkg":
            data[f"{name}.gpkg"] = to_gpkg(feats, name, title, table.get("description") or "")
        elif fmt == "kml":
            doc = to_kml(feats, name, title).encode("utf-8")
            kmz = io.BytesIO()
            with zipfile.ZipFile(kmz, "w", zipfile.ZIP_DEFLATED) as k:
                k.writestr("doc.kml", doc)                     # Google Earth looks for doc.kml
            data[f"{name}.kml"] = doc
            data[f"{name}.kmz"] = kmz.getvalue()
            files[f"{name}.kml"] = "the features as KML (WGS 84)"
            files[f"{name}.kmz"] = "the same KML, zipped (KMZ)"
        elif fmt in ("csv", "xlsx"):
            head, out = _vector_csv(feats)
            geometry_in = "as WKT text in the geometry_wkt column" + (
                " (and longitude / latitude)" if "longitude" in head else "")
            if fmt == "csv":
                data[f"{name}.csv"] = _csv_text(head, out).encode("utf-8")
            else:
                data["__xlsx__"] = (head, out)
        elif fmt == "json":
            data[f"{name}.json"] = json.dumps([f["properties"] for f in feats], default=str,
                                              ensure_ascii=False, indent=1).encode("utf-8")
        else:
            raise ValueError(f"{EXPORTS[fmt]['label']} is not available for map layers")
    else:
        cols, rows = cols or [], rows or []
        records, profile = len(rows), column_profile(cols, rows)
        if fmt == "csv":
            data[f"{name}.csv"] = _csv_text(cols, rows).encode("utf-8")
        elif fmt == "json":
            data[f"{name}.json"] = json.dumps([dict(zip(cols, [_cell_value(v) for v in r])) for r in rows],
                                              default=str, ensure_ascii=False, indent=1).encode("utf-8")
        elif fmt == "xlsx":
            data["__xlsx__"] = (cols, rows)
        else:
            raise ValueError(f"{EXPORTS[fmt]['label']} needs geometry, and this dataset is a plain table")

    if not files:
        files = {f"{name}.{ext}": "the data"}
    meta = metadata(table, fmt, name, records, total if total is not None else records, req, note,
                    geometry, profile, max_rows, files=files, geometry_in=geometry_in, raster=raster_info)
    if "__xlsx__" in data:
        data[f"{name}.xlsx"] = to_xlsx(*data.pop("__xlsx__"), meta)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for n, b in data.items():
            z.writestr(n, b)
        z.writestr(f"{name}_metadata.json", json.dumps(meta, indent=2, default=str, ensure_ascii=False).encode("utf-8"))
        z.writestr(f"{name}_metadata.txt", metadata_text(meta).encode("utf-8"))
        z.writestr(f"{name}_attributes.csv", attributes_csv(meta))
        z.writestr("README.md", readme(meta).encode("utf-8"))
    return out.getvalue(), f"{name}_{fmt}.zip", records


def _bbox_of(g):
    box = [180.0, 90.0, -180.0, -90.0]
    _walk((g or {}).get("coordinates"), box)
    return {"west": round(box[0], 6), "south": round(box[1], 6), "east": round(box[2], 6), "north": round(box[3], 6)}

"""Converters (vector): GeoJSON, Shapefile, KML, GeoPackage.
Moved from dataset_package.py."""
import csv
import io
import json
import os
import re
import sqlite3
import struct
import tempfile
from xml.sax.saxutils import escape as _xml
from dataset_package_formats import _plain, _walk

LATE = ()

# The names this section defines; dataset_package re-exports them (dataset_package.<name> works).
__all__ = (
    '_ring', 'to_wkt', '_features_table', '_cell_value', '_csv_text', '_vector_csv', '_kml_coords',
    '_kml_geom', 'to_kml', '_WKB', '_GPKG_KIND', '_MULTI', '_wkb', '_gpkg_blob', '_sql_name', 'to_gpkg',
    'to_xlsx', '_Flat',
)


# ------------------------------------------------------------------ converters (vector)
def _ring(coords):
    return ", ".join(f"{p[0]} {p[1]}" for p in coords)


def to_wkt(g):
    """GeoJSON geometry -> WKT (what QGIS, PostGIS, shapely and ArcGIS read)."""
    if not g:
        return ""
    t, c = g.get("type"), g.get("coordinates")
    if t == "Point":
        return f"POINT ({c[0]} {c[1]})"
    if t == "MultiPoint":
        return "MULTIPOINT (" + ", ".join(f"({p[0]} {p[1]})" for p in c) + ")"
    if t == "LineString":
        return f"LINESTRING ({_ring(c)})"
    if t == "MultiLineString":
        return "MULTILINESTRING (" + ", ".join(f"({_ring(l)})" for l in c) + ")"
    if t == "Polygon":
        return "POLYGON (" + ", ".join(f"({_ring(r)})" for r in c) + ")"
    if t == "MultiPolygon":
        return "MULTIPOLYGON (" + ", ".join("(" + ", ".join(f"({_ring(r)})" for r in p) + ")" for p in c) + ")"
    if t == "GeometryCollection":
        return "GEOMETRYCOLLECTION (" + ", ".join(to_wkt(x) for x in g.get("geometries") or []) + ")"
    return ""


def _features_table(features):
    """features -> (columns, rows, geometries) with the attribute order of the first features."""
    cols = []
    for f in features[:500]:
        cols += [k for k in (f.get("properties") or {}) if k not in cols]
    rows = [[(f.get("properties") or {}).get(k) for k in cols] for f in features]
    return cols, rows, [f.get("geometry") for f in features]


def _cell_value(v):
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False, default=str)
    return str(v)


def _csv_text(cols, rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    w.writerows([[_cell_value(v) for v in r] for r in rows])
    return "﻿" + buf.getvalue()                       # BOM so Excel reads accents


def _vector_csv(features):
    """Attributes + longitude/latitude (points) + geometry_wkt."""
    cols, rows, geoms = _features_table(features)
    points = geoms and all((g or {}).get("type") == "Point" for g in geoms if g)
    head = cols + (["longitude", "latitude"] if points else []) + ["geometry_wkt"]
    out = []
    for r, g in zip(rows, geoms):
        extra = ([g["coordinates"][0], g["coordinates"][1]] if g else [None, None]) if points else []
        out.append(r + extra + [to_wkt(g)])
    return head, out


def _kml_coords(c):
    return " ".join(f"{p[0]},{p[1]}" + (f",{p[2]}" if len(p) > 2 else "") for p in c)


def _kml_geom(g):
    t, c = g.get("type"), g.get("coordinates")
    if t == "Point":
        return f"<Point><coordinates>{_kml_coords([c])}</coordinates></Point>"
    if t == "LineString":
        return f"<LineString><tessellate>1</tessellate><coordinates>{_kml_coords(c)}</coordinates></LineString>"
    if t == "Polygon":
        rings = [f"<outerBoundaryIs><LinearRing><coordinates>{_kml_coords(c[0])}</coordinates></LinearRing></outerBoundaryIs>"]
        rings += [f"<innerBoundaryIs><LinearRing><coordinates>{_kml_coords(r)}</coordinates></LinearRing></innerBoundaryIs>"
                  for r in c[1:]]
        return "<Polygon>" + "".join(rings) + "</Polygon>"
    parts = {"MultiPoint": "Point", "MultiLineString": "LineString", "MultiPolygon": "Polygon"}
    if t in parts:
        return "<MultiGeometry>" + "".join(_kml_geom({"type": parts[t], "coordinates": x}) for x in c) + "</MultiGeometry>"
    if t == "GeometryCollection":
        return "<MultiGeometry>" + "".join(_kml_geom(x) for x in g.get("geometries") or []) + "</MultiGeometry>"
    return ""


def to_kml(features, name, title=None):
    cols, rows, geoms = _features_table(features)
    label = next((c for c in cols if c.lower() in ("name", "title", "label", "nom", "izina")), None)
    out = ['<?xml version="1.0" encoding="UTF-8"?>', '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>',
           f"<name>{_xml(title or name)}</name>",
           '<Style id="f"><LineStyle><color>ff0ec2ff</color><width>2</width></LineStyle>'
           '<PolyStyle><color>59d79d00</color></PolyStyle>'
           '<IconStyle><color>ffd79d00</color><scale>0.8</scale></IconStyle></Style>']
    for i, (r, g) in enumerate(zip(rows, geoms), 1):
        if not g:
            continue
        props = dict(zip(cols, r))
        nm = props.get(label) if label else None
        data = "".join(f'<Data name="{_xml(str(k))}"><value>{_xml(str(_cell_value(v)))}</value></Data>'
                       for k, v in props.items() if v is not None)
        out.append(f"<Placemark><name>{_xml(str(nm if nm is not None else i))}</name><styleUrl>#f</styleUrl>"
                   f"<ExtendedData>{data}</ExtendedData>{_kml_geom(g)}</Placemark>")
    out.append("</Document></kml>")
    return "\n".join(out)


# ---- GeoPackage (pure Python: SQLite + GeoPackage binary geometry)
_WKB = {"Point": 1, "LineString": 2, "Polygon": 3, "MultiPoint": 4, "MultiLineString": 5,
        "MultiPolygon": 6, "GeometryCollection": 7}
_GPKG_KIND = {"Point": "points", "MultiPoint": "points", "LineString": "lines", "MultiLineString": "lines",
              "Polygon": "polygons", "MultiPolygon": "polygons"}
_MULTI = {"Point": "MultiPoint", "LineString": "MultiLineString", "Polygon": "MultiPolygon"}


def _wkb(g):
    t, c = g["type"], g.get("coordinates")
    head = struct.pack("<BI", 1, _WKB[t])
    pt = lambda p: struct.pack("<dd", float(p[0]), float(p[1]))
    pts = lambda ps: struct.pack("<I", len(ps)) + b"".join(pt(p) for p in ps)
    if t == "Point":
        return head + pt(c)
    if t == "LineString":
        return head + pts(c)
    if t == "Polygon":
        return head + struct.pack("<I", len(c)) + b"".join(pts(r) for r in c)
    if t in ("MultiPoint", "MultiLineString", "MultiPolygon"):
        part = {"MultiPoint": "Point", "MultiLineString": "LineString", "MultiPolygon": "Polygon"}[t]
        return head + struct.pack("<I", len(c)) + b"".join(_wkb({"type": part, "coordinates": x}) for x in c)
    geoms = g.get("geometries") or []
    return head + struct.pack("<I", len(geoms)) + b"".join(_wkb(x) for x in geoms)


def _gpkg_blob(g):
    box = [float("inf"), float("inf"), float("-inf"), float("-inf")]
    _walk(g.get("coordinates") if g.get("type") != "GeometryCollection" else
          [x.get("coordinates") for x in g.get("geometries") or []], box)
    # magic, version 0, flags: little endian (bit 0) + envelope [minx, maxx, miny, maxy] (bits 1-3 = 1)
    return b"GP" + bytes([0, 0b00000011]) + struct.pack("<i", 4326) + \
        struct.pack("<dddd", box[0], box[2], box[1], box[3]) + _wkb(g)


def _sql_name(name, used):
    base = re.sub(r"[^A-Za-z0-9_]", "_", str(name)) or "field"
    if base[0].isdigit():
        base = "f_" + base
    out, n = base, 2
    while out.lower() in used:
        out, n = f"{base}_{n}", n + 1
    used.add(out.lower())
    return out


def to_gpkg(features, name, title=None, description=""):
    """An OGC GeoPackage 1.2 file (bytes) in EPSG:4326. One table per geometry kind (points,
    lines, polygons); single and multi parts of one kind are stored as multi, so ArcGIS Pro
    sees one geometry type per layer."""
    cols, rows, geoms = _features_table(features)
    groups = {}
    for r, g in zip(rows, geoms):
        kind = _GPKG_KIND.get((g or {}).get("type"))
        if kind:
            groups.setdefault(kind, []).append((r, g))
    if not groups:
        raise ValueError("no point, line or polygon features to write")
    fd, path = tempfile.mkstemp(suffix=".gpkg")
    os.close(fd)
    try:
        con = sqlite3.connect(path)
        cur = con.cursor()
        cur.execute("PRAGMA application_id = 1196444487")      # 'GPKG'
        cur.execute("PRAGMA user_version = 10200")
        cur.executescript("""
            CREATE TABLE gpkg_spatial_ref_sys (srs_name TEXT NOT NULL, srs_id INTEGER PRIMARY KEY,
                organization TEXT NOT NULL, organization_coordsys_id INTEGER NOT NULL,
                definition TEXT NOT NULL, description TEXT);
            CREATE TABLE gpkg_contents (table_name TEXT NOT NULL PRIMARY KEY, data_type TEXT NOT NULL,
                identifier TEXT UNIQUE, description TEXT DEFAULT '',
                last_change DATETIME NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
                min_x DOUBLE, min_y DOUBLE, max_x DOUBLE, max_y DOUBLE, srs_id INTEGER,
                CONSTRAINT fk_gc_r_srs_id FOREIGN KEY (srs_id) REFERENCES gpkg_spatial_ref_sys(srs_id));
            CREATE TABLE gpkg_geometry_columns (table_name TEXT NOT NULL, column_name TEXT NOT NULL,
                geometry_type_name TEXT NOT NULL, srs_id INTEGER NOT NULL, z TINYINT NOT NULL, m TINYINT NOT NULL,
                CONSTRAINT pk_geom_cols PRIMARY KEY (table_name, column_name));
        """)
        cur.executemany("INSERT INTO gpkg_spatial_ref_sys VALUES (?,?,?,?,?,?)", [
            ("Undefined cartesian SRS", -1, "NONE", -1, "undefined", "undefined cartesian coordinate reference system"),
            ("Undefined geographic SRS", 0, "NONE", 0, "undefined", "undefined geographic coordinate reference system"),
            ("WGS 84 geodetic", 4326, "EPSG", 4326,
             'GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563,AUTHORITY["EPSG","7030"]],'
             'AUTHORITY["EPSG","6326"]],PRIMEM["Greenwich",0,AUTHORITY["EPSG","8901"]],UNIT["degree",0.0174532925199433,'
             'AUTHORITY["EPSG","9122"]],AUTHORITY["EPSG","4326"]]', "longitude/latitude coordinates in decimal degrees")])
        # column types from the values
        types = []
        for i in range(len(cols)):
            vals = [r[i] for r in rows if r[i] is not None]
            if vals and all(isinstance(v, bool) for v in vals):
                types.append("BOOLEAN")
            elif vals and all(isinstance(v, int) and not isinstance(v, bool) for v in vals):
                types.append("INTEGER")
            elif vals and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals):
                types.append("REAL")
            else:
                types.append("TEXT")
        used = {"fid", "geom"}
        names = [_sql_name(c, used) for c in cols]
        base = _sql_name(name, set())
        for kind, items in groups.items():
            table = base if len(groups) == 1 else f"{base}_{kind}"
            gtypes = {g["type"] for _, g in items}
            single = next(iter(gtypes)) if len(gtypes) == 1 else None
            gtype = (single or _MULTI.get(next(t for t in gtypes if t in _MULTI))).upper()
            colsql = "".join(f', "{n}" {t}' for n, t in zip(names, types))
            cur.execute(f'CREATE TABLE "{table}" (fid INTEGER PRIMARY KEY AUTOINCREMENT, geom {gtype}{colsql})')
            box = [float("inf"), float("inf"), float("-inf"), float("-inf")]
            batch = []
            for r, g in items:
                if not single and g["type"] in _MULTI:          # promote to multi so the layer has one type
                    g = {"type": _MULTI[g["type"]], "coordinates": [g["coordinates"]]}
                _walk(g["coordinates"], box)
                batch.append([_gpkg_blob(g)] + [
                    (int(v) if t == "BOOLEAN" and v is not None else
                     v if v is None or t in ("INTEGER", "REAL") else str(_cell_value(v))) for v, t in zip(r, types)])
            marks = ", ".join("?" * (len(names) + 1))
            quoted = "".join(f', "{n}"' for n in names)
            cur.executemany(f'INSERT INTO "{table}" (geom{quoted}) VALUES ({marks})', batch)
            cur.execute("INSERT INTO gpkg_contents (table_name, data_type, identifier, description, "
                        "min_x, min_y, max_x, max_y, srs_id) VALUES (?, 'features', ?, ?, ?, ?, ?, ?, 4326)",
                        (table, (title or name) + ("" if len(groups) == 1 else f" ({kind})"),
                         (description or "")[:2000], *box))
            cur.execute("INSERT INTO gpkg_geometry_columns VALUES (?, 'geom', ?, 4326, 0, 0)", (table, gtype))
        con.commit()
        con.close()
        with open(path, "rb") as fh:
            return fh.read()
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def to_xlsx(cols, rows, meta):
    """Excel workbook: sheet Data (the rows) and sheet Metadata (key facts + data dictionary)."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    ws = wb.active
    ws.title = "Data"
    head, fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="0B3C5D")
    ws.append([str(c) for c in cols])
    for c in ws[1]:
        c.font, c.fill = head, fill
    clean = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
    for r in rows:
        ws.append([clean.sub("", v)[:32000] if isinstance(v, str) else _cell_value(v) for v in r])
    ws.freeze_panes = "A2"
    for i, col in enumerate(cols, 1):
        ws.column_dimensions[get_column_letter(i)].width = min(max(len(str(col)) + 4, 12), 40)
    m = wb.create_sheet("Metadata")
    m.column_dimensions["A"].width, m.column_dimensions["B"].width, m.column_dimensions["C"].width = 24, 40, 70
    m.append(["Field", "Value"])
    for c in m[1]:
        c.font, c.fill = head, fill
    for k, label in (("title", "Title"), ("description", "Description"), ("theme", "Theme"), ("tags", "Tags"),
                     ("owners", "Owners"), ("publisher", "Publisher"), ("lastUpdated", "Last updated"),
                     ("landingPage", "Landing page")):
        m.append([label, _plain(meta.get(k))])
    for label, v in (meta.get("properties") or {}).items():      # custom properties, by display name
        m.append([label, _plain(v)])
    for k, v in (meta.get("distribution") or {}).items():
        m.append([f"distribution: {k}", _plain(v)])
    m.append([])
    m.append(["Column", "Type", "Description"])
    for c in m[m.max_row]:
        c.font, c.fill = head, fill
    for c in meta.get("columns") or []:
        m.append([c["name"], _plain(c.get("type")), _plain(c.get("description"))])
    for row in m.iter_rows(min_col=2, max_col=3):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class _Flat:
    """Lets data_package._write_shapefile write its files at the root of our ZIP."""
    def __init__(self, zf):
        self.zf = zf

    def writestr(self, name, data):
        self.zf.writestr(name.split("/", 1)[-1], data)

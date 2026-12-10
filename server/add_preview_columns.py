#!/usr/bin/env python3
"""
add_preview_columns.py - updates the Preview of the public portal in an existing public_api.py,
WITHOUT replacing the file. Only GET /datasets/{fqn}/sample changes:

  - a dataset with more than 30 rows: its first 10 rows
  - a dataset with 30 rows or fewer: its first 5 rows (or all of them when it has fewer)
  - every attribute column; geometry columns are left out (they are on the Visualize tab)
  - rows and row count are read from the dataset itself (PostGIS, exported layer or ArcGIS,
    through access_api.py as the downloads are); the catalogue's stored sample is the fallback

Run it in the folder that holds public_api.py (on the server: geohub_test):
    python3 add_preview_columns.py
A backup is saved first (public_api.py.bak-<date-time>). Then restart the Python app.
Settings (optional, ~/.geohub.env):
    PUBLIC_PREVIEW_BIG_ROWS=30  PUBLIC_PREVIEW_ROWS_BIG=10  PUBLIC_PREVIEW_ROWS_SMALL=5
"""
import rwanda_time  # noqa: F401  (first: every time below is Rwanda time)
import re
import shutil
import sys
import time
from pathlib import Path

TARGET = Path(sys.argv[1] if len(sys.argv) > 1 else "public_api.py")
START = "# ==== preview columns (added by add_preview_columns.py) ===="
END = "# ==== end of preview columns ===="

BLOCK = r'''# ==== preview columns (added by add_preview_columns.py) ====
PREVIEW_BIG_ROWS = int(os.environ.get("PUBLIC_PREVIEW_BIG_ROWS", "30"))     # more rows than this = big
PREVIEW_ROWS_BIG = int(os.environ.get("PUBLIC_PREVIEW_ROWS_BIG", "10"))
PREVIEW_ROWS_SMALL = int(os.environ.get("PUBLIC_PREVIEW_ROWS_SMALL", "5"))
PREVIEW_GEOM_TYPES = {"GEOMETRY", "GEOGRAPHY", "POINT", "MULTIPOINT", "LINESTRING", "MULTILINESTRING",
                      "POLYGON", "MULTIPOLYGON"}
PREVIEW_GEOM_NAMES = {"geom", "geometry", "the_geom", "shape", "wkb_geometry", "geog"}


def _cell(v):
    """JSON-safe preview value: numbers, text and booleans as they are, the rest as text."""
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, (bytes, bytearray, memoryview)):
        return f"<{len(bytes(v))} bytes>"
    return str(v)


@app.get("/datasets/{fqn}/sample")
def sample(fqn: str):
    """Rows for the Preview tab, read from the dataset itself, with every attribute column.

    A big dataset (more than 30 rows) shows its first 10 rows; a smaller one its first 5
    (or all of them when it has fewer). The rows and the row count come from the data
    (PostGIS, exported layer or ArcGIS, through access_api as the downloads do). If the data
    cannot be read, the catalogue's stored sample (OpenMetadata sampleData) is used instead,
    with the profiler's row count when there is one. Geometry columns are left out of the
    table (they are on the Visualize tab)."""
    row = find(fqn)
    if row["restricted"]:
        raise HTTPException(403, "Sample rows are not shown for restricted datasets.")
    path = f"tables/name/{requests.utils.quote(row['fqn'], safe='')}"
    try:
        t = _om(path, {"fields": "columns,sampleData,profile"})
    except Exception:                                     # noqa: BLE001 - older servers: no profile field
        t = _om(path, {"fields": "columns,sampleData"})
    attrs = [c["name"] for c in t.get("columns") or []
             if (c.get("dataType") or "").upper() not in PREVIEW_GEOM_TYPES and c["name"].lower() not in PREVIEW_GEOM_NAMES]

    def rows_for(total):
        return PREVIEW_ROWS_BIG if (total or 0) > PREVIEW_BIG_ROWS else PREVIEW_ROWS_SMALL

    def pack(cols, rows, source, total):
        want = rows_for(total)
        keep = [i for i, c in enumerate(cols) if str(c).lower() not in PREVIEW_GEOM_NAMES]
        names = [cols[i] for i in keep]
        order = ([c for c in attrs if c in names] + [c for c in names if c not in attrs]) if attrs else names
        idx = [keep[names.index(c)] for c in order]
        out = [[_cell(r[i]) if i < len(r) else None for i in idx] for r in rows[:want]]
        return {"columns": order or attrs, "rows": out, "rowsShown": len(out), "rowsWanted": want,
                "totalRows": total, "big": (total or 0) > PREVIEW_BIG_ROWS,
                "totalColumns": max(len(attrs), len(order)),
                "hiddenColumns": [c for c in attrs if c not in order] if order else [], "source": source}

    try:                                                  # the data itself, with its row count
        cols, rows, total = access.fetch(row["fqn"], PREVIEW_ROWS_BIG, 0)
        if rows or total == 0:
            return pack(cols, rows, "dataset", total)
    except Exception:                                     # noqa: BLE001 - preview must not break the page
        pass
    sd = t.get("sampleData") or {}
    stored_rows = sd.get("rows") or []
    count = (t.get("profile") or {}).get("rowCount")
    total = int(count) if count is not None else (len(stored_rows) or None)
    if stored_rows:
        return pack(sd.get("columns") or [], stored_rows, "catalogue sample", total)
    return {"columns": attrs, "rows": [], "rowsShown": 0, "rowsWanted": rows_for(total), "totalRows": total,
            "big": False, "totalColumns": len(attrs), "hiddenColumns": [], "source": None}
# ==== end of preview columns ====
'''


def main():
    if not TARGET.exists():
        sys.exit(f"{TARGET} not found. Run this in the folder that holds public_api.py.")
    src = TARGET.read_text(encoding="utf-8")
    if START in src:                                       # earlier run: replace that block
        i, j = src.index(START), src.index(END) + len(END) + 1
        new = src[:i] + BLOCK + src[j:]
    elif "def sample(fqn" in src and "PREVIEW_BIG_ROWS" in src:
        print(f"{TARGET.name} already has the new preview. Nothing changed.")
        return
    else:
        m = re.search(r'@app\.get\("/datasets/\{fqn\}/sample"\)\ndef sample\(.*?(?=\n(?:@|def |class |[A-Z_]+ = |# =)|\Z)',
                      src, flags=re.S)
        if not m:
            sys.exit("Could not find the /datasets/{fqn}/sample function in " + TARGET.name)
        new = src[:m.start()] + BLOCK.rstrip("\n") + "\n" + src[m.end():]
    if "access" not in new or "import access_api as access" not in new:
        sys.exit(f"{TARGET.name} does not import access_api as access; update it by hand.")
    compile(new, str(TARGET), "exec")                      # refuse to write broken Python
    backup = TARGET.with_name(f"{TARGET.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
    shutil.copy2(TARGET, backup)
    TARGET.write_text(new, encoding="utf-8")
    print(f"Updated the Preview in {TARGET.name}. Backup: {backup.name}")
    print("Now restart the Python app.")


if __name__ == "__main__":
    main()

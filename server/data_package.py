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
import importlib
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


# ---------------------------------------------------------------- sections in their own files
# Most of this service lives in data_package_*.py, one file per section. Each is imported where its code
# used to be (so its routes register in the same order), and every name it defines is re-exported here, so
# data_package.<name> still works for the modules that use it.
# Started directly (python data_package.py) this module is "__main__"; registering it under its own name
# too means the sections, which import from data_package, get this same module, not a copy.
sys.modules.setdefault("data_package", sys.modules[__name__])
_SECTIONS = []      # section modules imported below, in order


def _wire():
    """Give each section the names it lists in LATE: things defined further down this file or in a
    later section. Called after every section import and once at the end, so a section always sees
    what data_package itself would see at that point."""
    g = globals()
    for m in _SECTIONS:
        for n in getattr(m, "LATE", ()):
            if n in g:
                setattr(m, n, g[n])


def _section(name):
    """Import one section here (its routes register now), re-export its names, wire."""
    m = importlib.import_module(name)
    if not hasattr(m, "__all__"):       # the section was imported first and is only half loaded
        raise ImportError(f"import data_package before {name}: data_package loads the sections")
    _SECTIONS.append(m)
    globals().update({n: getattr(m, n) for n in m.__all__ if hasattr(m, n)})   # some exist only with a flag
    _wire()

_section("data_package_values")


_section("data_package_preview")


_section("data_package_images")


_section("data_package_metadata")


_section("data_package_build")


_wire()   # every section now sees the final names (see _wire)

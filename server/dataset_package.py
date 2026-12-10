"""
dataset_package.py - builds the files inside a dataset download ZIP.

    <name>.<ext>              the data, in the format the visitor chose (or the built-in one)
    <name>_metadata.json      catalogue metadata, machine-readable
    README.md                 a description of the dataset, its columns and how to open the file

Formats the visitor can choose (drop-down on the "Download" sub-tab,
GET /data/{fqn}/download/{format}):

    vector data (map layers)  geojson   GeoJSON, EPSG:4326
                              shapefile ESRI Shapefile (.shp .shx .dbf .prj .cpg), EPSG:4326
                              csv       attributes + geometry as WKT (and lon/lat for points)
                              kml       KML and KMZ (zipped KML) for Google Earth
                              gpkg      OGC GeoPackage (one SQLite file), EPSG:4326
    raster data (imagery)     geotiff   GeoTIFF in its own projection
    tables (no geometry)      csv, xlsx, json

Used by access_api.py. No database or web calls here: it only formats what
access_api.py has already read, so it is easy to test. Shapefile needs pyshp and
Excel needs openpyxl (pip install pyshp openpyxl); everything else is the standard library.
"""
import importlib
import csv
import io
import json
import os
import sys
import re
import sqlite3
import struct
import tempfile
import time
import zipfile
from xml.sax.saxutils import escape as _xml

GEOM_NAMES = {"geom", "geometry", "the_geom", "shape", "wkb_geometry", "geog"}
GEOMETRY_TYPES = {"GEOMETRY", "GEOGRAPHY", "POINT", "MULTIPOINT", "LINESTRING", "MULTILINESTRING",
                  "POLYGON", "MULTIPOLYGON"}
FORMATS = {"geojson": ("application/geo+json", "GeoJSON"), "csv": ("text/csv", "CSV")}
PUBLISHER = os.environ.get("PORTAL_PUBLISHER", "Rwanda Space Agency (RSA) GeoHub")
PORTAL_URL = os.environ.get("PUBLIC_PORTAL_URL", "")            # e.g. https://.../rsa-data-portal
CONTACT = os.environ.get("PORTAL_CONTACT_EMAIL", "")
# custom properties that are internal plumbing, not metadata for the public
INTERNAL = {p.strip() for p in os.environ.get(
    "ACCESS_INTERNAL_PROPERTIES", "agolItemId,portalStatus").split(",") if p.strip()}


# Custom properties that describe people or internal workflow: never in a download.
PRIVATE = {"agolItemId", "agolUrl", "agolOwner", "geohubCataloguedBy", "geohubUpdatedBy", "isReady",
           "isCatalogued", "cataloguedBy", "cataloguedAt",
           "portalStatus", "coverImage",
           # internal ArcGIS plumbing: where the layer lives and how it is shared inside RSA
           "agolSharing", "agolLayerId"}
_PRIVATE_RX = re.compile(r"email|phone|contact|token|password|secret|user|cataloguedby|updatedby|owner"
                         r"|internal|credential|apikey|api_key|comment|reviewer|steward|confirm", re.I)
# (qualityNotes, methodology, lineage ... are framework metadata and stay public)
# inside a value: e-mail addresses and links to RSA's internal systems are removed
_EMAIL_RX = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
_INTERNAL_URL_RX = re.compile(r"https?://(localhost|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|gh\.space\.gov\.rw)[^\s<>]*", re.I)


# ---------------------------------------------------------------- sections in their own files
# Most of this service lives in dataset_package_*.py, one file per section. Each is imported where its code
# used to be (so its routes register in the same order), and every name it defines is re-exported here, so
# dataset_package.<name> still works for the modules that use it.
# Started directly (python dataset_package.py) this module is "__main__"; registering it under its own name
# too means the sections, which import from dataset_package, get this same module, not a copy.
sys.modules.setdefault("dataset_package", sys.modules[__name__])
_SECTIONS = []      # section modules imported below, in order


def _wire():
    """Give each section the names it lists in LATE: things defined further down this file or in a
    later section. Called after every section import and once at the end, so a section always sees
    what dataset_package itself would see at that point."""
    g = globals()
    for m in _SECTIONS:
        for n in getattr(m, "LATE", ()):
            if n in g:
                setattr(m, n, g[n])


def _section(name):
    """Import one section here (its routes register now), re-export its names, wire."""
    m = importlib.import_module(name)
    if not hasattr(m, "__all__"):       # the section was imported first and is only half loaded
        raise ImportError(f"import dataset_package before {name}: dataset_package loads the sections")
    _SECTIONS.append(m)
    globals().update({n: getattr(m, n) for n in m.__all__ if hasattr(m, n)})   # some exist only with a flag
    _wire()

_section("dataset_package_values")


_section("dataset_package_formats")


_section("dataset_package_metadata")


_section("dataset_package_convert")


_section("dataset_package_export")


_wire()   # every section now sees the final names (see _wire)

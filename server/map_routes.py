"""
map_routes.py - what "View map" shows, served by the catalogue API (port 8010, /portal-api/map/...).

    GET /map/info?fqn=...          kind (vector | raster | table), where the data lives, extent,
                                   and for images every band (number, name, min, max) and a
                                   suggested RGB combination
    GET /map/features?fqn=...      vector data as GeoJSON (WGS 84)       &limit=5000&bbox=w,s,e,n
    GET /map/image?fqn=...         an image of a raster as PNG, with the bands you choose
                                   &bands=4,3,2   (one band = grey, three = red, green, blue)
                                   &stretch=percent|stddev|minmax|none   &dra=1 (stretch on the view)
                                   &bbox=xmin,ymin,xmax,ymax (EPSG:3857) &size=w,h   (ArcGIS images)

Where the data comes from:
  * layers catalogued from GeoHub / ArcGIS Online (agolItemId): read live with the server's
    account (arcgis_sources.py): feature layers -> query; image services -> exportImage with
    bandIds and a Stretch rendering rule, as ArcGIS Pro does; map image layers -> export
  * PostGIS tables: geometry -> GeoJSON; raster -> read once into a display cache
    (raster_preview.py), then any bands / stretch are drawn from memory in a fraction of a second

catalogue_api.py binds this module (bind()) and mounts the router under /api and /portal-api.
"""
import sys
import importlib
import json
import math
import re
import time

import requests
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response

import raster_preview

try:                                        # GeoHub / ArcGIS layers (optional: PostGIS works without it)
    import arcgis_sources
except ImportError:
    arcgis_sources = None
    print("[map] arcgis_sources.py not found next to map_routes.py: GeoHub layers cannot be drawn, "
          "PostGIS tables can.", flush=True)

router = APIRouter()
C = None                                   # the catalogue_api module (om, agol_call, ...)
MAX_FEATURES = 100000
MAX_PX = 2048                              # longest side of a PostGIS raster image
_INFO = {}                                 # fqn -> (time, info)
_PNG = {}                                  # postgis image cache
INFO_TTL = 600


def bind(module):
    global C
    C = module


# ---------------------------------------------------------------- sections in their own files
# Most of this service lives in map_routes_*.py, one file per section. Each is imported where its code
# used to be (so its routes register in the same order), and every name it defines is re-exported here, so
# map_routes.<name> still works for the modules that use it.
# Started directly (python map_routes.py) this module is "__main__"; registering it under its own name
# too means the sections, which import from map_routes, get this same module, not a copy.
sys.modules.setdefault("map_routes", sys.modules[__name__])
_SECTIONS = []      # section modules imported below, in order


def _wire():
    """Give each section the names it lists in LATE: things defined further down this file or in a
    later section. Called after every section import and once at the end, so a section always sees
    what map_routes itself would see at that point."""
    g = globals()
    for m in _SECTIONS:
        for n in getattr(m, "LATE", ()):
            if n in g:
                setattr(m, n, g[n])


def _section(name):
    """Import one section here (its routes register now), re-export its names, wire."""
    m = importlib.import_module(name)
    if not hasattr(m, "__all__"):       # the section was imported first and is only half loaded
        raise ImportError(f"import map_routes before {name}: map_routes loads the sections")
    _SECTIONS.append(m)
    globals().update({n: getattr(m, n) for n in m.__all__ if hasattr(m, n)})   # some exist only with a flag
    _wire()

_section("map_routes_layers")


_section("map_routes_info")


_section("map_routes_features")


_section("map_routes_pages")


_wire()   # every section now sees the final names (see _wire)

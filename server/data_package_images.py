"""Images published on ArcGIS (GeoHub, DISA): GeoTIFFs from image services and map images.
Moved from data_package.py."""
import io
import os
import re
import sys
import time
from data_package_values import PackageError

LATE = ()

# The names this section defines; data_package re-exports them (data_package.<name> works).
__all__ = (
    'RASTER_EXPORT_MAX_PX', 'RASTER_PICTURE_MAX_PX', 'RASTER_EXPORT_MAX_MB', '_BYTES',
    'ext_says_raster', 'is_agol_raster', '_probe_cache', 'PROBE_SECONDS', '_arcgis_says_raster',
    '_wgs84_box', 'agol_raster', '_agol_json', '_agol_export', '_no_token', 'TIFF_MAGIC', '_is_tiff',
    '_is_picture', '_fetch', '_export_image', 'geotiff_from_picture',
)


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

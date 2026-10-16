"""The ArcGIS organisations the catalogue is connected to, in one place.

    disa     ArcGIS Online, DISA organisation   (AGOL_URL, AGOL_USER, AGOL_PASSWORD / AGOL_TOKEN)
    geohub   RSA ArcGIS Enterprise, gh.space.gov.rw
             (GEOHUB_ARCGIS_URL, GEOHUB_ARCGIS_USER, GEOHUB_ARCGIS_PASSWORD / GEOHUB_ARCGIS_TOKEN)

Settings come from the environment (~/.geohub.env on the server). A source without an
account is simply "not configured"; nothing else changes.

Which organisation a catalogued layer belongs to is read from its agolUrl custom property
(written by agol_ingest.py): the item page address starts with that organisation's portal.
Layers without one are treated as DISA, as before.

Safety defaults for the GeoHub Enterprise source (each is a deliberate opt-in):
    GEOHUB_ARCGIS_PUSH=1        let the catalogue write titles / descriptions back to its items
    GEOHUB_ARCGIS_EDIT_ROWS=1   let the portal's sample-data editor change feature values
Until then the catalogue only reads from gh.space.gov.rw.

Tokens are requested with the account's password, kept in memory only, short-lived
(60 minutes), and sent to that organisation's own addresses only.
"""
import os
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import urlparse

import requests


@dataclass
class Source:
    key: str
    label: str
    base: str                       # portal address, e.g. https://gh.space.gov.rw/portal
    user: str = ""
    password: str = ""
    fixed_token: str = ""
    can_push: bool = True           # catalogue -> ArcGIS (titles, descriptions, tags)
    can_edit_rows: bool = True      # sample-data editor -> applyEdits
    extra_hosts: tuple = ()         # other hosts of this organisation (federated server)
    _token: dict = field(default_factory=lambda: {"value": None, "until": 0.0}, repr=False)

    @property
    def configured(self):
        return bool(self.fixed_token or (self.user and self.password))

    @property
    def hosts(self):
        return {urlparse(self.base).netloc.lower(), *[h.lower() for h in self.extra_hosts]}

    def item_page(self, item_id):
        return f"{self.base}/home/item.html?id={item_id}"


def _flag(name, default="0"):
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes", "on")


def _load():
    disa = Source(
        key="disa", label="ArcGIS Online (DISA)",
        base=os.environ.get("AGOL_URL", "https://disa.maps.arcgis.com").rstrip("/"),
        user=os.environ.get("AGOL_USER", ""), password=os.environ.get("AGOL_PASSWORD", ""),
        fixed_token=os.environ.get("AGOL_TOKEN", ""))
    geohub = Source(
        key="geohub", label="RSA GeoHub (ArcGIS Enterprise)",
        base=os.environ.get("GEOHUB_ARCGIS_URL", "https://gh.space.gov.rw/portal").rstrip("/"),
        user=os.environ.get("GEOHUB_ARCGIS_USER", ""),
        password=os.environ.get("GEOHUB_ARCGIS_PASSWORD", ""),
        fixed_token=os.environ.get("GEOHUB_ARCGIS_TOKEN", ""),
        can_push=_flag("GEOHUB_ARCGIS_PUSH"),
        can_edit_rows=_flag("GEOHUB_ARCGIS_EDIT_ROWS"),
        extra_hosts=tuple(h.strip() for h in os.environ.get("GEOHUB_ARCGIS_HOSTS", "").split(",") if h.strip()))
    return {s.key: s for s in (disa, geohub)}


SOURCES = _load()
DEFAULT = SOURCES["disa"]
_lock = threading.Lock()


def configured():
    return [s for s in SOURCES.values() if s.configured]


def for_url(url):
    """The organisation an ArcGIS address belongs to (portal, item page or service). DISA
    services live on services*.arcgis.com, not on the portal host, so anything that is not
    another organisation's host stays DISA."""
    host = urlparse(str(url or "")).netloc.lower()
    for s in SOURCES.values():
        if s is not DEFAULT and host and host in s.hosts:
            return s
    return DEFAULT


def for_table(table):
    """The organisation of a catalogued layer, from its agolUrl custom property."""
    url = ((table or {}).get("extension") or {}).get("agolUrl")
    if isinstance(url, list):
        url = url[0] if url else None
    return for_url(url)


class SignInError(Exception):
    pass


def token(src):
    """A token for this organisation (cached until shortly before it expires)."""
    if src.fixed_token:
        return src.fixed_token
    with _lock:
        if src._token["value"] and time.time() < src._token["until"]:
            return src._token["value"]
        if not (src.user and src.password):
            raise SignInError(f"No account is set for {src.label}. On the server put "
                              + ("AGOL_USER and AGOL_PASSWORD" if src.key == "disa"
                                 else "GEOHUB_ARCGIS_USER and GEOHUB_ARCGIS_PASSWORD")
                              + " in ~/.geohub.env and restart the app.")
        try:
            d = requests.post(f"{src.base}/sharing/rest/generateToken", timeout=30, data={
                "username": src.user, "password": src.password, "client": "referer",
                "referer": src.base, "expiration": 60, "f": "json"}).json()
        except (requests.RequestException, ValueError) as e:
            raise SignInError(f"Cannot reach {src.label} to sign in ({type(e).__name__}).")
        if not d.get("token"):
            raise SignInError(f"{src.label} refused the sign-in for {src.user}.")
        src._token.update(value=d["token"], until=time.time() + 55 * 60)
        return d["token"]


def forget_token(src):
    src._token.update(value=None, until=0.0)


def headers(src):
    # Tokens are issued for client=referer, so every call names the same referer.
    return {"Referer": src.base}


def _ext(table, name):
    v = ((table or {}).get("extension") or {}).get(name)
    return (v[0] if v else None) if isinstance(v, list) else v


def layer_of(table):
    """The layer number inside its service (agolLayerId, written by agol_ingest.py); 0 when
    unknown, which is right for single-layer services (most DISA items)."""
    v = str(_ext(table, "agolLayerId") or "0").strip()
    return v if v.isdigit() else "0"


def layer_url(service_url, table=None):
    """The address of the table's own layer: <service>/<layer number>."""
    url = (service_url or "").rstrip("/")
    if not url:
        return url
    import re
    return url if re.search(r"/(FeatureServer|MapServer)/\d+$", url) else f"{url}/{layer_of(table)}"


def open_layer(table):
    """(source, token, layer address) of a catalogued ArcGIS layer, for the readers in
    access_api.py and data_package.py. Raises SignInError or LookupError with a sentence."""
    item_id = _ext(table, "agolItemId")
    if not item_id:
        raise LookupError("This table has no ArcGIS item id (agolItemId).")
    src = for_table(table)
    tok = token(src)
    meta = requests.get(f"{src.base}/sharing/rest/content/items/{item_id}", timeout=30,
                        headers=headers(src), params={"f": "json", "token": tok}).json()
    if meta.get("error"):
        raise LookupError(f"{src.label}: {meta['error'].get('message') or 'item not readable'}")
    if not meta.get("url"):
        raise LookupError("That ArcGIS item has no service URL.")
    return src, tok, layer_url(meta["url"], table)

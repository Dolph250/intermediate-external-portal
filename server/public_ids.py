"""
public_ids.py - the public name of a dataset, instead of its catalogue identifier.

The catalogue identifier (RSA_GeoHub_Enterprise.geohub.layers.Water_Water_Tanks) names our internal
service, database and schema. Visitors never see it: the public portal shows a readable address
made of the theme, the title and a short code,

    /rsa-data-portal/datasets/water-tanks-of-rwanda-k3j9x2mq7pna

and the server turns it back into the identifier. The code is a keyed hash (HMAC-SHA256) of the
identifier: it cannot be turned back without the server's key and cannot be guessed, and it never
changes (links and search engines keep working). Only the code matters: a title that changed, or
the identifier itself (old links), still opens the dataset.

The same file is in both servers (internal: the data API and the chat; public: the portal API), so
both make the same codes. Key: PUBLIC_ID_SECRET in .env; without it a key is created once in
GEOHUB_DATA/public_id.key (shared by both containers through ./data).
"""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import unicodedata
from pathlib import Path

CODE_LEN = 12
CODE_RX = re.compile(rf"(?:^|-)([a-z2-7]{{{CODE_LEN}}})$")
_lock = threading.Lock()
_key = {"v": None}
_rev = {"codes": None}          # code -> identifier (every code this server has handed out)


def _data_dir():
    return Path(os.path.expanduser(os.environ.get("GEOHUB_DATA", "/data" if Path("/data").is_dir() else "~/geohub_data")))


def _secret():
    if _key["v"] is None:
        v = os.environ.get("PUBLIC_ID_SECRET", "").strip()
        if not v:
            f = _data_dir() / "public_id.key"
            try:
                v = f.read_text().strip()
            except OSError:
                v = ""
            if not v:
                v = secrets.token_hex(32)
                try:
                    f.parent.mkdir(parents=True, exist_ok=True)
                    f.write_text(v)
                    os.chmod(f, 0o600)
                except OSError:
                    pass
        _key["v"] = v.encode()
    return _key["v"]


def code(fqn):
    """The dataset's short public code (12 letters / digits)."""
    d = hmac.new(_secret(), str(fqn).encode(), hashlib.sha256).digest()
    return base64.b32encode(d).decode().lower().rstrip("=")[:CODE_LEN]


def _words(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return [w for w in re.split(r"[^a-z0-9]+", s) if w]


def slug(fqn, title=None, theme=None):
    """theme + title + code, e.g. water-tanks-of-rwanda-k3j9x2mq7pna (theme left out when the title
    already starts with it). Readable for people and search engines; only the code identifies it."""
    words = _words(title) or ["dataset"]
    t = _words(theme)
    if t and t[0] not in ("other", "uncategorised", "uncategorized") and words[:len(t)] != t:
        words = t + words
    text = "-".join(words)[:70].strip("-")
    c = code(fqn)
    _remember(c, fqn)
    return f"{text}-{c}"


def _store():
    return _data_dir() / "public_ids.json"


def _codes():
    if _rev["codes"] is None:
        try:
            _rev["codes"] = json.loads(_store().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _rev["codes"] = {}
    return _rev["codes"]


def _remember(c, fqn):
    with _lock:
        codes = _codes()
        if codes.get(c) == fqn:
            return
        codes[c] = fqn
        try:
            tmp = _store().with_suffix(".tmp")
            tmp.write_text(json.dumps(codes), encoding="utf-8")
            tmp.replace(_store())
        except OSError:
            pass


def code_of(text):
    """The code at the end of a public name, or None."""
    m = CODE_RX.search(str(text or "").strip().lower())
    return m.group(1) if m else None


def resolve(text, candidates=()):
    """Public name (or bare code) -> identifier. An identifier passes through unchanged (old links).
    candidates: identifiers to try when the code is not known yet (e.g. a token's datasets)."""
    s = str(text or "").strip()
    c = code_of(s)
    if not c:
        return s
    hit = _codes().get(c)
    if not hit:
        _rev["codes"] = None                         # the other server may have written it since
        hit = _codes().get(c)
    if not hit:
        hit = next((f for f in candidates or () if code(f) == c), None)
    return hit or s


def is_public_name(text):
    return bool(code_of(text)) and "." not in str(text)

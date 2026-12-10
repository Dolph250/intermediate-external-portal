"""Public names (no identifiers): the names visitors see instead of table and column identifiers.
Moved from public_api.py."""
import os
import re
import time
from public_api import app

# Defined further down public_api.py (or in a later section); public_api fills these in
# (see _wire there), so they are the same objects public_api itself uses.
LATE = ('catalogue',)
catalogue = None


# ================================================================== public names (no identifiers)
# Visitors never see a catalogue identifier (service.database.schema.table): every answer carries the
# dataset's public name instead (water-tanks-of-rwanda-k3j9x2mq7pna, public_ids.py), and every request
# that names a dataset by its public name is turned back into the identifier before it reaches the
# routes below. The routes themselves keep working with identifiers.
import public_ids  # noqa: E402

# The names this section defines; public_api re-exports them (public_api.<name> works).
__all__ = (
    'public_ids', '_names', '_public_names', 'hide_identifiers', '_to_identifiers', 'PublicNames',
)

_names = {"at": 0, "fwd": {}, "rx": None, "svc": None}


def _public_names():
    """identifier -> public name for every published dataset (refreshed with the catalogue)."""
    if time.time() - _names["at"] > 300 or not _names["fwd"]:
        try:
            rows = catalogue()
        except Exception:                               # noqa: BLE001 - keep the last good list
            rows = None
        if rows is not None:
            fwd = {r["fqn"]: public_ids.slug(r["fqn"], r.get("title"), r.get("theme")) for r in rows}
            services = {k.split(".")[0] for k in fwd} | {x.strip() for x in os.environ.get(
                "PUBLIC_ID_SERVICES", "RSA_GeoHub_Enterprise,rsa_gisdb,ArcGISOnline,Geohub").split(",") if x.strip()}
            known = "|".join(sorted(map(re.escape, fwd), key=len, reverse=True))
            # a known identifier, or any other one of our services (e.g. a dataset granted to one visitor)
            other = r"(?:%s)\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+" % "|".join(map(re.escape, sorted(services)))
            _names.update(at=time.time(), fwd=fwd, svc=services,
                          rx=re.compile(r"(?<![\w.\-])(" + (known + "|" if known else "") + other + r")(?![\w\-])"))
    return _names


def hide_identifiers(text):
    n = _public_names()
    if not n["rx"]:
        return text
    return n["rx"].sub(lambda m: n["fwd"].get(m.group(1)) or public_ids.slug(m.group(1), m.group(1).rsplit(".", 1)[-1]), text)


def _to_identifiers(text):
    """Public names in a request (path, query, JSON body) -> identifiers."""
    return re.sub(r"[a-z0-9][a-z0-9\-]*-[a-z2-7]{%d}(?![a-z0-9\-])" % public_ids.CODE_LEN,
                  lambda m: public_ids.resolve(m.group(0)), text)


class PublicNames:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        from urllib.parse import quote as _q, unquote as _u
        path = scope.get("path") or ""
        if public_ids.CODE_RX.search(path.rstrip("/").split("/")[-1]) or re.search(r"-[a-z2-7]{%d}/" % public_ids.CODE_LEN, path):
            _public_names()                              # the codes of the published datasets are known
        new_path = "/".join(_to_identifiers(_u(p)) for p in path.split("/"))
        if new_path != path:
            scope = dict(scope, path=new_path, raw_path="/".join(_q(p, safe="") for p in new_path.split("/")).encode())
        qs = (scope.get("query_string") or b"").decode("latin-1")
        if qs and re.search(r"-[a-z2-7]{%d}" % public_ids.CODE_LEN, qs):
            scope = dict(scope, query_string=_to_identifiers(_u(qs)).replace(" ", "%20").encode("latin-1", "ignore"))

        body_done = {"v": False}

        async def recv():
            msg = await receive()
            if msg["type"] == "http.request" and not body_done["v"]:
                chunks = [msg.get("body", b"")]
                while msg.get("more_body"):
                    msg = await receive()
                    chunks.append(msg.get("body", b""))
                body = b"".join(chunks)
                body_done["v"] = True
                if body[:1] in (b"{", b"["):
                    try:
                        body = _to_identifiers(body.decode("utf-8")).encode("utf-8")
                    except UnicodeDecodeError:
                        pass
                return {"type": "http.request", "body": body, "more_body": False}
            return msg

        start, parts = {}, []

        async def snd(msg):
            if msg["type"] == "http.response.start":
                ctype = dict((k.lower(), v) for k, v in msg.get("headers") or []).get(b"content-type", b"")
                if b"json" in ctype or b"text/html" in ctype:
                    start["msg"] = msg
                    return
                return await send(msg)
            if "msg" not in start:
                return await send(msg)
            parts.append(msg.get("body", b""))
            if msg.get("more_body"):
                return
            body = b"".join(parts)
            try:
                body = hide_identifiers(body.decode("utf-8")).encode("utf-8")
            except UnicodeDecodeError:
                pass
            headers = [(k, v) for k, v in start["msg"].get("headers") or [] if k.lower() != b"content-length"]
            headers.append((b"content-length", str(len(body)).encode()))
            await send({**start["msg"], "headers": headers})
            await send({"type": "http.response.body", "body": body, "more_body": False})

        return await self.app(scope, recv, snd)

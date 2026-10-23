"""Compress text answers (JSON, GeoJSON, CSV, HTML) with gzip when the browser accepts it.

A catalogue list of a few hundred datasets is ~1 MB of JSON and ~80 KB gzipped, so on a slow
connection pages fill many times sooner. Images, ZIPs and GeoTIFFs pass through untouched (they
are already compressed, and compressing them again only costs the shared server CPU), and so does
anything that already carries a Content-Encoding.

    from json_gzip import JsonGzip
    app.add_middleware(JsonGzip)
"""
import gzip

TEXT_TYPES = ("application/json", "application/geo+json", "text/csv", "text/html", "text/plain",
              "application/javascript", "text/css", "image/svg+xml")
MIN_SIZE = 1024
LEVEL = 5          # a good size for little CPU


class JsonGzip:
    def __init__(self, app, min_size=MIN_SIZE, level=LEVEL):
        self.app, self.min_size, self.level = app, min_size, level

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        accepts = b""
        for k, v in scope.get("headers") or []:
            if k == b"accept-encoding":
                accepts = v
                break
        if b"gzip" not in accepts.lower():
            return await self.app(scope, receive, send)

        start = None          # held back until we know whether to compress
        chunks = []
        mode = None           # None: undecided, "pass", "gzip"

        async def wrapped(message):
            nonlocal start, mode
            if message["type"] == "http.response.start":
                headers = {k.lower(): v for k, v in message.get("headers") or []}
                ctype = headers.get(b"content-type", b"").split(b";")[0].strip().decode("latin-1").lower()
                if ctype in TEXT_TYPES and b"content-encoding" not in headers:
                    start, mode = message, "gzip"
                else:
                    mode = "pass"
                    await send(message)
                return
            if message["type"] != "http.response.body" or mode == "pass":
                return await send(message)
            chunks.append(message.get("body", b""))
            if message.get("more_body"):
                return
            body = b"".join(chunks)
            headers = [(k, v) for k, v in start.get("headers") or [] if k.lower() not in (b"content-length",)]
            if len(body) >= self.min_size:
                body = gzip.compress(body, self.level)
                headers += [(b"content-encoding", b"gzip")]
            headers += [(b"content-length", str(len(body)).encode())]
            if not any(k.lower() == b"vary" for k, _ in headers):
                headers.append((b"vary", b"Accept-Encoding"))
            await send({**start, "headers": headers})
            await send({"type": "http.response.body", "body": body})

        await self.app(scope, receive, wrapped)

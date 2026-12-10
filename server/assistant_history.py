"""Chat history (hosted PostgreSQL) and the rate limit.
Moved from assistant_api.py."""
import json
import os
import threading
import time
from fastapi import HTTPException
from assistant_api import RATE

LATE = ()

# The names this section defines; assistant_api re-exports them (assistant_api.<name> works).
__all__ = (
    'HISTORY_DB', 'HISTORY_SQL', '_hist', '_hist_conn', '_hist_run', '_visitor', 'save_chat', '_hits',
    '_hits_lock', '_rate',
)


# =================================================================== chat history (hosted PostgreSQL)
# Every question is kept in the portal database (ASSISTANT_DB_URL, else PUBLIC_DB_URL - the same
# cPanel database as the public portal's accounts), so a conversation can be reopened and the team
# can see what people ask, which answers failed and how often GPT fell back to the free models.
HISTORY_DB = os.environ.get("ASSISTANT_DB_URL") or os.environ.get("PUBLIC_DB_URL") or ""
HISTORY_SQL = """
CREATE TABLE IF NOT EXISTS assistant_chats (
    id              BIGSERIAL PRIMARY KEY,
    session_id      TEXT        NOT NULL,          -- one conversation (random id kept by the chat panel)
    visitor         TEXT,                          -- hashed browser + address; never the raw IP
    portal          TEXT,                          -- geohub (internal) | public
    question        TEXT        NOT NULL,
    had_image       BOOLEAN     NOT NULL DEFAULT false,
    model_choice    TEXT,                          -- auto | gpt | llama (what the person picked)
    provider        TEXT,                          -- who answered, e.g. "GPT (gpt-4o)"
    model           TEXT,
    notice          TEXT,                          -- set when GPT failed and a free model answered
    sql             TEXT,
    row_count       INTEGER,
    answer          TEXT,
    error           TEXT,
    engine          TEXT,                          -- postgis | files
    secs            REAL,
    result          TEXT,                          -- JSON: columns, first 100 rows, chart (to reopen a chat)
    feedback        SMALLINT,                      -- +1 / -1 from the thumbs in the chat
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS assistant_chats_session ON assistant_chats (session_id, created_at);
CREATE INDEX IF NOT EXISTS assistant_chats_created ON assistant_chats (created_at);
"""
_hist = {"ready": False, "off": None}


def _hist_conn():
    import pgdb
    conn = pgdb.connect(HISTORY_DB, timeout=8)
    if not _hist["ready"]:
        pgdb.run_script(conn, HISTORY_SQL)
        _hist["ready"] = True
    return conn


def _hist_run(sql, params=(), fetch=False):
    """One statement on the history database; None (and a log line) when it is not available."""
    if not HISTORY_DB or (_hist["off"] and time.time() < _hist["off"]):
        return None
    try:
        conn = _hist_conn()
        try:
            cur = conn.cursor()
            cur.execute(sql, params)
            out = cur.fetchall() if fetch else (cur.fetchone() if cur.description else None)
            cur.close()
            return out
        finally:
            conn.close()
    except Exception as e:                               # noqa: BLE001 - history must never break a chat
        print(f"[assistant] chat history unavailable ({type(e).__name__}: {e})")
        _hist["off"] = time.time() + 120
        return None


def _visitor(request):
    import hashlib
    raw = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "")) + "|" + \
        (request.headers.get("user-agent") or "")
    return hashlib.sha256(raw.encode()).hexdigest()[:20]


def save_chat(request, body, reply):
    session = str(body.get("session") or "")[:64] or "anonymous"
    result = {"columns": reply.get("columns"), "rows": (reply.get("rows") or [])[:100], "chart": reply.get("chart")}
    row = _hist_run(
        "INSERT INTO assistant_chats (session_id, visitor, portal, question, had_image, model_choice, provider, "
        "model, notice, sql, row_count, answer, error, engine, secs, result) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
        (session, _visitor(request), str(body.get("portal") or "")[:20] or None, str(body.get("q") or "")[:2000],
         bool(body.get("image")), body.get("model"), reply.get("provider"), reply.get("model"), reply.get("notice"),
         reply.get("sql"), len(reply.get("rows") or []), reply.get("answer"), reply.get("error"), reply.get("engine"),
         reply.get("secs"), json.dumps(result, default=str)[:200000]))
    return row[0] if row else None


# =================================================================== rate limit
_hits = {}
_hits_lock = threading.Lock()


def _rate(request):
    ip = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "?")).split(",")[0].strip()
    now = time.time()
    with _hits_lock:
        recent = [t for t in _hits.get(ip, []) if now - t < 3600]
        if len(recent) >= RATE:
            raise HTTPException(429, f"You have asked {RATE} questions in the last hour. Please try again later.")
        _hits[ip] = recent + [now]

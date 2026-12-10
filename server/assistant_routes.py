"""Routes: health, history, feedback, suggestions and models.
Moved from assistant_api.py."""
import json
import time
from fastapi import Body, HTTPException, Request
from assistant_api import app
from assistant_models import _down, _providers
from assistant_catalogue import catalogue
from assistant_engines import engine
from assistant_history import HISTORY_DB, _hist_run

LATE = ()

# The names this section defines; assistant_api re-exports them (assistant_api.<name> works).
__all__ = (
    'health', 'history', '_staff', 'chats', 'delete_chat', 'feedback', 'models',
)


# =================================================================== routes
@app.get("/health")
def health():
    gpt, free = _providers()
    return {"ok": True, "engine": engine(), "gpt": bool(gpt), "free": [p["label"] for p in free],
            "tables": len(catalogue())}


@app.get("/history")
def history(session: str, limit: int = 30, portal: str = ""):
    """The questions and answers of one conversation, oldest first (to reopen the chat panel).
    portal (geohub | public): only that portal's questions, so the two portals never share a chat."""
    where, args = "session_id = %s", [session[:64]]
    if portal in ("geohub", "public"):
        where += " AND coalesce(portal, 'geohub') = %s"
        args.append(portal)
    rows = _hist_run("SELECT id, question, answer, sql, provider, notice, error, engine, secs, result, feedback "
                     f"FROM assistant_chats WHERE {where} ORDER BY created_at DESC LIMIT %s",
                     (*args, max(1, min(limit, 100))), fetch=True) or []
    turns = []
    for r in reversed(rows):
        res = json.loads(r[9]) if r[9] else {}
        turns.append({"id": r[0], "q": r[1], "answer": r[2], "sql": r[3], "provider": r[4], "notice": r[5],
                      "error": r[6], "engine": r[7], "secs": r[8], "columns": res.get("columns") or [],
                      "rows": res.get("rows") or [], "chart": res.get("chart"), "feedback": r[10]})
    return {"session": session, "turns": turns, "stored": bool(HISTORY_DB)}


def _staff(request, admin=False):
    """The signed-in GeoHub account (same sign-in as the portal), or 401 / 403."""
    try:
        import auth_api
    except Exception:                                    # noqa: BLE001
        raise HTTPException(503, "GeoHub sign-in is not available on this server.")
    u = auth_api.session_from_environ({
        "HTTP_X_GEOHUB_SESSION": request.headers.get("x-geohub-session") or "",
        "HTTP_COOKIE": request.headers.get("cookie") or "", "QUERY_STRING": ""})
    if not u or u.get("disabled"):
        raise HTTPException(401, "Sign in to GeoHub to see the chat history.")
    if admin and not u.get("isAdmin"):
        raise HTTPException(403, "Only a GeoHub admin can delete chat history.")
    return u


@app.get("/chats")
def chats(request: Request, q: str = "", portal: str = "", status: str = "", limit: int = 10, offset: int = 0):
    """Every saved question, newest first, for the GeoHub "Chat history" page (signed-in staff).
    status: ok | error | fallback | liked | disliked"""
    _staff(request)
    if not HISTORY_DB:
        return {"total": 0, "rows": [], "stored": False}
    where, args = [], []
    if q.strip():
        where.append("(question ILIKE %s OR answer ILIKE %s OR provider ILIKE %s)")
        args += [f"%{q.strip()}%"] * 3
    if portal in ("geohub", "public"):
        where.append("portal = %s")
        args.append(portal)
    where.append({"ok": "error IS NULL", "error": "error IS NOT NULL", "fallback": "notice IS NOT NULL",
                  "liked": "feedback = 1", "disliked": "feedback = -1"}.get(status, "TRUE"))
    cond = " AND ".join(where)
    total = _hist_run(f"SELECT count(*) FROM assistant_chats WHERE {cond}", tuple(args)) or (0,)
    rows = _hist_run(
        f"SELECT id, created_at, session_id, visitor, portal, question, had_image, model_choice, provider, notice, "
        f"sql, row_count, answer, error, engine, secs, feedback FROM assistant_chats WHERE {cond} "
        f"ORDER BY created_at DESC LIMIT %s OFFSET %s",
        tuple(args) + (max(1, min(limit, 200)), max(0, offset)), fetch=True) or []
    keys = ["id", "createdAt", "session", "visitor", "portal", "question", "hadImage", "modelChoice", "provider",
            "notice", "sql", "rowCount", "answer", "error", "engine", "secs", "feedback"]
    return {"total": total[0], "stored": True,
            "rows": [dict(zip(keys, [r[0], r[1].isoformat() if hasattr(r[1], "isoformat") else r[1], *r[2:]])) for r in rows]}


@app.delete("/chats/{chat_id}")
def delete_chat(chat_id: int, request: Request):
    _staff(request, admin=True)
    _hist_run("DELETE FROM assistant_chats WHERE id = %s", (chat_id,))
    return {"deleted": chat_id}


@app.post("/feedback")
def feedback(body: dict = Body(...)):
    """Thumbs up / down on one answer: {id, value: 1 | -1}."""
    value = 1 if body.get("value") == 1 else -1 if body.get("value") == -1 else None
    _hist_run("UPDATE assistant_chats SET feedback = %s WHERE id = %s", (value, int(body.get("id") or 0)))
    return {"ok": True}


@app.get("/models")
def models():
    gpt, free = _providers()
    now = time.time()
    status = lambda p: "cooling down" if _down.get(p["id"], (0,))[0] > now else "ready"
    return {"default": "auto", "models": [
        {"id": "auto", "label": "Auto", "detail": "GPT first, free Llama / Qwen if GPT is unavailable",
         "available": bool(gpt or free)},
        {"id": "gpt", "label": gpt["label"] if gpt else "GPT", "detail": "Most accurate; reads images",
         "available": bool(gpt), "status": status(gpt) if gpt else "not configured"},
        {"id": "llama", "label": "Llama / Qwen (free)",
         "detail": ", ".join(p["label"] for p in free) or "not configured",
         "available": bool(free), "vision": any(p.get("vision") for p in free)},
    ], "engine": engine()}

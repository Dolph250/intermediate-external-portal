"""The /ask route: one question in, an answer with rows, chart, map and links out.
Moved from assistant_api.py."""
import json
import re
import time
from fastapi import Body, HTTPException, Request
from assistant_api import DATA, MAX_FEATURES, MAX_ROWS, app
from assistant_models import _ask_models, _chain, _json
from assistant_catalogue import _route, catalogue
from assistant_engines import _run_postgis, _run_sqlite, broken_layers, engine
from assistant_answers import _cell, _chart, _features, _messages, _summary_messages, check_sql
from assistant_history import _rate, save_chat
from assistant_routes import _staff

LATE = ()

# The names this section defines; assistant_api re-exports them (assistant_api.<name> works).
__all__ = (
    'ask',
)


@app.post("/ask")
def ask(request: Request, body: dict = Body(...)):
    _rate(request)
    started = time.time()
    question = str(body.get("q") or "").strip()[:1500]
    image = body.get("image") or None
    if image and (not isinstance(image, str) or not image.startswith("data:image/") or len(image) > 6_000_000):
        raise HTTPException(400, "Attach a PNG or JPEG image smaller than about 4 MB.")
    if not question and not image:
        raise HTTPException(400, "Ask a question.")
    choice = body.get("model") if body.get("model") in ("auto", "gpt", "llama") else "auto"
    chain = _chain(choice, bool(image))
    if not chain:
        raise HTTPException(503, "No language model is configured on this server yet.")

    eng = engine()
    tables = catalogue()
    try:                                       # Internal datasets / columns: GeoHub staff only
        staff = body.get("portal") == "geohub" and bool(_staff(request))
    except HTTPException:
        staff = False
    if not staff:
        tables = [{**t, "columns": [c for c in t["columns"] if c["name"] not in t.get("internalCols", ())],
                   "hidden": set(t.get("hidden") or ()) | set(t.get("internalCols") or ())}
                  for t in tables if not t.get("internal")]
    if eng == "files":
        bad = broken_layers()
        tables = [t for t in tables if (DATA / f"{t['name']}.geojson.gz").exists() and t["name"] not in bad]
    if not tables:
        raise HTTPException(503, "The catalogue could not be read, so there is nothing to query yet.")
    k = 6 if chain[0]["kind"] == "gpt" else 3
    picked = _route(question, tables, k)
    others = [t["name"] for t in tables if t not in picked]
    allowed = {t["name"].lower() for t in tables}

    msgs = _messages(question, image, body.get("history"), picked, others, eng)
    text, used, notes = _ask_models(chain, msgs, image=bool(image))
    plan = _json(text)
    sql, cols, rows, error = plan.get("sql"), [], [], None
    total_rows = 0

    if sql:
        for attempt in range(2):                         # one retry with the database's error
            try:
                safe = check_sql(sql, allowed)
                # Grouped answers must be complete: drop a LIMIT the question did not ask for ("top 5").
                if re.search(r"(?i)\bgroup\s+by\b", safe) and not re.search(
                        r"(?i)\b(top|first|last|largest|smallest|most|least|highest|lowest|\d+)\b", question):
                    safe = re.sub(r"(?is)\s+limit\s+\d+\s*(offset\s+\d+\s*)?$", "", safe)
                names = [t["name"] for t in tables if re.search(rf'\b{re.escape(t["name"])}\b', safe, re.I)]
                # a map answer may draw up to ASSISTANT_MAX_FEATURES features; tables stay at MAX_ROWS
                limit = MAX_FEATURES if re.search(r"(?i)\bas\s+\"?geojson\b", safe) else MAX_ROWS
                cols, rows, total_rows = (_run_postgis(safe, limit) if eng == "postgis"
                                          else _run_sqlite(safe, names, limit))
                # never return a Sensitive column, even if the query asked for it (SELECT *)
                hide = set().union(*[t.get("hidden") or set() for t in tables if t["name"] in names]) if names else set()
                if hide:
                    keep = [i for i, c in enumerate(cols) if c not in hide]
                    cols, rows = [cols[i] for i in keep], [[r[i] for i in keep] for r in rows]
                sql, error = safe, None
                break
            except Exception as e:                       # noqa: BLE001 - shown to the model, then the user
                error = str(e).strip().splitlines()[0][:300] if str(e).strip() else type(e).__name__
                if attempt:
                    break
                retry = msgs + [{"role": "assistant", "content": json.dumps(plan)},
                                {"role": "user", "content": f"That query failed: {error}\nReturn corrected JSON."}]
                text, used, more = _ask_models([used] + [p for p in chain if p is not used], retry)
                notes += more
                plan = _json(text)
                sql = plan.get("sql")
                if not sql:
                    break

    rows = [[_cell(v) for v in r] for r in rows]
    if "_geom" in cols and "geojson" not in cols:       # SELECT * on a layer file: draw it instead of printing it
        cols = ["geojson" if c == "_geom" else c for c in cols]
    cols, rows, geojson = _features(cols, rows)
    if sql and error:
        answer = f"I could not answer that from the data ({error}). Try naming the dataset or the place."
    elif sql and geojson and not cols:
        # only geometry came back: say what is on the map instead of asking the model about empty rows
        n = len(geojson["features"])
        what = plan.get("title") or "features"
        answer = (f"The map shows {n:,} {what}" + (f" (the first {n:,} of {total_rows:,})" if total_rows > n else "")
                  + ". Click a feature for its details, or ask for a breakdown, e.g. by district.")
    elif sql:
        try:
            answer, _, _ = _ask_models([used] + [p for p in chain if p is not used],
                                       _summary_messages(question, cols, rows, plan.get("title"), total_rows), json_mode=False)
        except HTTPException:
            answer = f"Found {len(rows)} row{'s' if len(rows) != 1 else ''}."
    else:
        answer = plan.get("answer") or "I can answer questions about the catalogued infrastructure datasets."
    notice = None
    if notes and used["kind"] == "free" and choice != "llama":
        notice = f"{notes[0]}, so {used['label']} answered instead."
    reply = {"answer": answer.strip(), "title": plan.get("title"), "sql": sql if not error else sql,
            "columns": cols, "rows": rows, "truncated": total_rows > len(rows), "totalRows": total_rows,
            "chart": _chart(plan.get("chart"), cols, rows) if rows else None, "geojson": geojson,
            "model": used["model"] if not image or not used.get("vision") else used["vision"],
            "provider": used["label"], "kind": used["kind"], "notice": notice, "error": error,
            "engine": eng, "tables": [t["name"] for t in picked], "secs": round(time.time() - started, 1)}
    reply["id"] = save_chat(request, body, reply)
    return reply

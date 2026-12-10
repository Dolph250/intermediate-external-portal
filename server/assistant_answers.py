"""SQL safety (read-only, one statement) and turning rows into an answer.
Moved from assistant_api.py."""
import json
import math
import re
import time
from assistant_api import MAX_FEATURES
from assistant_catalogue import _schema_text

# Defined further down assistant_api.py (or in a later section); assistant_api fills these in
# (see _wire there), so they are the same objects assistant_api itself uses.
LATE = ('history',)
history = None

# The names this section defines; assistant_api re-exports them (assistant_api.<name> works).
__all__ = (
    'FORBIDDEN', 'check_sql', '_cell', '_num', '_chart', '_features', 'SYSTEM', 'GEO', '_messages',
    '_summary_messages',
)


# =================================================================== SQL safety
FORBIDDEN = re.compile(
    r"\b(insert|update|delete|merge|drop|alter|create|truncate|grant|revoke|copy|vacuum|analyze|attach|"
    r"detach|pragma|call|execute|do|lock|listen|notify|set|reset|load|import|pg_\w+|lo_\w+|dblink\w*|"
    r"information_schema|sqlite_\w+)\b", re.I)


def check_sql(sql, allowed):
    s = (sql or "").strip().rstrip(";").strip()
    s = re.sub(r"^```(?:sql)?|```$", "", s, flags=re.I).strip()
    if not re.match(r"(?is)^(select|with)\b", s):
        raise ValueError("Only SELECT queries are allowed.")
    bare = re.sub(r"'(?:[^']|'')*'", "''", s)              # ignore text inside string literals
    if ";" in bare:
        raise ValueError("Only one statement is allowed.")
    bad = FORBIDDEN.search(re.sub(r'"[^"]*"', '""', bare))
    if bad:
        raise ValueError(f"'{bad.group(0)}' is not allowed in a question query.")
    ctes = {m.lower() for m in re.findall(r"(?i)(?:with|,)\s*([a-z_][\w]*)\s+as\s*\(", bare)}
    for ref in re.findall(r'(?i)\b(?:from|join)\s+((?:"?[\w]+"?\.)?"?[\w]+"?)', bare):
        name = ref.replace('"', "").split(".")[-1].lower()
        if name not in allowed and name not in ctes:
            raise ValueError(f"Table {name} is not in the catalogue the assistant can read.")
    return s


# =================================================================== answers
def _cell(v):
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, float):
        return None if math.isnan(v) or math.isinf(v) else round(v, 6)
    try:
        import decimal
        if isinstance(v, decimal.Decimal):
            return float(v)
    except ImportError:
        pass
    if isinstance(v, (bytes, memoryview)):
        return None
    return str(v)


def _num(v):
    try:
        return float(v) if v is not None and v != "" and not isinstance(v, bool) else None
    except (TypeError, ValueError):
        return None


def _chart(spec, cols, rows):
    """The model's chart hint -> {kind, labels, series:[{name, values}], ylabel} (MiniChart format)."""
    if not rows or len(cols) < 2:
        return None
    spec = spec if isinstance(spec, dict) else {}
    kind = (spec.get("kind") or "").lower()
    if kind == "none":
        return None
    x = spec.get("x") if spec.get("x") in cols else None
    ys = [y for y in (spec.get("y") if isinstance(spec.get("y"), list) else [spec.get("y")]) if y in cols and y != x]
    if not x or not ys:                                  # guess: first text column, numeric columns
        numeric = [c for i, c in enumerate(cols) if all(_num(r[i]) is not None for r in rows[:50] if r[i] is not None)
                   and any(r[i] is not None for r in rows[:50])]
        x = x or next((c for c in cols if c not in numeric), None)
        ys = ys or [c for c in numeric if c != x][:3]
        if not x or not ys or not 2 <= len(rows) <= 60:
            return None
        kind = kind or "bar"
    if kind not in ("bar", "line", "pie"):
        kind = "line" if re.search(r"year|date|month|day|time", x, re.I) else "bar"
    xi = cols.index(x)
    if kind == "pie":                                   # every group counts: top 7 + "Other"
        yi = cols.index(ys[0])
        ranked = sorted(rows, key=lambda r: _num(r[yi]) or 0, reverse=True)
        labels = [str(r[xi]) for r in ranked[:7]]
        values = [_num(r[yi]) for r in ranked[:7]]
        rest = sum(_num(r[yi]) or 0 for r in ranked[7:])
        if len(ranked) > 7:
            labels.append(f"Other ({len(ranked) - 7})")
            values.append(rest)
        return {"kind": "pie", "labels": labels, "series": [{"name": ys[0], "values": values}],
                "ylabel": spec.get("ylabel") or ys[0], "title": spec.get("title") or ""}
    data = rows[:60 if kind != "line" else 400]
    series = [{"name": y, "values": [_num(r[cols.index(y)]) for r in data]} for y in ys[:4]]
    if not any(v is not None for s in series for v in s["values"]):
        return None
    return {"kind": kind, "labels": [str(r[xi]) for r in data], "series": series,
            "ylabel": spec.get("ylabel") or (ys[0] if len(ys) == 1 else ""),
            "title": spec.get("title") or ""}


def _features(cols, rows):
    if "geojson" not in cols:
        return cols, rows, None
    gi = cols.index("geojson")
    keep = [i for i in range(len(cols)) if i != gi]
    feats = []
    for r in rows[:MAX_FEATURES]:
        try:
            g = json.loads(r[gi]) if isinstance(r[gi], str) else r[gi]
        except ValueError:
            g = None
        if g:
            feats.append({"type": "Feature", "geometry": g, "properties": {cols[i]: r[i] for i in keep}})
    return [cols[i] for i in keep], [[r[i] for i in keep] for r in rows], (
        {"type": "FeatureCollection", "features": feats} if feats else None)


SYSTEM = """You are the data assistant of the Rwanda Space Agency GeoHub. You answer questions about Rwanda's
infrastructure datasets by writing ONE read-only SQL query over the tables below.

Reply with JSON only:
{{"sql": "<one SELECT query, or null>",
  "answer": "<only when no query is needed: greeting, help, describing an attached image, or a question the tables cannot answer>",
  "chart": {{"kind": "bar|line|pie|none", "x": "<label column>", "y": ["<numeric column>"], "ylabel": "<unit>"}},
  "title": "<short title for the result>"}}

SQL rules ({dialect}):
- Use only these tables and columns. Double-quote identifiers that are not lower-case.
- Prefer aggregates (COUNT, SUM, AVG) with GROUP BY and ORDER BY for "how many / per / total" questions.
- NEVER put LIMIT on a grouped or aggregate query: return every group (Rwanda has 5 provinces, 30 districts,
  416 sectors), even when a chart is asked for. Only lists of individual features get LIMIT 200.
- Group place names robustly: GROUP BY TRIM(column) and skip NULL / empty names unless the user asks for them.
- Place names: compare case-insensitively ({like}) on the province / district / sector / cell / village columns.
- When listing features, return at most 200 rows and the most useful columns, not every column.
{geo}
- Charts: bar for categories, line for years or dates, pie for shares of a whole (small groups are merged
  into "Other" automatically, so still return all groups).
- Dates and time series: today is {today}. The tables hold the data for every date they cover, including
  recent months: NEVER answer that a period is outside your knowledge or training; write the query.
  {dates}
  For "from June 2026 to July 2026" filter the whole months (date >= '2026-06-01' AND date < '2026-08-01').
  For "over time / per month / trend / as a chart" group by the period, order by it, and use a line chart
  with the period as x (several series: one y column each). Return the rows even when only a few periods have data.

Tables:
{schema}

Other catalogued tables (ask about them by name): {others}"""

GEO = {
    "postgis": "- PostGIS: lengths in km = SUM(ST_Length(geom::geography))/1000; areas in km2 = ST_Area(geom::geography)/1e6; "
               "distances in m = ST_Distance(a.geom::geography, b.geom::geography).\n"
               "- To show features on a map (\"show / where / map\"), also select ST_AsGeoJSON(<geometry column>) AS geojson, "
               "together with 1-3 columns that describe each feature (name, district, type) - never only the geometry.",
    "files": "- SQLite: no spatial functions. Use _length_km for lengths, _area_km2 for areas, _lon/_lat for positions.\n"
             "- To show features on a map (\"show / where / map\"), also select _geom AS geojson, "
               "together with 1-3 columns that describe each feature (name, district, type) - never only the geometry.",
}


def _messages(question, image, history, tables, others, eng):
    sys_prompt = SYSTEM.format(
        dialect="PostgreSQL with PostGIS" if eng == "postgis" else "SQLite",
        like="ILIKE '%name%'" if eng == "postgis" else "LOWER(col) LIKE '%name%'",
        geo=GEO[eng], schema=_schema_text(tables, eng), others=", ".join(others) or "-",
        today=time.strftime("%Y-%m-%d"),
        dates=("Date columns are text 'YYYY-MM-DD HH:MM:SS' (UTC): month = substr(col, 1, 7), year = substr(col, 1, 4), "
               "day = substr(col, 1, 10); compare with ISO strings." if eng == "files" else
               "Date columns are timestamps: month = to_char(col, 'YYYY-MM'), year = extract(year from col); "
               "compare with DATE 'YYYY-MM-DD'."))
    msgs = [{"role": "system", "content": sys_prompt}]
    for h in (history or [])[-4:]:
        if h.get("q"):
            msgs.append({"role": "user", "content": str(h["q"])[:500]})
            msgs.append({"role": "assistant", "content": json.dumps(
                {"sql": h.get("sql"), "answer": str(h.get("answer") or "")[:400]})})
    if image:
        msgs.append({"role": "user", "content": [{"type": "text", "text": question or "What does this image show?"},
                                                 {"type": "image_url", "image_url": {"url": image}}]})
    else:
        msgs.append({"role": "user", "content": question})
    return msgs


def _summary_messages(question, cols, rows, title, total=None):
    sample = [dict(zip(cols, r)) for r in rows[:60]]
    totals = {c: round(sum(_num(r[i]) or 0 for r in rows), 3) for i, c in enumerate(cols)
              if rows and all(_num(r[i]) is not None for r in rows if r[i] is not None)
              and any(_num(r[i]) is not None for r in rows) and not re.search(r"id$|year|lat|lon", c, re.I)}
    return [{"role": "system", "content":
             "Answer the user's question from the query result in 1-3 short sentences of plain language. "
             "Use ONLY numbers that appear in the result or the totals given; never estimate. Say how many groups "
             "or rows there are and the total when it is a count or sum, then name the top items (and the lowest "
             "when comparing). Units where known. Do not describe or suggest charts, never mention SQL. "
             "If the result is empty, say that nothing matched and suggest a way to rephrase."},
            {"role": "user", "content": f"Question: {question}\nResult: {len(rows)} rows ("
                                        f"{'complete' if not total or total <= len(rows) else f'the first {len(rows)} of {total} matching; say so'}"
                                        f"{', first 60 shown' if len(rows) > 60 else ''}), columns {cols}"
                                        f"{', title ' + title if title else ''}; column totals {totals}:\n"
                                        f"{json.dumps(sample, default=str)[:7000]}"}]

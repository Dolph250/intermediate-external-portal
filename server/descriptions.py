"""Catalogue descriptions as stored in OpenMetadata (HTML blocks, loose text, light Markdown)
turned into plain text, a one-paragraph summary, and labelled blocks for the dataset page.
Pure functions, used by public_api.py."""
import html
import re


def _plain(text):
    s = html.unescape(html.unescape(text or ""))
    s = re.sub(r"<br\s*/?>", " ", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
    return re.sub(r"\s+", " ", s).strip()


_DESC_BLOCK = re.compile(r"<(p|div|ul|ol|h[1-6]|blockquote)\b[^>]*>(.*?)</\1\s*>", re.S | re.I)


def _desc_line(fragment):
    """One line -> {label, text}. Understands <strong>Label:</strong> text and **Label:** text."""
    fragment = html.unescape(fragment.strip())
    m = (re.match(r"^<(strong|b)>(.*?)</\1>\s*(.*)$", fragment, flags=re.S | re.I)
         or re.match(r"^\*\*()(.+?)\*\*\s*(.*)$", fragment, flags=re.S))
    if m:
        label = re.sub(r"<[^>]+>", "", m.group(2)).strip()
        rest = m.group(3)
    else:
        label, rest = None, fragment
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", rest)).strip()
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    if label is not None:
        text = text.lstrip(":").strip()
        label = label.rstrip(":").strip()
    return {"label": label or None, "text": text} if (label or text) else None


def _desc_loose(text, out):
    """Text outside HTML blocks (or a plain/Markdown description): paragraphs, lines, '- ' lists."""
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    # a bold label in the middle of running text starts a new paragraph ("...Rwanda.<strong>Units:</strong> m")
    text = re.sub(r"(?<=[^\s\-*\u2022])[ \t]*(<(strong|b)>[^<]{1,80}:\s*</\2>|\*\*[^*\n]{1,80}:\*\*)",
                  r"\n\n\1", text)
    # a bold heading straight before a list ("<strong>Metadata summary</strong><ul>") is its own paragraph
    text = re.sub(r"(?<=\S)[ \t]*(<(strong|b)>[^<:]{1,80}</\2>)(?=\s*(?:<ul|<ol|\n|$))", r"\n\n\1\n\n", text)
    for para in re.split(r"\n\s*\n", text):
        lines = [l.strip() for l in para.split("\n") if re.sub(r"<[^>]+>", "", l).strip()]
        if not lines:
            continue
        if all(re.match(r"^[-*•]\s+", l) for l in lines):
            items = [x for x in (_desc_line(re.sub(r"^[-*•]\s+", "", l)) for l in lines) if x]
            if items:
                out.append({"type": "list", "items": items})
        else:
            got = [x for x in (_desc_line(l) for l in lines) if x]
            if got:
                out.append({"type": "p", "lines": got})



_DESC_ITEM = re.compile(r"^[-*\u2022]\s+(.*)$", re.S)
_DESC_RULE = re.compile(r"^(-{3,}|\*{3,}|_{3,})$")
_DESC_KEY = re.compile(r"^([A-Z][^:.\n]{1,48}):\s+(\S.*)$", re.S)


def _desc_tidy(blocks):
    """Collate's own Markdown editor saves '- item' lines and '---' as paragraphs:
    turn runs of '- ' lines into one list, drop rules, and read 'Label: text' list items."""
    out = []
    for b in blocks:
        if b["type"] == "p":
            for l in b["lines"]:
                whole = (f"{l['label']}: {l['text']}" if l["label"] and l["text"] else (l["label"] or l["text"] or "")).strip()
                if not l["label"] and _DESC_RULE.match(whole):
                    continue
                m = None if l["label"] else _DESC_ITEM.match(whole)
                if m:
                    item = {"label": None, "text": m.group(1).strip()}
                    if out and out[-1]["type"] == "list" and out[-1].get("_loose"):
                        out[-1]["items"].append(item)
                    else:
                        out.append({"type": "list", "items": [item], "_loose": True})
                elif out and out[-1]["type"] == "p" and out[-1].get("_from") is b:
                    out[-1]["lines"].append(l)
                else:
                    out.append({"type": "p", "lines": [l], "_from": b})
        else:
            out.append(dict(b))
    for b in out:
        b.pop("_from", None)
        b.pop("_loose", None)
        if b["type"] == "list":
            for it in b["items"]:
                m = None if it["label"] else _DESC_KEY.match(it["text"])
                if m:
                    it["label"], it["text"] = m.group(1).strip(), m.group(2).strip()
    return [b for b in out if (b["type"] == "list" and b["items"]) or (b["type"] == "p" and b["lines"])]

def _desc_blocks(value):
    """A description (HTML, plain text, Markdown or any mix) as plain-text blocks:
       [{type: 'p', lines: [{label, text}]}, {type: 'list', items: [{label, text}]}]"""
    src = value or ""
    if "&lt;" in src and "<" not in src:          # stored escaped
        src = html.unescape(src)
    out, pos = [], 0
    for m in _DESC_BLOCK.finditer(src):
        _desc_loose(src[pos:m.start()], out)
        kind, body = m.group(1).lower(), m.group(2)
        if kind in ("ul", "ol"):
            items = [x for x in (_desc_line(li) for li in re.findall(r"<li[^>]*>(.*?)</li\s*>", body, flags=re.S | re.I)) if x]
            if items:
                out.append({"type": "list", "items": items})
        elif kind.startswith("h"):
            t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", body))).strip()
            if t:
                out.append({"type": "p", "lines": [{"label": t, "text": ""}]})
        else:
            parts = re.split(r"(?i)<br\s*/?>|\n", body)
            got = [x for x in (_desc_line(p) for p in parts) if x]
            if got:
                out.append({"type": "p", "lines": got})
        pos = m.end()
    _desc_loose(src[pos:], out)
    return _desc_tidy(out)


_blocks = _desc_blocks          # name used elsewhere in this file


def _summary(text):
    """First paragraph only - for cards and slides."""
    b = _blocks(text)
    # the first real paragraph: skip headings (a lone bold/heading line with no text)
    first = next((x for x in b if x["type"] == "p" and any(l["text"] for l in x["lines"])), None)
    if not first:
        return _plain(text)
    plain = [l["text"] for l in first["lines"] if not l["label"]]
    return " ".join(plain or [l["text"] for l in first["lines"]])

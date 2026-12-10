"""The language models the assistant can use (providers, keys, calls) and reading their JSON answers.
Moved from assistant_api.py."""
import json
import os
import re
import requests
import threading
import time
from fastapi import HTTPException
from assistant_api import COOLDOWN, GPT_DAILY

LATE = ()

# The names this section defines; assistant_api re-exports them (assistant_api.<name> works).
__all__ = (
    '_providers', '_down', '_gpt_day', '_state_lock', 'LLMError', '_chain', '_chat', '_ask_models',
    '_strip_images', '_json',
)


# =================================================================== models
def _providers():
    """Every configured model, GPT first. Read at call time so ~/.geohub.env edits apply on restart."""
    e = os.environ.get
    out = {}
    if e("OPENAI_API_KEY"):
        out["openai"] = {"id": "openai", "kind": "gpt", "label": f"GPT ({e('OPENAI_MODEL', 'gpt-4o')})",
                         "base": e("OPENAI_BASE_URL", "https://api.openai.com/v1"), "key": e("OPENAI_API_KEY"),
                         "model": e("OPENAI_MODEL", "gpt-4o"), "vision": e("OPENAI_VISION_MODEL", e("OPENAI_MODEL", "gpt-4o")),
                         "timeout": 60}
    if e("GROQ_API_KEY"):
        m = e("GROQ_MODEL", "llama-3.3-70b-versatile")
        out["groq"] = {"id": "groq", "kind": "free", "label": f"Llama ({m}, Groq)",
                       "base": "https://api.groq.com/openai/v1", "key": e("GROQ_API_KEY"), "model": m,
                       "vision": e("GROQ_VISION_MODEL", "meta-llama/llama-4-scout-17b-16e-instruct"), "timeout": 60}
    if e("OPENROUTER_API_KEY"):
        m = e("OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct:free")
        out["openrouter"] = {"id": "openrouter", "kind": "free", "label": f"{m.split('/')[-1]} (OpenRouter)",
                             "base": "https://openrouter.ai/api/v1", "key": e("OPENROUTER_API_KEY"), "model": m,
                             "vision": e("OPENROUTER_VISION_MODEL", ""), "timeout": 90}
    if e("OLLAMA_URL"):
        m = e("OLLAMA_MODEL", "qwen2.5-coder:3b")
        out["ollama"] = {"id": "ollama", "kind": "free", "label": f"{m} (Ollama)",
                         "base": e("OLLAMA_URL").rstrip("/") + "/v1", "key": "ollama", "model": m,
                         "vision": e("OLLAMA_VISION_MODEL", ""), "timeout": int(e("OLLAMA_TIMEOUT", "240"))}
    order = [x.strip() for x in e("ASSISTANT_FREE", "groq,openrouter,ollama").split(",") if x.strip()]
    free = [out[k] for k in order if k in out] + [p for k, p in out.items() if p["kind"] == "free" and k not in order]
    return out.get("openai"), free


_down = {}              # provider id -> (until, why)
_gpt_day = {"day": None, "n": 0}
_state_lock = threading.Lock()


class LLMError(Exception):
    def __init__(self, provider, message, credit=False):
        super().__init__(message)
        self.provider, self.credit = provider, credit


def _chain(choice, needs_vision):
    gpt, free = _providers()
    chain = []
    if choice in ("auto", "gpt") and gpt:
        with _state_lock:
            today = time.strftime("%Y-%m-%d")
            if _gpt_day["day"] != today:
                _gpt_day.update(day=today, n=0)
            over = _gpt_day["n"] >= GPT_DAILY
        if not over:
            chain.append(gpt)
    chain += free
    now = time.time()
    live = [p for p in chain if _down.get(p["id"], (0,))[0] < now]
    chain = live or chain                       # everything cooling down: try anyway
    if needs_vision:                            # models that can read the image first
        chain = [p for p in chain if p.get("vision")] + [p for p in chain if not p.get("vision")]
    return chain


def _chat(p, messages, json_mode=True, image=False):
    """One OpenAI-compatible chat call. Raises LLMError with credit=True for quota / key problems."""
    body = {"model": p["vision"] if image and p.get("vision") else p["model"],
            "messages": messages, "temperature": 0}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    headers = {"Authorization": f"Bearer {p['key']}", "Content-Type": "application/json"}
    if p["id"] == "openrouter":
        headers.update({"HTTP-Referer": os.environ.get("PUBLIC_PORTAL_URL", "https://dolph250.github.io"),
                        "X-Title": "RSA GeoHub assistant"})
    try:
        r = requests.post(f"{p['base']}/chat/completions", json=body, headers=headers, timeout=p["timeout"])
    except requests.RequestException as e:
        raise LLMError(p, f"{p['label']} did not answer ({type(e).__name__})")
    if r.status_code == 400 and json_mode and "response_format" in r.text:
        return _chat(p, messages, json_mode=False, image=image)
    if r.status_code >= 400:
        text = r.text[:300]
        credit = r.status_code in (401, 402, 403) or "insufficient_quota" in text or "billing" in text.lower() \
            or (r.status_code == 429 and ("quota" in text.lower() or "credit" in text.lower()))
        raise LLMError(p, f"{p['label']}: HTTP {r.status_code} {text}", credit=credit)
    try:
        return r.json()["choices"][0]["message"]["content"] or ""
    except (ValueError, KeyError, IndexError):
        raise LLMError(p, f"{p['label']} sent an answer that could not be read")


def _ask_models(chain, messages, json_mode=True, image=False):
    """Try each model in turn. Returns (text, provider, notes about the ones that failed)."""
    notes = []
    for p in chain:
        if p["kind"] == "gpt":
            with _state_lock:
                _gpt_day["n"] += 1
        try:
            msgs = messages if (not image or p.get("vision")) else _strip_images(messages)
            text = _chat(p, msgs, json_mode, image=image and bool(p.get("vision")))
            return text, p, notes
        except LLMError as e:
            why = "ran out of credit or the key was refused" if e.credit else "was not available"
            notes.append(f"{p['label']} {why}")
            print(f"[assistant] {e}")
            with _state_lock:
                _down[p["id"]] = (time.time() + (COOLDOWN if e.credit else 60), str(e))
    raise HTTPException(503, "No language model is available right now. " + "; ".join(notes or [
        "Set OPENAI_API_KEY, or a free model (GROQ_API_KEY, OPENROUTER_API_KEY or OLLAMA_URL), in ~/.geohub.env."]))


def _strip_images(messages):
    out = []
    for m in messages:
        if isinstance(m.get("content"), list):
            text = " ".join(c.get("text", "") for c in m["content"] if c.get("type") == "text")
            out.append({**m, "content": text + "\n(An image was attached, but this model cannot read images.)"})
        else:
            out.append(m)
    return out


def _json(text):
    text = (text or "").strip()
    m = re.search(r"\{.*\}", text, re.S)
    try:
        return json.loads(m.group(0) if m else text)
    except ValueError:
        sql = re.search(r"```(?:sql)?\s*(.*?)```", text, re.S | re.I)
        return {"sql": sql.group(1).strip()} if sql else {"answer": text}

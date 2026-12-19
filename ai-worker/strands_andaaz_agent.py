"""AWS Strands Agents (open-source SDK) + optional Amazon Bedrock for Nani's Kitchen AI.

Strands Agents runs real agent loops (model -> @tool calls -> model) with whichever model provider is
available, always reported honestly:
  * NANI_USE_BEDROCK=true  -> strands BedrockModel (Amazon Nova; needs a Bedrock-enabled AWS account)
  * otherwise (default)    -> strands OpenAIModel on Groq (GROQ_API_KEY) and/or strands GeminiModel
                              (GEMINI_API_KEY); order from NANI_STRANDS_PROVIDERS (default "groq,gemini")
NANI_USE_STRANDS=false switches the Strands paths off. Every helper degrades to None on missing keys,
quota or network errors, so the existing Gemini/Groq/Ollama code paths keep working.

CLI:  python strands_andaaz_agent.py --status   (no model call)
      python strands_andaaz_agent.py --probe    (one real tool-using agent run)
"""

from __future__ import annotations

import base64
import json
import os
import re
import sys

_PY_DEPS = os.environ.get("NANI_PY_DEPS", r"D:\py_deps")
if os.path.isdir(_PY_DEPS) and _PY_DEPS not in sys.path:
    sys.path.append(_PY_DEPS)

DEFAULT_MODEL_ID = "global.amazon.nova-2-lite-v1:0"
_FATAL_ERRORS = ("InvalidSignatureException", "ExpiredTokenException", "UnrecognizedClientException", "AccessDeniedException")
_BEDROCK_DISABLED_REASON = ""


def is_bedrock_enabled() -> bool:
    return os.environ.get("NANI_USE_BEDROCK", "false").strip().lower() in ("1", "true", "yes", "on")


def get_model_id() -> str:
    return os.environ.get("BEDROCK_MODEL_ID", DEFAULT_MODEL_ID).strip() or DEFAULT_MODEL_ID


def get_region_name() -> str:
    return os.environ.get("AWS_REGION", "ap-south-1").strip() or "ap-south-1"


def _extract_json_dict(raw_txt: str) -> dict | None:
    txt = str(raw_txt or "").strip()
    if not txt:
        return None
    if txt.startswith("```"):
        txt = re.sub(r"^```(?:json)?\s*", "", txt)
        txt = re.sub(r"\s*```$", "", txt).strip()
    try:
        parsed = json.loads(txt)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        m = re.search(r"\{.*\}", txt, re.DOTALL)
        if m:
            try:
                parsed = json.loads(m.group(0))
                return parsed if isinstance(parsed, dict) else None
            except Exception:
                return None
    return None


def _build_converse_messages(
    messages: list[dict],
    inline_images: list[str] | None = None,
    inline_video_b64: str | None = None,
    json_mode: bool = False,
) -> list[dict]:
    """Convert plain {role, content} chat history into Bedrock Converse message blocks."""
    out = []
    normalized = messages or [{"role": "user", "content": ""}]
    last_user_idx = max((i for i, m in enumerate(normalized) if m.get("role") != "assistant"), default=len(normalized) - 1)

    for idx, msg in enumerate(normalized):
        role = "assistant" if msg.get("role") == "assistant" else "user"
        text = str(msg.get("content") or "")
        blocks = []
        if idx == last_user_idx:
            for b64_img in (inline_images or [])[:8]:
                if b64_img:
                    blocks.append({"image": {"format": "jpeg", "source": {"bytes": base64.b64decode(b64_img)}}})
            if inline_video_b64:
                raw_vid = base64.b64decode(inline_video_b64)
                if len(raw_vid) <= 18 * 1024 * 1024:
                    blocks.append({"video": {"format": "mp4", "source": {"bytes": raw_vid}}})
            if json_mode:
                text = f"{text}\n\nReturn ONLY a single valid JSON object (no markdown fences)."
        blocks.append({"text": text or " "})
        if out and out[-1]["role"] == role:
            out[-1]["content"].extend(blocks)
        else:
            out.append({"role": role, "content": blocks})
    return out


def call_bedrock_converse(
    sys_msg: str,
    messages: list[dict],
    json_mode: bool = False,
    inline_images: list[str] | None = None,
    inline_video_b64: str | None = None,
    max_tokens: int = 2048,
    temperature: float = 0.25,
) -> tuple[str | None, str]:
    """Invoke Amazon Bedrock Converse API cleanly; returns (text, source) or (None, reason)."""
    global _BEDROCK_DISABLED_REASON
    if not is_bedrock_enabled():
        return None, "bedrock-disabled"
    if _BEDROCK_DISABLED_REASON:
        return None, _BEDROCK_DISABLED_REASON

    model_id = get_model_id()
    try:
        import boto3
        from botocore.config import Config

        client = boto3.client(
            "bedrock-runtime",
            region_name=get_region_name(),
            config=Config(read_timeout=75, connect_timeout=10, retries={"max_attempts": 2}),
        )
        conv_msgs = _build_converse_messages(messages, inline_images, inline_video_b64, json_mode=json_mode)
        kwargs = {
            "modelId": model_id,
            "messages": conv_msgs,
            "inferenceConfig": {"maxTokens": max_tokens, "temperature": temperature},
        }
        if sys_msg and sys_msg.strip():
            kwargs["system"] = [{"text": sys_msg.strip()}]

        resp = client.converse(**kwargs)
        parts = resp.get("output", {}).get("message", {}).get("content", [])
        text = "\n".join(p.get("text", "") for p in parts if isinstance(p, dict) and p.get("text")).strip()
        if not text:
            return None, "bedrock-empty"
        return text, f"bedrock:{model_id}"
    except Exception as exc:  # noqa: BLE001
        err = str(exc)
        if any(code in err for code in _FATAL_ERRORS):
            _BEDROCK_DISABLED_REASON = f"bedrock-auth:{err[:120]}"
        print(f"[AWS Bedrock] Fallback triggered ({err[:160]})", flush=True)
        return None, "bedrock-error"


def call_bedrock_json(
    sys_msg: str,
    user_msg: str,
    inline_images: list[str] | None = None,
    inline_video_b64: str | None = None,
    max_tokens: int = 4096,
    temperature: float = 0.25,
) -> tuple[dict | None, str]:
    """Invoke Bedrock Nova 2 Lite expecting a JSON object response."""
    txt, src = call_bedrock_converse(
        sys_msg,
        [{"role": "user", "content": user_msg}],
        json_mode=True,
        inline_images=inline_images,
        inline_video_b64=inline_video_b64,
        max_tokens=max_tokens,
        temperature=temperature,
    )
    if not txt:
        return None, src
    parsed = _extract_json_dict(txt)
    if parsed is None:
        return None, "bedrock-invalid-json"
    return parsed, src


# =============================================================================================
# Strands Agents runtime (provider-agnostic, honest status)
# =============================================================================================
import threading
import time

_STRANDS_MOD = None
_STRANDS_ERR = ""
_GROQ_BASE_URL = "https://api.groq.com/openai/v1"


def is_strands_enabled() -> bool:
    return os.environ.get("NANI_USE_STRANDS", "true").strip().lower() not in ("0", "false", "no", "off")


class _deps_first:
    """On Windows dev boxes the Strands SDK and its model clients live in NANI_PY_DEPS and need their own
    opentelemetry / openai / google-genai versions, so that folder goes first on sys.path while they import."""

    def __enter__(self):
        self.moved = os.path.isdir(_PY_DEPS)
        if self.moved:
            while _PY_DEPS in sys.path:
                sys.path.remove(_PY_DEPS)
            sys.path.insert(0, _PY_DEPS)

    def __exit__(self, *exc):
        if self.moved:
            while _PY_DEPS in sys.path:
                sys.path.remove(_PY_DEPS)
            sys.path.append(_PY_DEPS)
        return False


def _import_strands():
    """Import the Strands SDK (and its model clients) once."""
    global _STRANDS_MOD, _STRANDS_ERR
    if _STRANDS_MOD is not None or _STRANDS_ERR:
        return _STRANDS_MOD
    with _deps_first():
        try:
            import strands  # noqa: F401
            _STRANDS_MOD = strands
        except Exception as exc:  # noqa: BLE001
            _STRANDS_ERR = f"{type(exc).__name__}: {str(exc)[:160]}"
            return None
        for mod in ("strands.models.openai", "strands.models.gemini"):
            try:
                __import__(mod)
            except Exception:  # noqa: BLE001
                pass  # that provider just stays unavailable; _build_model reports the error
    return _STRANDS_MOD


def _sdk_version() -> str:
    try:
        from importlib.metadata import version
        return version("strands-agents")
    except Exception:  # noqa: BLE001
        return ""


def _provider_order() -> list[str]:
    if is_bedrock_enabled():
        return ["bedrock"]
    raw = os.environ.get("NANI_STRANDS_PROVIDERS", "groq,gemini")
    order = [p.strip().lower() for p in raw.split(",") if p.strip()]
    keys = {"groq": "GROQ_API_KEY", "gemini": "GEMINI_API_KEY"}
    return [p for p in order if p in keys and os.environ.get(keys[p], "").strip()]


def _model_id(provider: str) -> str:
    if provider == "groq":
        return os.environ.get("NANI_STRANDS_GROQ_MODEL", "openai/gpt-oss-120b")
    if provider == "gemini":
        return os.environ.get("NANI_STRANDS_GEMINI_MODEL", "gemini-3.5-flash-lite")
    return get_model_id()


def _build_model(provider: str, max_tokens: int, temperature: float):
    with _deps_first():
        return _build_model_inner(provider, max_tokens, temperature)


def _build_model_inner(provider: str, max_tokens: int, temperature: float):
    if provider == "bedrock":
        from strands.models import BedrockModel
        return BedrockModel(model_id=get_model_id(), region_name=get_region_name(), temperature=temperature)
    if provider == "groq":
        from strands.models.openai import OpenAIModel
        return OpenAIModel(
            client_args={"api_key": os.environ["GROQ_API_KEY"], "base_url": _GROQ_BASE_URL, "timeout": 60.0, "max_retries": 1},
            model_id=_model_id("groq"),
            params={"max_tokens": max_tokens, "temperature": temperature},
        )
    if provider == "gemini":
        from strands.models.gemini import GeminiModel
        return GeminiModel(
            client_args={"api_key": os.environ["GEMINI_API_KEY"]},
            model_id=_model_id("gemini"),
            params={"max_output_tokens": max_tokens, "temperature": temperature},
        )
    raise ValueError(f"unknown provider {provider}")


def _status_path() -> str:
    base = os.environ.get("NANI_STORAGE_DIR", "").strip() or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "local-storage")
    return os.path.abspath(os.path.join(base, "strands_status.json"))


def _record_run(entry: dict) -> None:
    """Keep a small, truthful log of real Strands agent runs (read by /api/v1/sessions/aws-health)."""
    try:
        path = _status_path()
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception:  # noqa: BLE001
            data = {}
        runs = (data.get("recentRuns") or [])[-19:] + [entry]
        data["recentRuns"] = runs
        if entry.get("ok"):
            data["lastSuccess"] = entry
            data["successCount"] = int(data.get("successCount") or 0) + 1
        else:
            data["failureCount"] = int(data.get("failureCount") or 0) + 1
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except Exception:  # noqa: BLE001
        pass


def run_strands_agent(
    name: str,
    system_prompt: str,
    prompt: str,
    tools: list | None = None,
    history: list[dict] | None = None,
    max_tokens: int = 1400,
    temperature: float = 0.3,
    timeout: float = 30.0,
    tool_counter: dict | None = None,
) -> tuple[str | None, dict]:
    """Run one real Strands Agent turn (model + @tool loop). Tries the providers in order; each attempt is
    bounded by `timeout`. Returns (text, info) where info says honestly what ran; (None, info) on failure."""
    info: dict = {"agent": name, "provider": None, "model": None, "toolCalls": 0, "ok": False}
    if not is_strands_enabled():
        info["reason"] = "strands-disabled"
        return None, info
    if _import_strands() is None:
        info["reason"] = f"strands-import-failed: {_STRANDS_ERR}"
        return None, info
    from strands import Agent

    providers = _provider_order()
    if not providers:
        info["reason"] = "no-provider-key"
        return None, info
    convo = []
    for m in history or []:
        txt = str(m.get("content") or "").strip()
        if not txt:
            continue
        role = "assistant" if m.get("role") == "assistant" else "user"
        if convo and convo[-1]["role"] == role:
            convo[-1]["content"][0]["text"] += "\n" + txt
        else:
            convo.append({"role": role, "content": [{"text": txt}]})
    if convo and convo[-1]["role"] == "user":
        convo.append({"role": "assistant", "content": [{"text": "(noted)"}]})

    for prov in providers:
        t0 = time.time()
        if tool_counter is not None:
            tool_counter["n"] = 0
        box: dict = {}

        def _go():
            try:
                from strands.agent import ModelRetryStrategy
                # one quick retry only: on a throttled free-tier key it is faster to move to the next provider
                agent = Agent(model=_build_model(prov, max_tokens, temperature), tools=list(tools or []),
                              system_prompt=system_prompt, messages=[dict(m) for m in convo] or None, callback_handler=None,
                              retry_strategy=ModelRetryStrategy(max_attempts=2, initial_delay=2, max_delay=4))
                box["text"] = str(agent(prompt)).strip()
            except Exception as exc:  # noqa: BLE001
                box["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"

        th = threading.Thread(target=_go, daemon=True)
        th.start()
        th.join(timeout)
        entry = {
            "agent": name, "provider": f"strands-{prov}", "model": _model_id(prov), "sdk": _sdk_version(),
            "toolCalls": int((tool_counter or {}).get("n", 0)), "latencySec": round(time.time() - t0, 1),
            "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        if th.is_alive():
            entry.update(ok=False, error=f"timeout after {timeout:.0f}s")
        elif box.get("text"):
            entry.update(ok=True)
        else:
            entry.update(ok=False, error=box.get("error") or "empty reply")
        _record_run(entry)
        if entry["ok"]:
            info.update(provider=entry["provider"], model=entry["model"], toolCalls=entry["toolCalls"], ok=True,
                        latencySec=entry["latencySec"])
            return box["text"], info
        print(f"[Strands Agent:{name}] {prov} failed ({entry.get('error')})", file=sys.stderr, flush=True)
        info["reason"] = entry.get("error")
    return None, info


def strands_status() -> dict:
    """Honest snapshot: is the SDK importable, which provider would run, and the last real runs."""
    mod = _import_strands() if is_strands_enabled() else None
    providers = _provider_order() if mod is not None else []
    try:
        with open(_status_path(), encoding="utf-8") as fh:
            log = json.load(fh)
    except Exception:  # noqa: BLE001
        log = {}
    return {
        "enabled": is_strands_enabled(),
        "sdk": "strands-agents " + (_sdk_version() or "?") if mod is not None else None,
        "importError": _STRANDS_ERR or None,
        "active": bool(mod is not None and providers),
        "provider": f"strands-{providers[0]}" if providers else None,
        "model": _model_id(providers[0]) if providers else None,
        "fallbackProviders": [f"strands-{p}" for p in providers[1:]],
        "bedrockEnabled": is_bedrock_enabled(),
        "successCount": int(log.get("successCount") or 0),
        "failureCount": int(log.get("failureCount") or 0),
        "lastSuccess": log.get("lastSuccess"),
        "lastRun": (log.get("recentRuns") or [None])[-1],
    }



# ---------------------------------------------------------------------------------------------
# Andaaz-Se culinary archivist: aligns Nani's home measures + kitchen words with what she said
# ---------------------------------------------------------------------------------------------
ANDAAZ_SYS = (
    "You are Nani's Andaaz-Se Culinary Archivist. Nani cooks by feel and speaks Hindi/Hinglish/Marathi. "
    "For the recipe draft, find in her transcript the words she actually used for each ingredient amount "
    "(e.g. 'thoda sa ghee', 'do chammach', 'ek katori', 'swaad anusaar') and when she said them. "
    "ALWAYS use the tools: get_recipe_draft, find_in_transcript (search her real words; never invent a phrase), "
    "convert_indian_measure (the only source of numbers), get_visual_cues. Also explain Indian kitchen words she "
    "used (kadhai, tadka, khoya, bhunao...) in one short English line each. "
    "Return ONLY JSON: {\"alignments\": [{\"ingredient\": str, \"spokenPhrase\": str (exact words from the transcript), "
    "\"clip\": int|null, \"timestampSec\": number|null, \"visualCue\": str}], "
    "\"glossary\": [{\"term\": str, \"meaning\": str}]}. Skip an ingredient if she never stated an amount."
)


def align_andaaz_se_with_strands(
    transcript_rows: list[dict],
    visual_steps: list,
    dish_hint: str = "",
    recipe: dict | None = None,
    convert=None,
    timeout: float = 45.0,
) -> tuple[dict | None, dict]:
    """Run the Andaaz-Se Strands agent for one recipe. transcript_rows: [{clip, start, end, text}].
    `convert` is the deterministic measure converter (video_recipes.convert_hindi_measure).
    Returns (parsed JSON or None, run info)."""
    if _import_strands() is None:
        return None, {"ok": False, "reason": f"strands-import-failed: {_STRANDS_ERR}"}
    from strands import tool

    rows = [r for r in (transcript_rows or []) if str(r.get("text") or "").strip()]
    counter = {"n": 0}

    @tool
    def get_recipe_draft() -> dict:
        """Return the drafted recipe: title, ingredients (name, current amount, unit) and steps."""
        counter["n"] += 1
        r = recipe or {}
        return {
            "title": r.get("title") or dish_hint,
            "ingredients": [{"name": i.get("name"), "estimatedQuantity": i.get("estimatedQuantity"), "unit": i.get("unit")}
                            for i in (r.get("ingredients") or [])][:40],
            "steps": [s.get("instruction") if isinstance(s, dict) else str(s) for s in (r.get("steps") or [])][:30],
        }

    @tool
    def find_in_transcript(phrase: str) -> list:
        """Search Nani's timestamped narration for a word or phrase (e.g. 'ghee', 'chammach'). Returns matching lines."""
        counter["n"] += 1
        p = str(phrase or "").strip().lower()
        if not p:
            return []
        hits = [{"clip": r.get("clip"), "startSec": r.get("start"), "endSec": r.get("end"), "text": r.get("text")}
                for r in rows if p in str(r.get("text", "")).lower()]
        return hits[:12]

    @tool
    def convert_indian_measure(expression: str) -> dict:
        """Convert a spoken home measure ('do chammach', 'aadha kilo', 'thoda sa', 'ek katori') to standard units."""
        counter["n"] += 1
        res = convert(expression) if convert else None
        if not res:
            return {"expression": expression, "recognised": False}
        q, unit, vague = res
        return {"expression": expression, "recognised": True, "quantity": q, "unit": unit, "vague": bool(vague)}

    @tool
    def get_visual_cues() -> list:
        """Return what the camera saw (shot titles in order)."""
        counter["n"] += 1
        return [str(v) for v in (visual_steps or [])][:40]

    tools = [get_recipe_draft, find_in_transcript, convert_indian_measure, get_visual_cues]
    txt, info = run_strands_agent(
        "andaaz-se-archivist", ANDAAZ_SYS,
        f"Archive the recipe '{(recipe or {}).get('title') or dish_hint or 'Traditional Dish'}'. Use the tools, then output the JSON.",
        tools=tools, max_tokens=2500, temperature=0.1, timeout=timeout, tool_counter=counter,
    )
    return (_extract_json_dict(txt) if txt else None), info


def _probe() -> dict:
    """One small real agent run that must call a tool (used to verify a deployment)."""
    if _import_strands() is None:
        return {"ok": False, "reason": f"strands-import-failed: {_STRANDS_ERR}"}
    from strands import tool
    counter = {"n": 0}

    @tool
    def convert_indian_measure(expression: str) -> str:
        """Convert a spoken Indian home measure to standard units."""
        counter["n"] += 1
        e = expression.lower()
        if "chammach" in e or "chamach" in e:
            n = 2 if "do" in e.split() else 1
            return f"{n} tbsp"
        return "unknown"

    txt, info = run_strands_agent(
        "probe", "You convert Nani's kitchen measures. Always call the convert_indian_measure tool, then answer in one short line.",
        "How much is 'do chammach ghee'?", tools=[convert_indian_measure], max_tokens=300, timeout=40, tool_counter=counter)
    return {"reply": txt, **info}


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    if "--probe" in sys.argv:
        print("STRANDS_PROBE_JSON:" + json.dumps(_probe(), ensure_ascii=False))
    else:
        print("STRANDS_STATUS_JSON:" + json.dumps(strands_status(), ensure_ascii=False))

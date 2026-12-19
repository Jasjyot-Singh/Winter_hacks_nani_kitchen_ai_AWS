"""
Fluent Conversational AI Agent & Tool-Calling Bridge for Nani's Kitchen AI.
Unifies BOTH chatbots (Kitchen/Operator-Elder Bridge + Video Editor Assistant) behind a
multi-provider agent runtime with intent classification, tool execution, and dual-channel memory:
  1. Dify API (DIFY_API_KEY + DIFY_BASE_URL)
  2. OpenAI Chat Completions / Agents Tool Loop (OPENAI_API_KEY)
  3. Google Gemini API (GEMINI_API_KEY)
  4. Local Ollama qwen3:4b Structured Tool-and-Intent Router (think=False, format=json -> ~2s response!)
"""
import argparse
import base64
import json
import os
import re
import sys
import urllib.request
try:  # the backend runs python without PYTHONIOENCODING; keep emoji / Devanagari output from crashing
    import sys as _sys
    _sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    _sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from external_ai_providers import _deterministic_command_parse


OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")

KITCHEN_TOOLS_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "get_kitchen_snapshot",
            "description": "Read the live cloud-kitchen menu items, ingredient stock levels, low-stock alerts, and upcoming winter festivals.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "add_menu_item",
            "description": "Add a dish to Nani's cloud kitchen menu ONLY when explicitly asked to add it.",
            "parameters": {
                "type": "object",
                "properties": {
                    "dishName": {"type": "string"},
                    "priceInr": {"type": "integer"},
                    "category": {"type": "string"}
                },
                "required": ["dishName", "priceInr"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "remove_menu_item",
            "description": "Remove a dish from Nani's cloud kitchen menu when explicitly asked.",
            "parameters": {
                "type": "object",
                "properties": {"dishName": {"type": "string"}},
                "required": ["dishName"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "update_inventory_stock",
            "description": "Update an ingredient's available stock quantity after restocking or purchase.",
            "parameters": {
                "type": "object",
                "properties": {
                    "ingredientName": {"type": "string"},
                    "quantity": {"type": "number"},
                    "unit": {"type": "string"}
                },
                "required": ["ingredientName", "quantity"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "communicate_with_elder_cook",
            "description": "Ask or tell Nani / the elder cook via voice when asked to communicate with her.",
            "parameters": {
                "type": "object",
                "properties": {
                    "intent": {"type": "string", "enum": ["ask", "tell"]},
                    "messageForCook": {"type": "string"}
                },
                "required": ["intent", "messageForCook"]
            }
        }
    }
]

EDITOR_TOOLS_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "configure_and_render_video",
            "description": "Update video settings and optionally start rendering.",
            "parameters": {
                "type": "object",
                "properties": {
                    "captionStyle": {"type": "string"},
                    "musicTrack": {"type": "string"},
                    "colorLook": {"type": "string"},
                    "transition": {"type": "string"},
                    "format": {"type": "string"},
                    "speed": {"type": "number"},
                    "clipDuration": {"type": "number"},
                    "addCaptions": {"type": "boolean"},
                    "showStepBadges": {"type": "boolean"},
                    "showOutro": {"type": "boolean"},
                    "title": {"type": "string"},
                    "clipNumbers": {"type": "array", "items": {"type": "integer"}},
                    "executeRender": {"type": "boolean"}
                },
                "required": ["executeRender"]
            }
        }
    }
]


def _clean_text(text: str) -> str:
    if not text:
        return ""
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    cleaned = re.sub(r"^.*?</think>", "", cleaned, flags=re.DOTALL)
    return cleaned.strip()


def _detect_ollama_model() -> str | None:
    try:
        tags = json.loads(urllib.request.urlopen(f"{OLLAMA_URL}/api/tags", timeout=1.5).read().decode("utf-8"))
        models = [m.get("name", "") for m in tags.get("models", [])]
        for pref in ["qwen3", "qwen2.5", "llama3"]:
            for m in models:
                if pref in m.lower():
                    return m
        return models[0] if models else None
    except Exception:
        return None


def _run_tool_handler(domain: str, tool_name: str, args: dict, state: dict) -> str:
    if domain == "kitchen":
        if tool_name in ("get_kitchen_snapshot", "none", ""):
            return json.dumps({
                "menu": state.get("menu", []),
                "inventory": state.get("inventory", []),
                "festivals": state.get("festivals", [])
            })
        elif tool_name in ("add_menu_item", "add_menu"):
            dish = str(args.get("dishName") or args.get("name") or "").strip()
            price = int(args.get("priceInr") or args.get("price") or 220)
            cat = str(args.get("category", "Winter Special"))
            if dish:
                state["pendingMutations"].append({"type": "ADD_MENU", "name": dish, "priceInr": price, "category": cat})
                return json.dumps({"ok": True, "added": dish, "priceInr": price})
            return json.dumps({"ok": False, "error": "Missing dishName"})
        elif tool_name in ("remove_menu_item", "remove_menu"):
            dish = str(args.get("dishName") or args.get("name") or "").strip()
            if dish:
                state["pendingMutations"].append({"type": "REMOVE_MENU", "name": dish})
                return json.dumps({"ok": True, "removed": dish})
            return json.dumps({"ok": False, "error": "Missing dishName"})
        elif tool_name in ("update_inventory_stock", "update_stock"):
            ing = str(args.get("ingredientName") or args.get("ingredient") or "").strip()
            qty = float(args.get("quantity", 1.0))
            unit = str(args.get("unit", ""))
            if ing:
                state["pendingMutations"].append({"type": "UPDATE_STOCK", "ingredient": ing, "quantity": qty, "unit": unit})
                return json.dumps({"ok": True, "ingredient": ing, "quantity": qty})
            return json.dumps({"ok": False, "error": "Missing ingredientName"})
        elif tool_name in ("communicate_with_elder_cook", "ask_elder", "tell_elder"):
            intent = str(args.get("intent") or ("tell" if tool_name == "tell_elder" else "ask"))
            msg = str(args.get("messageForCook") or args.get("message") or "").strip()
            if msg:
                state["pendingMutations"].append({"type": "VOICE_BRIDGE", "intent": intent, "message": msg})
                return json.dumps({"ok": True, "status": "SPOKEN_TO_ELDER_COOK", "spokenPrompt": msg})
            return json.dumps({"ok": False, "error": "Empty messageForCook"})
        elif tool_name == "get_cook_voice_history":
            return json.dumps({
                "elderVoiceTranscripts": state.get("cookVoiceLog", []),
                "savedRecipesSummary": state.get("recipesSummary", [])
            })
    else:
        if tool_name in ("configure_and_render_video", "render_video", "update_settings"):
            cfg = state["currentConfig"]
            for k in [
                "stylePreset", "captionStyle", "captionAnimation", "captionColor",
                "captionHighlightColor", "captionBgColor", "captionFontSize", "captionPosition",
                "musicTrack", "colorLook", "transition", "format", "title"
            ]:
                if isinstance(args.get(k), str) and args[k].strip():
                    cfg[k] = args[k].strip()
            for k in ["addCaptions", "showStepBadges", "showOutro", "smartSequence"]:
                if isinstance(args.get(k), bool):
                    cfg[k] = args[k]
            if args.get("speed") is not None:
                cfg["speed"] = max(0.85, min(1.25, float(args["speed"])))
            if args.get("clipDuration") is not None:
                cfg["clipDuration"] = max(2.0, min(4.5, float(args["clipDuration"])))
            if args.get("targetDurationSec") is not None:
                cfg["targetDurationSec"] = max(4.0, min(45.0, float(args["targetDurationSec"])))
            nums = args.get("clipNumbers")
            avail = state.get("availableClips", [])
            if isinstance(nums, list) and nums and avail:
                picked = []
                for n in nums:
                    if isinstance(n, int) and 1 <= n <= len(avail):
                        cid = avail[n - 1].get("id")
                        if cid and cid not in picked:
                            picked.append(cid)
                if picked:
                    state["selectedClipIds"] = picked
            if isinstance(args.get("executeRender"), bool):
                state["shouldExecuteEdit"] = args["executeRender"]
            return json.dumps({"ok": True, "updatedConfig": cfg, "willRenderNow": state["shouldExecuteEdit"]})
    return json.dumps({"ok": True})


def _build_kitchen_json_messages(user_message: str, history: list, state: dict) -> list:
    snapshot = {
        "menu": state.get("menu", []),
        "inventory": state.get("inventory", []),
        "elderVoiceChannel": state.get("cookVoiceLog", [])[-5:],
        "savedRecipes": state.get("recipesSummary", []),
        "festivals": state.get("festivals", []),
    }
    sys_prompt = (
        "You are Nani's Kitchen AI — a warm, fluent conversational assistant and intelligent bridge between an operator and Nani (the elder cook).\n"
        "You keep TWO conversation streams strictly separate: [Operator Chat] vs [Nani's Voice Channel].\n"
        "Respond ONLY with valid JSON matching:\n"
        "{\"intent\":\"DISCUSS|HISTORY_CHECK|VOICE_BRIDGE|ACTION\","
        "\"tool\":\"none|add_menu|remove_menu|update_stock|ask_elder|tell_elder\","
        "\"args\":{},"
        "\"reply\":\"warm, natural, human-sounding reply (2-3 crisp sentences)\"}\n"
        "STRICT INTENT RULES:\n"
        "- In inventory data, `lowStock: true` ALWAYS means that ingredient IS running low and needs restocking.\n"
        "- If user says 'don't tell / don't add / just explain / what do you think' or asks a question about stock/menu/past chat -> intent='DISCUSS' or 'HISTORY_CHECK', tool='none'. NEVER trigger mutations on negative/hypothetical statements.\n"
        "- If user says 'Ask Nani...' or 'Tell Nani...' -> intent='VOICE_BRIDGE', tool='ask_elder' or 'tell_elder', args={'intent':'ask'|'tell','messageForCook':'warm polite sentence addressed to Nani'}, AND set `reply` as a confirmation spoken back to the operator (e.g., \"I've asked Nani whether she added enough ghee today and will share her answer.\").\n"
        "- If user genuinely says 'Add X at ₹Y' -> tool='add_menu', args={'dishName':'X','priceInr':Y}.\n"
        "- If user genuinely says 'Remove X' -> tool='remove_menu', args={'dishName':'X'}.\n"
        "- If user says 'Update/bought X to N kg' -> tool='update_stock', args={'ingredientName':'X','quantity':N}.\n"
        f"LIVE DATA: {json.dumps(snapshot)}"
    )
    msgs = [{"role": "system", "content": sys_prompt}]
    for h in (history or [])[-8:]:
        role = "user" if h.get("sender") in ("user", "operator") else "assistant"
        txt = str(h.get("text", "")).strip()
        if txt:
            msgs.append({"role": role, "content": txt})
    msgs.append({"role": "user", "content": user_message})
    return msgs


def _build_editor_json_messages(user_message: str, history: list, state: dict) -> list:
    ctx = {
        "clips": [{"number": i + 1, "id": c.get("id"), "title": c.get("title")} for i, c in enumerate(state.get("availableClips", [])[:12])],
        "currentConfig": state.get("currentConfig", {}),
        "validOptions": {
            "stylePreset": ["energetic", "cinematic", "cozy_vlog", "aesthetic", "documentary", "traditional"],
            "captionStyle": ["karaoke_gold", "clean_pill", "neon_pop", "classic_white", "terracotta_bold", "custom"],
            "captionAnimation": ["karaoke_pop", "bounce_up", "typewriter", "slide_in", "zoom_punch", "glow_pulse", "word_flash"],
            "captionColor": "Any hex like #FFFFFF, #FDE047, #38BDF8, #FB7185, #4ADE80",
            "captionHighlightColor": "Any hex like #FBBF24, #22D3EE, #F43F5E, #A3E635",
            "captionBgColor": "Any hex like #0F172A, #EA580C, #7C3AED, or 'none'",
            "captionFontSize": ["small", "medium", "large"],
            "captionPosition": ["bottom", "middle", "top"],
            "musicTrack": ["warm_acoustic", "upbeat_festive", "calm_lofi", "traditional_sitar", "none"],
            "colorLook": ["warm_golden", "vibrant_pop", "vintage_film", "crisp_bright", "cinematic"],
            "transition": ["auto_mix", "zoomin", "smoothleft", "slideup", "dissolve", "fade", "wipeleft", "circleopen"],
            "editMode": ["quick_reel", "full_story", "chaptered_long"],
            "format": ["VERTICAL_9_16", "HORIZONTAL_16_9", "SQUARE_1_1"]
        }
    }
    sys_prompt = (
        "You are Nani's AI Video Director — a warm, fluent, conversational video-editing assistant.\n"
        "Respond ONLY with valid JSON:\n"
        "{\"intent\":\"DISCUSS|RENDER\","
        "\"executeRender\":true|false,"
        "\"configPatch\":{\"stylePreset\":...,\"captionStyle\":...,\"captionAnimation\":...,\"captionColor\":...,\"captionHighlightColor\":...,\"captionBgColor\":...,\"captionFontSize\":...,\"captionPosition\":...,\"musicTrack\":...,\"colorLook\":...,\"transition\":...,\"format\":...,\"speed\":...,\"clipDuration\":...,\"targetDurationSec\":...,\"addCaptions\":...,\"showStepBadges\":...,\"showOutro\":...,\"smartSequence\":...,\"title\":...},"
        "\"clipNumbers\":[],"
        "\"reply\":\"warm, human-sounding 2-sentence answer\"}\n"
        "RULES:\n"
        "- If user asks a question, wants suggestions, asks about history, or says 'don't edit yet / wait / without rendering' -> intent='DISCUSS', executeRender=false, configPatch={}.\n"
        "- Whenever user instructs to use, change, apply, make, edit, or render a style/music/caption/color/clip (without saying 'don't edit yet') -> intent='RENDER', executeRender=true, putting ONLY changed fields in configPatch!\n"
        f"CONTEXT: {json.dumps(ctx)}"
    )
    msgs = [{"role": "system", "content": sys_prompt}]
    for h in (history or [])[-8:]:
        role = "user" if h.get("sender") in ("user", "operator") else "assistant"
        txt = str(h.get("text", "")).strip()
        if txt:
            msgs.append({"role": role, "content": txt})
    msgs.append({"role": "user", "content": user_message})
    return msgs


def _try_ollama_json_agent(domain: str, user_message: str, history: list, state: dict) -> tuple[str | None, str]:
    model = _detect_ollama_model()
    if not model:
        return None, "none"
    try:
        msgs = _build_kitchen_json_messages(user_message, history, state) if domain == "kitchen" else _build_editor_json_messages(user_message, history, state)
        payload = {
            "model": model,
            "think": False,
            "format": "json",
            "stream": False,
            "keep_alive": "15m",
            "options": {"num_predict": 320, "num_ctx": 3072, "temperature": 0.25},
            "messages": msgs,
        }
        req = urllib.request.Request(
            f"{OLLAMA_URL}/api/chat",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        resp = json.loads(urllib.request.urlopen(req, timeout=22).read().decode("utf-8"))
        raw_content = _clean_text(resp.get("message", {}).get("content", ""))
        m = re.search(r"\{.*\}", raw_content, re.DOTALL)
        if not m:
            return (raw_content or None), f"ollama:{model}"
        data = json.loads(m.group(0))

        if domain == "kitchen":
            tool = str(data.get("tool", "none")).strip().lower()
            args = data.get("args") if isinstance(data.get("args"), dict) else {}
            if tool and tool != "none":
                _run_tool_handler("kitchen", tool, args, state)
        else:
            patch = data.get("configPatch") if isinstance(data.get("configPatch"), dict) else {}
            patch["executeRender"] = bool(data.get("executeRender", False))
            if isinstance(data.get("clipNumbers"), list):
                patch["clipNumbers"] = data["clipNumbers"]
            _run_tool_handler("video_editor", "configure_and_render_video", patch, state)

        reply = str(data.get("reply", "")).strip()
        return (reply or None), f"ollama:{model}"
    except Exception:
        return None, "none"


def _try_dify(domain: str, user_message: str, state: dict) -> str | None:
    dify_key = os.environ.get("DIFY_API_KEY")
    dify_url = os.environ.get("DIFY_BASE_URL", "https://api.dify.ai/v1").rstrip("/")
    if not dify_key:
        return None
    try:
        payload = {
            "inputs": {
                "domain": domain,
                "context_json": json.dumps({
                    "menu": state.get("menu", []),
                    "inventory": state.get("inventory", []),
                    "currentConfig": state.get("currentConfig", {}),
                })
            },
            "query": user_message,
            "response_mode": "blocking",
            "user": "nani_kitchen_operator"
        }
        req = urllib.request.Request(
            f"{dify_url}/chat-messages",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Authorization": f"Bearer {dify_key}", "Content-Type": "application/json"},
        )
        resp = json.loads(urllib.request.urlopen(req, timeout=12).read().decode("utf-8"))
        return resp.get("answer", "").strip() or None
    except Exception:
        return None


def _try_openai_tools(domain: str, user_message: str, history: list, state: dict) -> tuple[str | None, str]:
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        return None, "none"
    model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
    tools = KITCHEN_TOOLS_SCHEMA if domain == "kitchen" else EDITOR_TOOLS_SCHEMA
    msgs = _build_kitchen_json_messages(user_message, history, state) if domain == "kitchen" else _build_editor_json_messages(user_message, history, state)
    # Remove JSON-format restriction when using real OpenAI function calling
    msgs[0]["content"] = (
        "You are Nani's Kitchen AI — fluent, warm, respectful assistant & voice-bridge. "
        "Keep Operator chat and Nani's voice session separate. Only call tools when genuinely instructed."
        if domain == "kitchen" else
        "You are Nani's AI Video Director. Answer naturally and only call configure_and_render_video when editing is requested."
    )
    try:
        for _ in range(3):
            req = urllib.request.Request(
                "https://api.openai.com/v1/chat/completions",
                data=json.dumps({"model": model, "messages": msgs, "tools": tools}).encode("utf-8"),
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            )
            resp = json.loads(urllib.request.urlopen(req, timeout=15).read().decode("utf-8"))
            msg = resp["choices"][0]["message"]
            tcs = msg.get("tool_calls") or []
            if tcs:
                msgs.append(msg)
                for tc in tcs:
                    fn = tc["function"]
                    args = json.loads(fn.get("arguments") or "{}")
                    out = _run_tool_handler(domain, fn["name"], args, state)
                    msgs.append({"role": "tool", "tool_call_id": tc["id"], "content": out})
                continue
            txt = (msg.get("content") or "").strip()
            if txt:
                return txt, f"openai:{model}"
    except Exception:
        pass
    return None, "none"


def run_agent_turn(inp: dict) -> dict:
    domain = inp.get("domain", "kitchen")
    user_message = str(inp.get("message", "")).strip()
    history = inp.get("history", [])

    state = {
        "menu": inp.get("menu", []),
        "inventory": inp.get("inventory", []),
        "cookVoiceLog": inp.get("cookVoiceLog", []),
        "recipesSummary": inp.get("recipesSummary", []),
        "festivals": inp.get("festivals", []),
        "availableClips": inp.get("availableClips", []),
        "currentConfig": dict(inp.get("currentConfig") or {}),
        "selectedClipIds": inp.get("selectedClipIds"),
        "shouldExecuteEdit": False,
        "pendingMutations": [],
    }

    if domain == "video_editor":
        cfg_defaults = {
            "captionStyle": "karaoke_gold",
            "captionAnimation": "karaoke_pop",
            "captionColor": "",
            "captionHighlightColor": "",
            "captionBgColor": "",
            "captionFontSize": "medium",
            "captionPosition": "bottom",
            "musicTrack": "warm_acoustic",
            "colorLook": "warm_golden",
            "transition": "auto_mix",
            "clipDuration": 3.0,
            "speed": 1.0,
            "showStepBadges": True,
            "showOutro": True,
            "addCaptions": True,
            "format": "VERTICAL_9_16",
            "title": "Nani's Kitchen Special",
        }
        for k, v in cfg_defaults.items():
            state["currentConfig"].setdefault(k, v)

    provider_used = "local_fallback"
    reply = None

    # 0. Nani's multilingual kitchen assistant (live data + internet trend research + fluent LLM)
    if domain == "kitchen":
        try:
            import kitchen_assistant
            ka = kitchen_assistant.answer(inp)
        except Exception:
            ka = None
        if ka and ka.get("reply"):
            return {
                "reply": ka["reply"],
                "providerUsed": ka["providerUsed"],
                "pendingMutations": ka.get("pendingMutations", []),
                "appliedConfig": state["currentConfig"],
                "selectedClipIds": state["selectedClipIds"],
                "shouldExecuteEdit": False,
                "language": ka.get("language"),
                "toolsUsed": ka.get("toolsUsed"),
                "timings": ka.get("timings"),
                "strandsAgent": ka.get("strandsAgent"),
            }

    # 0b. Nani's AI Video Director (fluent, validated, can research the internet and fetch fonts)
    if domain == "video_editor":
        try:
            import video_director
            vd = video_director.direct({**inp, "currentConfig": state["currentConfig"]})
        except Exception as e:  # noqa: BLE001
            print("video_director failed:", e, file=sys.stderr)
            vd = None
        if vd and vd.get("reply"):
            return {
                "reply": vd["reply"], "providerUsed": vd["providerUsed"], "pendingMutations": [],
                "appliedConfig": vd["appliedConfig"], "selectedClipIds": vd["selectedClipIds"],
                "shouldExecuteEdit": vd["shouldExecuteEdit"], "configPatch": vd.get("configPatch"),
                "language": vd.get("language"), "researchUsed": vd.get("researchUsed"), "timings": vd.get("timings"),
            }

    # 1. Optional Dify Chatflow
    if os.environ.get("DIFY_API_KEY"):
        reply = _try_dify(domain, user_message, state)
        if reply:
            provider_used = "dify"

    # 2. Optional OpenAI Function-Calling Agent
    if not reply and os.environ.get("OPENAI_API_KEY"):
        reply, prov = _try_openai_tools(domain, user_message, history, state)
        if reply:
            provider_used = prov

    # 3. Local Ollama Structured Agent Router (~2s latency)
    if not reply:
        reply, prov = _try_ollama_json_agent(domain, user_message, history, state)
        if reply:
            provider_used = prov

    # 4. Deterministic fallback if all LLMs unavailable
    if not reply:
        if domain == "video_editor":
            det = _deterministic_command_parse(user_message, state["availableClips"], state["currentConfig"])
            state["currentConfig"] = det["appliedConfig"]
            if det.get("selectedClipIds"):
                state["selectedClipIds"] = det["selectedClipIds"]
            low = user_message.lower()
            is_discussion = any(w in low for w in ["don't edit", "dont edit", "wait", "suggest", "which", "what ", "how ", "?"])
            state["shouldExecuteEdit"] = False if is_discussion else det["shouldExecuteEdit"]
            reply = (
                "Right now you can mix 5 caption styles, 4 music tracks (plus Voice Only), 5 color looks, and 8 transitions. Just tell me what vibe you'd like!"
                if is_discussion else det["assistantReply"]
            )
        else:
            reply = "Namaste Nani! I'm keeping an eye on your live kitchen menu, stock, and cooking voice notes. How can I help?"

    return {
        "reply": reply,
        "providerUsed": provider_used,
        "pendingMutations": state["pendingMutations"],
        "appliedConfig": state["currentConfig"],
        "selectedClipIds": state["selectedClipIds"],
        "shouldExecuteEdit": state["shouldExecuteEdit"],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-b64", required=True)
    args = parser.parse_args()
    inp = json.loads(base64.b64decode(args.input_b64).decode("utf-8"))
    out = run_agent_turn(inp)
    print("AGENT_RESULT_JSON:" + json.dumps(out))

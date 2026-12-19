"""
Nani's Kitchen Assistant - fluent, multilingual business chatbot for Nani's cloud kitchen.

Turn pipeline:
  1. PLAN    - a small fast LLM call (JSON) decides: reply language, which tools to run, and any
               explicit actions (add/remove dish, update stock, message to the cook). Keyword
               fallback if no LLM answers.
  2. TOOLS   - live backend data (menu, stock, recipes, festivals) + keyless internet trend
               research (YouTube momentum, Google/YouTube autocomplete), run in parallel.
  3. ANSWER  - a fluent LLM (Gemini -> Groq gpt-oss-120b -> gpt-oss-20b -> Ollama) writes a warm,
               specific reply in Nani's language & script, grounded in the tool results.
Every answer is generated for the actual question - there are no canned reply templates except a
last-resort message when every model is unreachable.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import trend_research as tr

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GEMINI_MODELS = ["gemini-3.5-flash", "gemini-3.5-flash-lite"]
_DEAD: dict = {}  # provider -> unix time until which it is skipped (429 / quota)

LANG_NAMES = {
    "en": "English", "hi": "Hindi (Devanagari script)", "hinglish": "Hinglish (Hindi written in Roman letters, mixed with English)",
    "pa": "Punjabi (Gurmukhi script)", "pa_roman": "Punjabi written in Roman letters", "mr": "Marathi", "gu": "Gujarati",
    "bn": "Bengali", "ta": "Tamil", "te": "Telugu", "ur": "Urdu",
}

FESTIVALS_BUILTIN = [
    ("Christmas", "2026-12-25"), ("New Year", "2027-01-01"), ("Lohri", "2027-01-13"),
    ("Makar Sankranti / Pongal", "2027-01-14"), ("Republic Day", "2027-01-26"),
]


# ------------------------------------------------------------------------------------------
# LLM providers
# ------------------------------------------------------------------------------------------
def _post(url: str, body: dict, headers: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json", **headers})
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8"))


def _alive(name: str) -> bool:
    return _DEAD.get(name, 0) < time.time()


def _mark_dead(name: str, err: Exception, secs: float = 60.0):
    if "429" in str(err) or "quota" in str(err).lower() or "RESOURCE_EXHAUSTED" in str(err):
        _DEAD[name] = time.time() + secs


def _gemini(model: str, system: str, messages: list, json_mode: bool, timeout: float, max_tokens: int = 1400) -> str | None:
    key = os.environ.get("GEMINI_API_KEY")
    if not key or not _alive(model):
        return None
    contents = [{"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]} for m in messages]
    body = {"systemInstruction": {"parts": [{"text": system}]}, "contents": contents,
            "generationConfig": {"temperature": 0.6 if not json_mode else 0.1, "maxOutputTokens": max_tokens}}
    if json_mode:
        body["generationConfig"]["responseMimeType"] = "application/json"
    try:
        r = _post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}", body, {}, timeout)
        parts = r["candidates"][0]["content"]["parts"]
        return "".join(p.get("text", "") for p in parts).strip() or None
    except Exception as e:  # noqa: BLE001
        _mark_dead(model, e, 600)
        return None


def _groq(model: str, system: str, messages: list, json_mode: bool, timeout: float, max_tokens: int = 1200) -> str | None:
    key = os.environ.get("GROQ_API_KEY")
    if not key or not _alive(model):
        return None
    body = {"model": model, "messages": [{"role": "system", "content": system}] + messages,
            "temperature": 0.6 if not json_mode else 0.1, "max_tokens": max_tokens}
    if "gpt-oss" in model:
        body["reasoning_effort"] = "low"
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    try:
        r = _post(GROQ_URL, body, {"Authorization": f"Bearer {key}", "User-Agent": "curl/8.5.0"}, timeout)
        txt = (r["choices"][0]["message"].get("content") or "").strip()
        return re.sub(r"(?s)<think>.*?</think>", "", txt).strip() or None
    except Exception as e:  # noqa: BLE001
        _mark_dead(model, e, 30)
        return None


def _ollama(system: str, messages: list, json_mode: bool, timeout: float) -> str | None:
    try:
        url = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
        body = {"model": "qwen3:4b", "messages": [{"role": "system", "content": system}] + messages, "stream": False, "think": False}
        if json_mode:
            body["format"] = "json"
        r = _post(f"{url}/api/chat", body, {}, timeout)
        return re.sub(r"(?s)<think>.*?</think>", "", r["message"]["content"]).strip() or None
    except Exception:
        return None


def llm(system: str, messages: list, json_mode: bool = False, fast: bool = False, max_tokens: int | None = None,
        timeout: float | None = None) -> tuple[str | None, str]:
    """Fluent text (or JSON) from Bedrock Nova (when NANI_USE_BEDROCK=true) or Gemini/Groq/Ollama."""
    try:
        from strands_andaaz_agent import call_bedrock_converse
        out, src = call_bedrock_converse(
            system,
            messages,
            json_mode=json_mode,
            max_tokens=max_tokens or (700 if fast else 1400),
            temperature=0.1 if json_mode else 0.55,
        )
        if out:
            return out, src
    except Exception:
        pass
    order = []
    if fast:
        order += [("groq", "openai/gpt-oss-20b"), ("gemini", "gemini-3.5-flash-lite"), ("groq", "openai/gpt-oss-120b")]
    else:
        order += [("gemini", "gemini-3.5-flash"), ("groq", "openai/gpt-oss-120b"), ("gemini", "gemini-3.5-flash-lite"),
                  ("groq", "openai/gpt-oss-20b")]
    for prov, model in order:
        if prov == "gemini":
            out = _gemini(model, system, messages, json_mode, timeout=timeout or (14 if not fast else 8), max_tokens=max_tokens or 1400)
        else:
            out = _groq(model, system, messages, json_mode, timeout=timeout or (18 if not fast else 8), max_tokens=max_tokens or (700 if fast else 1200))
        if out:
            return out, f"{prov}:{model}"
    out = _ollama(system, messages, json_mode, timeout=25)
    return (out, "ollama:qwen3:4b") if out else (None, "none")


def _json(txt: str | None) -> dict | None:
    if not txt:
        return None
    try:
        return json.loads(txt)
    except Exception:
        m = re.search(r"\{.*\}", txt, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except Exception:
                return None
    return None


# ------------------------------------------------------------------------------------------
# Language
# ------------------------------------------------------------------------------------------
def detect_script_language(text: str) -> str | None:
    if re.search(r"[਀-੿]", text):
        return "pa"
    if re.search(r"[ऀ-ॿ]", text):
        return "hi"
    if re.search(r"[؀-ۿ]", text):
        return "ur"
    return None


HINGLISH_HINTS = {"kya", "hai", "hain", "mujhe", "batao", "bataiye", "kaun", "kaunsa", "kitna", "kitni", "karna", "karu", "karun",
                  "chahiye", "accha", "achha", "nahi", "haan", "beta", "kuch", "kaise", "abhi", "aaj", "kal", "sardi", "sardiyon",
                  "mera", "meri", "mere", "humein", "bana", "banau", "banaun", "dukaan", "maal", "khatam", "zyada", "jyada", "thoda", "ji", "kyun", "kyu", "kyon", "mat", "daalo", "dalo", "bikegi", "bikega", "bikenge", "woh", "wo", "yeh", "ye", "toh", "bas", "hi", "kuchh", "sabse", "wala", "wali", "lagta", "chalega", "chalegi", "bhi"}
PUNJABI_ROMAN_HINTS = {"ki", "haal", "tusi", "tuhanu", "menu", "mainu", "kiven", "kidan", "karaan", "kara", "chahida", "hega", "nahin",
                       "sanu", "assi", "dasso", "daso", "bana", "pinni", "saag", "vich", "hun", "kinna", "kinne", "ohna", "kithe"}


def guess_language(text: str) -> str:
    sc = detect_script_language(text)
    if sc:
        return sc
    toks = set(re.findall(r"[a-z]+", text.lower()))
    pa = len(toks & PUNJABI_ROMAN_HINTS - {"bana", "saag", "ki", "menu"})
    hi = len(toks & HINGLISH_HINTS)
    if pa >= 2 and pa >= hi:
        return "pa_roman"
    if hi >= 2:
        return "hinglish"
    return "en"


# ------------------------------------------------------------------------------------------
# Planner
# ------------------------------------------------------------------------------------------
PLANNER_SYS = (
    "You route messages for an assistant that helps Nani (an elderly Indian lady) run her home cloud kitchen.\n"
    "Return ONLY JSON: {\"language\":\"en|hi|hinglish|pa|pa_roman|mr|gu|bn|ta|te|ur\",\"tools\":[...],"
    "\"seasonTopics\":[...],\"searchQuery\":\"\",\"dishes\":[...],\"actions\":[...]}\n"
    "language = the language/script Nani wrote in (Roman-letter Hindi = hinglish, Roman Punjabi = pa_roman), OR the one she asks "
    "for ('reply in Punjabi' -> pa). If she earlier asked for a language and this message does not change it, keep that one.\n"
    "tools (choose all that help, or none for small talk):\n"
    "  menu_trends - rank her CURRENT menu dishes by internet popularity / what to stock or push more\n"
    "  seasonal_trends - what dishes are trending now for winter / upcoming festivals / what NEW items to add (fill seasonTopics, e.g. [\"winter\",\"lohri\"])\n"
    "  dish_research - internet popularity of specific dishes she names (fill dishes)\n"
    "  web_research - prices, market rates, competitors, suppliers, food news, how-to or ANY question needing current internet "
    "facts (fill searchQuery: short English web query, add a city if she mentions one)\n"
    "  kitchen_data - her menu, stock levels, low stock, recipes, festival calendar (include for anything about stock/menu/what to buy)\n"
    "actions ONLY when she clearly instructs a change (never for questions, maybes or 'don't'):\n"
    "  {\"type\":\"ADD_MENU\",\"name\":\"...\",\"priceInr\":int,\"category\":\"...\"} | {\"type\":\"REMOVE_MENU\",\"name\":\"...\"} |"
    " {\"type\":\"UPDATE_STOCK\",\"ingredient\":\"...\",\"quantity\":number,\"unit\":\"kg|g|l|ml|pcs\"} |"
    " {\"type\":\"VOICE_BRIDGE\",\"intent\":\"ask|tell\",\"message\":\"...\"}"
)


def plan_turn(message: str, history: list, pref_lang: str | None) -> dict:
    recent = [f"{'Nani' if h.get('sender') == 'user' else 'Assistant'}: {str(h.get('text', ''))[:160]}" for h in history[-6:]]
    user = (f"Earlier language preference: {pref_lang or 'none'}\nRecent conversation:\n" + "\n".join(recent) +
            f"\n\nNEW MESSAGE: {message}")
    res = _json(llm(PLANNER_SYS, [{"role": "user", "content": user}], json_mode=True, fast=True)[0])
    if not isinstance(res, dict):
        res = {}
    low = message.lower()
    tools = set(t for t in (res.get("tools") or []) if isinstance(t, str))
    # keyword safety net (planner unavailable or too timid)
    if not res:
        if any(w in low for w in ("trend", "popular", "stock", "rank", "best sell", "zyada", "jyada", "demand")):
            tools |= {"menu_trends", "kitchen_data"}
        if any(w in low for w in ("winter", "sardi", "festival", "tyohar", "lohri", "christmas", "new year", "sankranti", "add new", "naya")):
            tools |= {"seasonal_trends", "kitchen_data"}
        if any(w in low for w in ("stock", "khatam", "inventory", "low", "maal", "out of")):
            tools.add("kitchen_data")
    dishes_l = [str(x) for x in (res.get("dishes") or []) if x]
    if dishes_l and not tools & {"dish_research", "seasonal_trends", "menu_trends"} and re.search(
            r"\b(why|kyun|kyu|kyon|bik|sell|trend|popular|demand|chalega|chalegi)", low):
        tools.add("dish_research")
    explicit_now = explicit_language_request(message)
    script_lang = detect_script_language(message)
    if explicit_now:
        lang = explicit_now
    elif pref_lang:
        lang = pref_lang                      # she asked for a language earlier: keep it
    elif script_lang:
        lang = script_lang                    # Devanagari -> Hindi, Gurmukhi -> Punjabi
    else:
        lang = str(res.get("language") or "").strip().lower()
        g = guess_language(message)
        if g in ("hinglish", "pa_roman"):
            lang = g
        elif g == "en" and lang in ("hi", "hinglish", "pa", "pa_roman", ""):
            lang = "en"                       # plain English message -> English reply
            prev = next((guess_language(str(h.get("text") or "")) for h in reversed(history or [])
                         if h.get("sender") == "user" and h.get("text")), "en")
            if prev in ("hinglish", "pa_roman") and len(message.split()) <= 6 and \
                    not re.search(r"\b(the|is|are|what|how|why|should|can|please|price|stock)\b", message.lower()):
                lang = prev                   # short ambiguous follow-up: stay in her language
        if lang == "hi":
            lang = "hinglish"                 # Roman letters in -> Roman letters out
        if lang == "pa":
            lang = "pa_roman"
        if lang not in LANG_NAMES:
            lang = g
    return {"language": lang, "tools": sorted(tools), "seasonTopics": [str(x) for x in (res.get("seasonTopics") or [])][:4],
            "searchQuery": str(res.get("searchQuery") or "")[:80], "dishes": [str(x) for x in (res.get("dishes") or [])][:5],
            "actions": [a for a in (res.get("actions") or []) if isinstance(a, dict) and a.get("type")][:4]}


# ------------------------------------------------------------------------------------------
# Tools
# ------------------------------------------------------------------------------------------
def _festival_calendar(state: dict) -> list:
    today = _dt.date.today()
    seen, out = set(), []
    for f in (state.get("festivals") or []):
        try:
            d = _dt.date.fromisoformat(str(f.get("date")))
        except Exception:
            continue
        seen.add(str(f.get("name")).lower())
        out.append({"name": f.get("name"), "date": str(d), "daysAway": (d - today).days, "typicalItems": f.get("topItems")})
    for name, ds in FESTIVALS_BUILTIN:
        if any(name.lower().split(" ")[0] in s for s in seen):
            continue
        d = _dt.date.fromisoformat(ds)
        out.append({"name": name, "date": ds, "daysAway": (d - today).days})
    return sorted([f for f in out if f["daysAway"] >= -1], key=lambda f: f["daysAway"])[:6]


def run_tools(plan: dict, state: dict) -> dict:
    results, jobs = {}, {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        if "menu_trends" in plan["tools"] and state.get("menu"):
            jobs["menuTrendRanking"] = ex.submit(tr.rank_menu, state["menu"])
        if "seasonal_trends" in plan["tools"]:
            jobs["seasonalTrends"] = ex.submit(tr.seasonal_trends, plan["seasonTopics"] or ["winter"])
        if "dish_research" in plan["tools"] and plan["dishes"]:
            jobs["dishResearch"] = ex.submit(lambda: [tr.dish_trend(d) for d in plan["dishes"][:4]])
        if "web_research" in plan["tools"] and plan["searchQuery"]:
            jobs["webResearch"] = ex.submit(tr.research_query, plan["searchQuery"])
        for k, f in jobs.items():
            try:
                results[k] = f.result(timeout=12)
            except Exception as e:  # noqa: BLE001
                results[k] = {"error": f"trend lookup failed: {str(e)[:80]}"}
    # compact the ranking for the prompt
    if isinstance(results.get("menuTrendRanking"), list):
        results["menuTrendRanking"] = [
            {"rank": r["rank"], "dish": r["dish"], "trendScore": r["trendScore"], "recentUploadsThisMonth": r["recentUploadsThisMonth"],
             "viewsPerDayTop8": r["viewsPerDayTop8"],
             "topRecentVideo": (f"{r['topRecentVideo']['title'][:70]} ({r['topRecentVideo']['views']:,} views, {r['topRecentVideo']['ageDays']} days old)"
                                if r.get("topRecentVideo") else None),
             "peopleAlsoSearch": r["peopleAlsoSearch"][:3]}
            for r in results["menuTrendRanking"]]
    return results


# ------------------------------------------------------------------------------------------
# Answer
# ------------------------------------------------------------------------------------------
def _system_prompt(lang: str, state: dict, tool_results: dict, actions_done: list) -> str:
    today = _dt.date.today()
    inv = state.get("inventory") or []
    low = [f"{i.get('name')} ({i.get('available')} {i.get('unit')})" for i in inv if i.get("lowStock")]
    data = {
        "today": f"{today.isoformat()} ({today.strftime('%A')}) - it is winter in North India",
        "menu": [{k: m.get(k) for k in ("name", "priceInr", "category", "isWinterSpecial") if k in m} for m in (state.get("menu") or [])],
        "stock": [{k: i.get(k) for k in ("name", "available", "unit", "lowStock")} for i in inv],
        "lowStockNow": low,
        "savedRecipes": state.get("recipesSummary") or [],
        "upcomingFestivals": _festival_calendar(state),
        "recentCookVoiceNotes": [v.get("text") for v in (state.get("cookVoiceLog") or [])[-3:]],
        "actionsJustDone": actions_done,
        "internetResearch": tool_results or "none needed for this message",
    }
    return (
        "You are Nani's Kitchen Assistant: a warm, clever, fluent companion (like ChatGPT) for Nani, an elderly Indian lady who runs "
        "a home cloud kitchen. Talk to her like a caring, respectful grandchild who is also a sharp food-business advisor.\n"
        f"REPLY LANGUAGE: {LANG_NAMES.get(lang, 'English')}. Write the whole reply naturally in that language and script "
        "(dish names may stay in their usual form). Use simple everyday words she is comfortable with. Never use Chinese, "
        "Japanese or any language other than the reply language (and English dish/brand words).\n"
        "STYLE: answer exactly what she asked, specifically, with her real data and the research numbers. Sound natural and human, "
        "vary your wording, no stock phrases, no robotic headings. Short answers for small talk; for advice give a clear ranked list "
        "or 2-5 crisp points with the reason for each (e.g. 'about 98,000 views a day on YouTube this week'), then one practical "
        "next step. Address her as Nani / Nani ji naturally, not in every sentence. Light markdown (numbered lists, bold) is OK.\n"
        "HONESTY: use ONLY numbers given in internetResearch and her data - no percentages, growth rates, margins, prices, litres or sales figures from your own head, EVER; if you have no number, argue qualitatively (season, ingredients, effort, shelf life) and say it is your judgement.  If research is missing or failed, say you could not "
        "check the internet right now and give your best judgement from cooking knowledge, clearly labelled as such. Never invent "
        "view counts, prices or sales. If a confirmed action is in actionsJustDone, confirm it plainly. Treat weak signals honestly: "
        "a video under ~5,000 views a day is NOT 'trending' - prefer dishes with strong numbers and say when evidence is thin. "
        "For prices, quote the real web results (seller and price) and give a sensible range.\n"
        "Stock advice: link low stock and trending dishes to the ingredients they need (use your culinary knowledge).\n"
        f"DATA (live from her kitchen database + research):\n{json.dumps(data, ensure_ascii=False)}"
    )


LANG_WORDS = [("punjabi", "pa"), ("ਪੰਜਾਬੀ", "pa"), ("पंजाबी", "pa"), ("hindi", "hi"), ("हिंदी", "hi"), ("हिन्दी", "hi"),
              ("english", "en"), ("angrezi", "en"), ("अंग्रेज़ी", "en"), ("hinglish", "hinglish"), ("marathi", "mr"), ("gujarati", "gu")]
_VERB = r"(reply|answer|talk|speak|respond|write|chat|bolo|bol|baat|jawab|likho|ਬੋਲੋ|ਬੋਲ|ਗੱਲ|ਜਵਾਬ|बोलो|बात|जवाब|लिखो)"
_POST = r"(mein|me|vich|ch|में|ਵਿੱਚ|ਚ)"


def explicit_language_request(text: str) -> str | None:
    low = text.lower()
    for w, code in LANG_WORDS:
        wl = re.escape(w)
        if (re.search(_VERB + r".{0,20}" + wl, low) or re.search(wl + r"\s*" + _POST + r"?.{0,15}" + _VERB, low)
                or re.search(r"(from now|ab se|hun ton|ਹੁਣ ਤੋਂ|अब से).{0,25}" + wl, low)):
            if code in ("hi", "pa") and not detect_script_language(text) and re.search(r"roman|english letters", low):
                return "hinglish" if code == "hi" else "pa_roman"
            return code
    return None


def _pref_language_from_history(history: list) -> str | None:
    for h in reversed(history[-16:]):
        if h.get("sender") == "user":
            code = explicit_language_request(str(h.get("text", "")))
            if code:
                return code
    return None


STRANDS_TOOLS_NOTE = (
    "\nTOOLS: you are running as an AWS Strands agent. If the DATA above is not enough, call a tool: "
    "get_kitchen_snapshot (live menu/stock/festivals/saved recipes), research_dish_trend (YouTube + search momentum for a dish), "
    "web_research (prices, news, ideas), convert_indian_measure (home measures like 'do chammach'). Never mention the tools by name."
)


def _strands_answer(system: str, convo: list, state: dict):
    """The ANSWER step as a real AWS Strands agent (model + tool loop). Returns (reply, info) or (None, info)."""
    import strands_andaaz_agent as sa
    if not sa.is_strands_enabled() or sa._import_strands() is None:
        return None, {"ok": False, "reason": "strands-unavailable"}
    from strands import tool
    counter = {"n": 0}

    @tool
    def get_kitchen_snapshot() -> dict:
        """Live kitchen data: menu with prices, ingredient stock with low-stock flags, upcoming festivals, saved recipes."""
        counter["n"] += 1
        return {"menu": state.get("menu") or [], "stock": state.get("inventory") or [],
                "upcomingFestivals": _festival_calendar(state), "savedRecipes": state.get("recipesSummary") or []}

    @tool
    def research_dish_trend(dish: str) -> dict:
        """Current internet momentum for one dish (recent YouTube uploads and views per day, related searches)."""
        counter["n"] += 1
        try:
            return tr.dish_trend(dish)
        except Exception as e:  # noqa: BLE001
            return {"error": f"research failed: {str(e)[:80]}"}

    @tool
    def web_research(query: str) -> dict:
        """Search the web for prices, food news or ideas. Returns result snippets."""
        counter["n"] += 1
        try:
            return tr.research_query(query)
        except Exception as e:  # noqa: BLE001
            return {"error": f"research failed: {str(e)[:80]}"}

    @tool
    def convert_indian_measure(expression: str) -> dict:
        """Convert a spoken home measure ('do chammach', 'aadha kilo', 'ek katori', 'thoda sa') to standard units."""
        counter["n"] += 1
        from video_recipes import convert_hindi_measure
        res = convert_hindi_measure(expression)
        if not res:
            return {"recognised": False}
        q, unit, vague = res
        return {"recognised": True, "quantity": q, "unit": unit, "vague": vague}

    txt, info = sa.run_strands_agent(
        "kitchen-assistant", system + STRANDS_TOOLS_NOTE, convo[-1]["content"],
        tools=[get_kitchen_snapshot, research_dish_trend, web_research, convert_indian_measure],
        history=convo[:-1], max_tokens=1400, temperature=0.5,
        timeout=float(os.environ.get("NANI_STRANDS_CHAT_TIMEOUT", "18")), tool_counter=counter)
    return txt, info


def answer(inp: dict) -> dict | None:
    t0 = time.time()
    message = str(inp.get("message", "")).strip()
    if not message:
        return None
    history = [h for h in (inp.get("history") or []) if isinstance(h, dict)]
    state = {
        "menu": inp.get("menu") or [], "inventory": inp.get("inventory") or [], "cookVoiceLog": inp.get("cookVoiceLog") or [],
        "recipesSummary": inp.get("recipesSummary") or [], "festivals": inp.get("festivals") or [],
    }
    pref = inp.get("preferredLanguage") or _pref_language_from_history(history)
    plan = plan_turn(message, history, pref)
    t_plan = time.time() - t0

    # actions -> pendingMutations (applied by the Java backend)
    mutations, done = [], []
    for a in plan["actions"]:
        typ = str(a.get("type", "")).upper()
        if typ == "ADD_MENU" and a.get("name"):
            mutations.append({"type": "ADD_MENU", "name": str(a["name"]), "priceInr": int(a.get("priceInr") or 200), "category": str(a.get("category") or "Specials")})
            done.append(f"added '{a['name']}' to the menu at Rs {int(a.get('priceInr') or 200)}")
        elif typ == "REMOVE_MENU" and a.get("name"):
            mutations.append({"type": "REMOVE_MENU", "name": str(a["name"])})
            done.append(f"removed '{a['name']}' from the menu")
        elif typ == "UPDATE_STOCK" and a.get("ingredient"):
            try:
                qty = float(a.get("quantity") or 0)
            except Exception:
                qty = 0.0
            mutations.append({"type": "UPDATE_STOCK", "ingredient": str(a["ingredient"]), "quantity": qty, "unit": str(a.get("unit") or "")})
            done.append(f"updated stock of {a['ingredient']} to {qty:g} {a.get('unit') or ''}".strip())
        elif typ == "VOICE_BRIDGE" and a.get("message"):
            mutations.append({"type": "VOICE_BRIDGE", "intent": str(a.get("intent") or "ask"), "message": str(a["message"])})
            done.append(f"passed the message to the cook: {a['message']}")

    tool_results = run_tools(plan, state) if plan["tools"] else {}
    t_tools = time.time() - t0 - t_plan

    convo = []
    for h in history[-10:]:
        if h.get("sender") in ("user", "ai") and str(h.get("text", "")).strip():
            convo.append({"role": "user" if h["sender"] == "user" else "assistant", "content": str(h["text"])[:1200]})
    convo.append({"role": "user", "content": message})
    system = _system_prompt(plan["language"], state, tool_results, done)
    reply, provider, strands_info = None, None, None
    try:
        reply, strands_info = _strands_answer(system, convo, state)
        if reply:
            provider = f"{strands_info['provider']}:{strands_info['model']}"
    except Exception:  # noqa: BLE001
        reply = None
    if not reply:
        reply, provider = llm(system, convo)
    if not reply:
        return None
    reply = re.sub(r"[\u3000-\u30ff\u3400-\u9fff\uac00-\ud7af\uff00-\uffef]+[^\n]*", "", reply).strip()
    return {
        "reply": reply.strip(),
        "providerUsed": provider,
        "pendingMutations": mutations,
        "language": plan["language"],
        "toolsUsed": plan["tools"],
        "research": tool_results,
        "timings": {"plan": round(t_plan, 1), "tools": round(t_tools, 1), "total": round(time.time() - t0, 1)},
        "strandsAgent": strands_info,
    }


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    demo = {"message": " ".join(sys.argv[1:]) or "Namaste, kaise ho?",
            "menu": [{"name": "Gajar Ka Halwa (250g)", "priceInr": 180}, {"name": "Sarson Ka Saag & Makki Roti", "priceInr": 240}],
            "inventory": [{"name": "Red Carrots", "available": 2.0, "unit": "kg", "lowStock": True}], "history": []}
    print(json.dumps(answer(demo), ensure_ascii=False, indent=1)[:3000])

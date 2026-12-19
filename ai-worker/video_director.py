"""Nani's AI Video Director: a fluent, multilingual chat agent that controls the whole video editor.

She can say things like "make it more catchy", "gold captions in a handwritten font", "festive music", "find a trending font",
"hook should say Winter Magic", "shorter, 30 seconds", "no stickers" and the director turns it into a validated config patch
for edit_multi_clips.py (captions, colours, fonts, animations, transitions, music, VFX, hook/CTA text, pacing, length).
It can research the internet (web search + YouTube/Google suggestions) for what is trending, and can download a Google Font on
demand. Every value is validated against the real catalogue, so whatever the chat says is what the renderer can actually do.
"""
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import kitchen_assistant as ka
import style_library as sl

HEX = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
EXTRA_TRANSITIONS = {"auto", "auto_mix"}

# Plain-English colour names -> hex so a patch like "gold" always becomes a real colour
COLOR_WORDS = {
    "white": "#FFFFFF", "black": "#000000", "gold": "#FBBF24", "golden": "#FBBF24", "yellow": "#FDE047", "red": "#EF4444",
    "orange": "#F97316", "pink": "#F472B6", "hot pink": "#EC4899", "purple": "#A855F7", "blue": "#38BDF8", "sky blue": "#38BDF8",
    "navy": "#0F172A", "green": "#4ADE80", "lime": "#A3E635", "teal": "#14B8A6", "cyan": "#22D3EE", "maroon": "#7F1D1D",
    "cream": "#FFF8EE", "brown": "#7C2D12", "saffron": "#F59E0B", "turmeric": "#EAB308",
}


def catalog() -> dict:
    return {
        "stylePreset": ["energetic", "cinematic", "cozy_vlog", "aesthetic", "documentary", "traditional"],
        "captionStyle": {k: v["label"] for k, v in sl.CAPTION_STYLES.items()},
        "captionAnimation": sl.CAPTION_ANIMATIONS,
        "captionFont (also titleFont)": {k: v["feel"] for k, v in sl.FONTS.items()},
        "captionColor / captionHighlightColor / captionBgColor": "hex like #FFFFFF, or a colour word; captionBgColor may be 'none'",
        "captionFontSize": ["small", "medium", "large"],
        "captionPosition": ["bottom", "middle", "top"],
        "colorLook": {k: v["label"] for k, v in sl.COLOR_LOOKS.items()},
        "musicTrack": {k: v["label"] for k, v in sl.MUSIC_MOODS.items()},
        "transition": "auto, or one of: " + ", ".join(sl.ALL_TRANSITIONS[:40]),
        "vfxLevel": list(sl.VFX_LEVELS),
        "particles": sorted(sl.PARTICLES),
        "editMode": ["quick_reel", "full_story", "chaptered_long"],
        "format": ["VERTICAL_9_16", "HORIZONTAL_16_9", "SQUARE_1_1"],
        "speed": "0.85-1.25", "clipDuration": "2-4.5 seconds per shot", "targetDurationSec": "15-90",
        "hookHeadline": "text on screen in the first seconds (max 6 words)", "ctaText": "text at the end (max 6 words)",
        "catchLevel": "off (default: plain recipe story) | standard (adds an ingredient rundown card and step numbers)",
        "stickers": "true/false (emoji pop-ups, off by default)", "jumpCuts": "true/false (tighten long pauses)",
        "introText": "one line of background under the dish name at the start (max 14 words)",
        "speechLanguage": "auto (detect, default) | en | hi | mr - the language the cook speaks",
        "editorNotes": "CONTENT instructions for the AI editor in plain English (max 600 chars): which part is too long and how to "
                       "shorten it, which step / moment must be added, whose voice to remove, which captions are wrong, what the "
                       "ending should show. The editor follows these when choosing and cutting shots.",
        "mustInclude": "list (max 6) of moments that must be in the video, e.g. ['grinding the carrots in the mixer', "
                       "'Nani talking at the end about making it in winter and at weddings']",
        "onlyMainVoice": "true (default) = only the main cook's voice; the camera person and other people are removed and muted",
        "maxShotSec": "5-15 (default 9): long shots of one repeated action are condensed to about this length",
        "addCaptions": "true/false", "showStepBadges": "true/false", "showOutro": "true/false",
    }


# ---------------------------------------------------------------------------------------------------------
# Validation: nothing the model says reaches the renderer unless it is a real option
# ---------------------------------------------------------------------------------------------------------
def _color(v):
    s = str(v).strip()
    if s.lower() == "none":
        return "none"
    if HEX.match(s):
        return s.upper()
    return COLOR_WORDS.get(s.lower())


def _num(v, lo, hi):
    try:
        return max(lo, min(hi, float(v)))
    except Exception:  # noqa: BLE001
        return None


def _bool(v):
    if isinstance(v, bool):
        return v
    s = str(v).strip().lower()
    if s in ("true", "yes", "on", "1"):
        return True
    if s in ("false", "no", "off", "0"):
        return False
    return None


def sanitize_patch(patch: dict) -> tuple[dict, list]:
    out, dropped = {}, []
    for k, v in (patch or {}).items():
        if v is None or (isinstance(v, str) and not v.strip()):
            continue
        ok = None
        if k == "stylePreset":
            ok = str(v).lower() if str(v).lower() in catalog()["stylePreset"] else None
        elif k == "captionStyle":
            ok = str(v).lower() if str(v).lower() in sl.CAPTION_STYLES else None
        elif k == "captionAnimation":
            ok = str(v).lower() if str(v).lower() in sl.CAPTION_ANIMATIONS else None
        elif k in ("captionFont", "titleFont"):
            ok = str(v).lower() if str(v).lower() in sl.FONTS else None
        elif k in ("captionColor", "captionHighlightColor"):
            c = _color(v)
            ok = c if c and c != "none" else None
        elif k == "captionBgColor":
            ok = _color(v)
        elif k == "captionFontSize":
            ok = str(v).lower() if str(v).lower() in ("small", "medium", "large") else None
        elif k == "captionPosition":
            ok = str(v).lower() if str(v).lower() in ("bottom", "middle", "top") else None
        elif k == "colorLook":
            ok = str(v).lower() if str(v).lower() in sl.COLOR_LOOKS else None
        elif k == "musicTrack":
            m = sl.LEGACY_MUSIC_ALIASES.get(str(v).lower(), str(v).lower())
            ok = m if m in sl.MUSIC_MOODS else None
        elif k == "transition":
            t = str(v).lower()
            ok = "auto" if t in EXTRA_TRANSITIONS else (t if t in sl.ALL_TRANSITIONS else None)
        elif k == "vfxLevel":
            ok = str(v).lower() if str(v).lower() in sl.VFX_LEVELS else None
        elif k == "particles":
            ok = str(v).lower() if str(v).lower() in sl.PARTICLES else None
        elif k == "editMode":
            ok = str(v).lower() if str(v).lower() in ("quick_reel", "full_story", "chaptered_long") else None
        elif k == "format":
            ok = str(v).upper() if str(v).upper() in ("VERTICAL_9_16", "HORIZONTAL_16_9", "SQUARE_1_1") else None
        elif k == "speed":
            ok = _num(v, 0.85, 1.25)
        elif k == "clipDuration":
            ok = _num(v, 2.0, 4.5)
        elif k == "targetDurationSec":
            ok = _num(v, 15, 90)
        elif k in ("addCaptions", "showStepBadges", "showOutro", "jumpCuts", "smartSequence"):
            ok = _bool(v)
        elif k == "catchLevel":
            ok = {"max": "standard", "standard": "standard", "off": "off"}.get(str(v).lower())
        elif k == "speechLanguage":
            ok = str(v).lower() if str(v).lower() in ("auto", "en", "hi", "mr") else None
        elif k == "editorNotes":
            ok = re.sub(r"\s+", " ", str(v)).strip()[:600] or None
        elif k == "mustInclude":
            items = v if isinstance(v, list) else [v]
            ok = [re.sub(r"\s+", " ", str(x)).strip()[:80] for x in items if str(x).strip()][:6] or None
        elif k == "onlyMainVoice":
            ok = _bool(v)
        elif k == "maxShotSec":
            ok = _num(v, 5, 15)
        elif k == "introText":
            ok = re.sub(r"\s+", " ", str(v)).strip()[:110]
        elif k == "stickers":
            b = _bool(v)
            ok = None if b is None else b
        elif k in ("hookHeadline", "ctaText"):
            ok = re.sub(r"\s+", " ", str(v)).strip()[:60]
        elif k == "title":
            ok = re.sub(r"\s+", " ", str(v)).strip()[:80]
        else:
            continue
        if ok is None:
            dropped.append(k)
        else:
            out[k] = ok
    return out, dropped


# ---------------------------------------------------------------------------------------------------------
# Internet: trend research + font download
# ---------------------------------------------------------------------------------------------------------
PLANNER_SYS = (
    "You decide whether a video-editing request needs internet help. Return ONLY JSON: "
    "{\"research\":[up to 2 short English web queries],\"fetchFonts\":[Google Fonts family names to download]}.\n"
    "research: only when she asks what is trending / popular / viral / latest / best right now, or asks you to find ideas or inspiration "
    "from the internet (colours, fonts, songs, captions, hooks, transitions). Queries are generic style queries "
    "(e.g. \"trending instagram food reel caption fonts 2026\"), never personal details.\n"
    "fetchFonts: only when she names a specific font that is not in the catalogue, or says 'download / get a new font' "
    "(then pick 1 well-known Google Fonts family that fits her description).\n"
    "Otherwise return {\"research\":[],\"fetchFonts\":[]}."
)

DIRECTOR_SYS = (
    "You are Nani's AI Video Director inside her cooking app. Nani is an elderly Indian cook who does not know video editing; she "
    "talks to you and you do the editing for her. Be warm, short and concrete (2-4 sentences), say exactly what you changed or will "
    "change and why it helps the reel, and never use markdown symbols (no asterisks, no hashes, no dashes as bullets).\n"
    "Return ONLY JSON: {\"intent\":\"DISCUSS|RENDER\",\"executeRender\":bool,\"configPatch\":{...},\"clipNumbers\":[],\"reply\":str}\n"
    "RULES:\n"
    "- configPatch may contain ONLY keys/values from CATALOG; put ONLY the fields that change. Use colour hex codes.\n"
    "- Questions, advice, 'what do you suggest', 'wait / don't edit yet' -> intent DISCUSS, executeRender false, configPatch {} (you may "
    "still propose options in the reply). Any instruction to change/make/use/apply/add/remove/shorten -> intent RENDER, executeRender true.\n"
    "- 'Catchy / lively / eye-catching / more fun' = a livelier LOOK only: captionAnimation word_pop, captionStyle bold_outline or "
    "highlight_box, colorLook vibrant_pop, musicTrack upbeat_festive or jolly, vfxLevel medium. The story stays the plain flow "
    "(intro with background -> steps -> finished dish): do NOT set stickers, catchLevel, hookHeadline or ctaText unless she "
    "explicitly asks for emoji stickers, an ingredient card / step numbers, a hook line or an end message.\n"
    "- MUSIC: musicTrack puts ONE track on the whole video. Set it only when the user names a mood / track for the whole "
    "video. If they like or ask for a music change (e.g. at the ending), leave musicTrack out ('auto' changes the music "
    "for the ending).\n"
    "- CONTENT requests (a part is too long, a step is missing, remove someone's voice, captions are wrong, show/keep a "
    "moment, what the ending should be) cannot be done with style keys: write them into editorNotes as clear, specific "
    "instructions for the editor (keep her details: which part, which step, whose voice, what words), add each moment "
    "that must appear to mustInclude, set onlyMainVoice true when another person's voice must go, and lower maxShotSec "
    "(e.g. 6-7) when she says a section drags. Merge with editorNotes already in currentConfig instead of dropping them. "
    "Then RENDER. Never claim a change you could not express in the patch.\n"
    "- 'Calm / cozy / vintage / elegant' = fade_soft or rise_mask animation, elegant_serif or minimal_clean captions, vintage_film or warm_golden look, "
    "piano_calm / calm_lofi / warm_acoustic music, vfxLevel subtle or none.\n"
    "- Choose fonts/colours/music/animations by the catalogue 'feel'. If research results are provided, base trend claims ONLY on them "
    "(mention what you saw, briefly) and map them to the closest real catalogue options; never invent statistics.\n"
    "- Honesty: music is generated in the chosen mood (you cannot download copyrighted songs); say so briefly if she asks for a specific song and "
    "offer the closest mood. Fonts you downloaded are listed in fontsFetched and are already usable by key.\n"
    "- Multiple clips are numbered in CONTEXT.clips; use clipNumbers only if she names clips.\n"
    "- If she asks to use/apply/pick the best or a trending option, choose it yourself and RENDER with it (do not just discuss).\n"
    "- Write the reply in the same language and script she wrote in (English, Hinglish in Roman letters, Hindi, Punjabi...). Detected: {LANG}.\n"
)


def _research(queries: list) -> dict:
    import trend_research as tr
    out = {}

    def one(q):
        q = re.sub(r"\s+", " ", q).strip()[:90]
        with ThreadPoolExecutor(max_workers=3) as ex:
            f1 = ex.submit(tr.web_search, q, 5)
            f2 = ex.submit(tr.autocomplete, q)
            f3 = ex.submit(tr.youtube_search, q, "month", 6)
            web, sug, vids = f1.result(), f2.result(), f3.result()
        return {"web": [{"title": w["title"], "snippet": w["snippet"][:200]} for w in web[:5]],
                "peopleSearch": sug[:6],
                "recentVideoTitles": [v["title"] for v in sorted(vids, key=lambda v: v["viewsPerDay"], reverse=True)[:5]]}

    with ThreadPoolExecutor(max_workers=2) as ex:
        futs = {q: ex.submit(one, q) for q in queries[:2]}
        for q, f in futs.items():
            try:
                out[q] = f.result(timeout=14)
            except Exception:  # noqa: BLE001
                out[q] = {"error": "could not reach the internet"}
    return out


def _fetch_fonts(names: list) -> list:
    import font_fetcher
    got = []
    for n in names[:2]:
        try:
            r = font_fetcher.fetch(str(n))
        except Exception as e:  # noqa: BLE001
            r = {"error": str(e)}
        got.append({"requested": n, **r})
    if got:
        import importlib
        importlib.reload(sl)   # pick up newly registered fonts
    return got


def direct(inp: dict) -> dict | None:
    t0 = time.time()
    message = str(inp.get("message", "")).strip()
    history = inp.get("history") or []
    cfg = dict(inp.get("currentConfig") or {})
    clips = inp.get("availableClips") or []
    selected = inp.get("selectedClipIds") or []

    # language: explicit request > her script/words
    lang = ka.explicit_language_request(message) or ka.detect_script_language(message) or ka.guess_language(message)
    lang = {"hi": "hinglish", "pa": "pa_roman"}.get(lang, lang)
    if lang == "en" and len(message.split()) <= 6:
        prev = next((ka.guess_language(str(h.get("text") or "")) for h in reversed(history) if h.get("sender") in ("user", "operator") and h.get("text")), "en")
        if prev in ("hinglish", "pa_roman"):
            lang = prev
    EDIT_HINTS = {"karo", "kar", "aur", "mein", "main", "likho", "banao", "bana", "dena", "do", "chahiye", "wala", "wali", "thoda", "zyada",
                  "kam", "ka", "ki", "ke", "ko", "se", "hai", "nahi", "mat", "ab", "isko", "ise", "isme", "iska", "rang", "gaana", "gana"}
    toks = set(re.findall(r"[a-z]+", message.lower()))
    if lang == "en" and len(toks & (EDIT_HINTS | ka.HINGLISH_HINTS)) >= 2:
        lang = "hinglish"
    lang_name = ka.LANG_NAMES.get(lang, "English")

    # 1. planner: internet research / font downloads (only when needed)
    plan = ka._json(ka.llm(PLANNER_SYS, [{"role": "user", "content": message}], json_mode=True, fast=True)[0]) or {}
    queries = [str(q) for q in (plan.get("research") or []) if q][:2]
    fonts_wanted = [str(f) for f in (plan.get("fetchFonts") or []) if f][:2]
    research = _research(queries) if queries else {}
    fetched = _fetch_fonts(fonts_wanted) if fonts_wanted else []

    ctx = {
        "clips": [{"number": i + 1, "title": c.get("title")} for i, c in enumerate(clips[:12])],
        "selectedClipIds": selected,
        "currentConfig": {k: v for k, v in cfg.items() if v not in (None, "", "auto")},
        "internetResearch": research or None,
        "fontsFetched": fetched or None,
    }
    sys_prompt = DIRECTOR_SYS.replace("{LANG}", lang_name) + "CATALOG: " + json.dumps(catalog(), ensure_ascii=False) + "\nCONTEXT: " + json.dumps(ctx, ensure_ascii=False)
    msgs = []
    for h in history[-8:]:
        role = "user" if h.get("sender") in ("user", "operator") else "assistant"
        txt = str(h.get("text", "")).strip()
        if txt:
            msgs.append({"role": role, "content": txt[:500]})
    msgs.append({"role": "user", "content": message})
    raw, provider = ka.llm(sys_prompt, msgs, json_mode=True)
    res = ka._json(raw) if raw else None
    if not isinstance(res, dict):
        return None

    patch, dropped = sanitize_patch(res.get("configPatch") if isinstance(res.get("configPatch"), dict) else {})
    # a fixed musicTrack removes the music change at the ending: never set it when the user wants that change
    if patch.get("musicTrack") and str(patch["musicTrack"]).lower() != "auto" and re.search(
            r"music (change|switch)|change (of|in) (the )?music|music.{0,20}(ending|end)|(ending|end).{0,30}music", message, re.I):
        patch.pop("musicTrack", None)
    # "too long / shorten / drags" can only make shots SHORTER: the model sometimes raises maxShotSec in the same breath
    wants_shorter = re.search(r"too long|shorten|shorter|trim|drag|smart(ly)? cut|cut smart|lamba|lambaa|chhota|chota|kam kar|jaldi", message, re.I)
    if wants_shorter and (patch.get("editorNotes") or "maxShotSec" in patch):
        cur = float(cfg.get("maxShotSec") or 9.0)
        if float(patch.get("maxShotSec") or cur) >= cur:  # also when the model left it out or sent a bad value
            patch["maxShotSec"] = max(5.0, min(7.0, cur - 2.0))
    # a font we just downloaded is applied to captions when she asked for it and the model forgot the key
    if fetched and not any(k in patch for k in ("captionFont", "titleFont")):
        ok = next((f["key"] for f in fetched if f.get("key")), None)
        if ok:
            patch["captionFont"] = ok

    execute = bool(res.get("executeRender")) and str(res.get("intent", "RENDER")).upper() != "DISCUSS" and bool(patch or res.get("executeRender"))
    if str(res.get("intent", "")).upper() == "DISCUSS":
        execute = False
    applied = {**cfg, **patch}
    reply = re.sub(r"\*+|^#+\s*", "", str(res.get("reply") or "").strip(), flags=re.M).strip()
    reply = re.sub(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]+", "", reply).strip()
    if not reply:
        return None
    nums = res.get("clipNumbers") if isinstance(res.get("clipNumbers"), list) else []
    sel = None
    if nums and clips:
        sel = [clips[int(n) - 1].get("id") for n in nums if str(n).isdigit() and 0 < int(n) <= len(clips)] or None
    fonts_err = [f for f in fetched if f.get("error")]
    if fonts_err:
        reply += "  (I could not download the font '" + str(fonts_err[0].get("requested")) + "': " + str(fonts_err[0].get("error")) + ".)"
    return {
        "reply": reply, "providerUsed": provider, "pendingMutations": [],
        "appliedConfig": applied, "selectedClipIds": sel if sel else (selected or None),
        "shouldExecuteEdit": execute, "configPatch": patch, "droppedKeys": dropped, "language": lang,
        "researchUsed": bool(research), "fontsFetched": fetched, "timings": {"total": round(time.time() - t0, 1)},
    }

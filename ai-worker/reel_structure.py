"""
Reel Structure Engine for the Nani's Kitchen AI editor.

1. REEL BLUEPRINT - non-negotiable beats every cooking reel must have, with flexible middles:
     HOOK      (first ~2.5 s: something that stops the scroll - result teaser, bold claim, sizzle)
     INTRO     (the viewer knows WHAT dish this is within ~6 s - title card and/or spoken intro)
     STEPS     (any number; every must-cover step of THIS cook's recipe, in causal order)
     SHOWCASE  (the finished dish on screen near the end - never end on a half-done pan)
     OUTRO/CTA (short close: save/share prompt; loop-friendly)
   Several structure templates keep reels from all looking the same; one is picked per video from
   its vibe and a deterministic per-video seed.

2. FINISH & SHOWCASE FINDER - the transcript-based recipe window often stops before the cook
   finishes (silent plating, chatter around the tasting). We look PAST the window, visually (frame
   sheets judged by Gemini) and in the transcript, for remaining finishing steps, the best
   finished-dish shot and a real tasting moment.

3. FACT-CHECK + HOOK COPY - on-screen step titles must be supported by what is said/shown
   ("Taste test" only if somebody actually tastes). The same call writes the hook headline and CTA
   using proven short-form hook formulas.

4. VERIFICATION CHECKLIST - after planning (and after render) every required beat and every
   must-cover step is checked and reported; plan-time failures are auto-fixed where possible.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re

import numpy as np

# Default reel = one plain story: INTRO (what we are making + a line of background) -> STEPS -> SHOWCASE -> simple end.
# No cold-open teaser, no hook headline, no call-to-action.
REQUIRED_BEATS = ["INTRO", "SHOWCASE"]

# Structure templates: same required beats, different shape / pacing / hook style.
TEMPLATES = {
    "recipe_story": {
        "label": "Recipe story (single flow)",
        "teaser": False, "headline": False, "stepCounter": True, "cta": "",
        "why": "Intro with a line of background, every step in order, finished dish at the end - no hook tricks.",
    },
    "result_first": {
        "label": "Result first (cold open)",
        "teaser": True, "headline": True, "stepCounter": True, "cta": "Save this for later",
        "why": "Opens on the finished dish for ~1.6 s - the strongest scroll-stopper for food.",
    },
    "story_led": {
        "label": "Story-led (spoken hook)",
        "teaser": False, "headline": True, "stepCounter": True, "cta": "Would you try this?",
        "why": "The cook's own opening line is the hook; personality carries the reel.",
    },
    "countdown": {
        "label": "Step countdown",
        "teaser": True, "headline": True, "stepCounter": True, "cta": "Follow for more easy recipes",
        "why": "'N steps to X' framing; clear numbered progress keeps viewers to the end.",
    },
    "sensory": {
        "label": "Sensory / ASMR-led",
        "teaser": True, "headline": False, "stepCounter": False, "cta": "Save this recipe",
        "why": "Minimal text, sound and close-ups lead; for calm or cosy vibes.",
    },
}

HOOK_FORMULAS = [
    "Result + time: 'Creamy gnocchi in 10 minutes'",
    "Curiosity gap: 'The cheese trick nobody tells you'",
    "Bold claim: 'The only cacio e pepe you need'",
    "Mistake to avoid: 'Stop adding butter to cacio e pepe'",
    "Identity / nostalgia: 'Just like Nonna made it'",
    "Number list: '3 ingredients. That's it.'",
]

PLAYBOOK = {
    "hook": "Decide in the first 1-3 s: show the payoff or a striking motion, put a 3-7 word headline on screen, "
            "no logos or slow intros before it.",
    "pacing": "Change something every 2-4 s (cut, punch-in, text, angle). Remove dead air longer than ~0.6 s.",
    "retention": "Numbered progress (step 2/5), open loops ('wait for the cheese'), payoff saved for the end.",
    "text": "Short, high-contrast, inside safe zones; one idea per caption; highlight key words.",
    "ending": "End on the finished dish + a short CTA; a loop-friendly last frame boosts replays.",
    "restraint": "One caption style, at most 2 animation types, designed transitions only at section changes.",
}


def _tokens(text: str) -> set:
    return {t for t in re.findall(r"[a-z']+", (text or "").lower()) if len(t) > 3}


def choose_template(vibe: dict | None, video_key: str, cfg: dict | None = None) -> str:
    cfg = cfg or {}
    want = str(cfg.get("reelStructure") or "").strip().lower()
    if want in TEMPLATES:
        return want
    return "recipe_story"  # plain single-flow story is the default; the hook templates below only on explicit request
    mood = str((vibe or {}).get("mood", "")).lower()
    energy = str((vibe or {}).get("energy", "medium")).lower()
    if mood in ("calm", "cozy", "cosy", "elegant", "asmr", "nostalgic") and energy == "low":
        pool = ["sensory", "result_first", "story_led"]
    elif energy == "high" or mood in ("playful", "festive", "fun"):
        pool = ["result_first", "countdown", "story_led"]
    else:
        pool = ["result_first", "story_led", "countdown"]
    # Deterministic per video, varied across videos (first choice is favoured 2:1:1)
    h = int(hashlib.sha1(video_key.encode("utf-8", "ignore")).hexdigest()[:6], 16) % 4
    return pool[0] if h < 2 else pool[h - 1]


# ------------------------------------------------------------------------------------------
# Frame sheets
# ------------------------------------------------------------------------------------------
def _frame_sheet(clip_path: str, times: list, cols: int = 4, tile_w: int = 240) -> str | None:
    try:
        import cv2
    except Exception:
        return None
    cap = cv2.VideoCapture(clip_path)
    tiles = []
    for t in times:
        cap.set(cv2.CAP_PROP_POS_MSEC, float(t) * 1000.0)
        ok, fr = cap.read()
        if not ok or fr is None:
            fr = np.zeros((tile_w * 16 // 9, tile_w, 3), np.uint8)
        h, w = fr.shape[:2]
        th = int(h * tile_w / max(1, w))
        fr = cv2.resize(fr, (tile_w, th))
        cv2.rectangle(fr, (0, 0), (92, 26), (0, 0, 0), -1)
        cv2.putText(fr, f"{t:.1f}s", (4, 19), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
        tiles.append(fr)
    cap.release()
    if not tiles:
        return None
    th = max(t.shape[0] for t in tiles)
    tiles = [cv2.copyMakeBorder(t, 0, th - t.shape[0], 0, 0, cv2.BORDER_CONSTANT) for t in tiles]
    while len(tiles) % cols:
        tiles.append(np.zeros_like(tiles[0]))
    rows = [np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)]
    ok, buf = cv2.imencode(".jpg", np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 80])
    return base64.b64encode(buf.tobytes()).decode("ascii") if ok else None


def _paragraph_text(segments: list, a: float, b: float, limit: int = 2600) -> str:
    out = []
    for s in segments or []:
        if float(s.get("end", 0)) >= a and float(s.get("start", 0)) <= b:
            out.append(f"[{float(s['start']):.1f}-{float(s['end']):.1f}] {str(s.get('text', '')).strip()}")
    txt = "\n".join(out)
    return txt[:limit]


def words_in_range(segments: list, a: float, b: float) -> list:
    ws = []
    for s in segments or []:
        for w in s.get("words") or []:
            if float(w["start"]) >= a - 0.05 and float(w["end"]) <= b + 0.05 and str(w.get("word", "")).strip():
                ws.append({"word": str(w["word"]).strip(), "start": float(w["start"]), "end": float(w["end"]),
                           "relStart": round(float(w["start"]) - a, 3), "relEnd": round(float(w["end"]) - a, 3)})
    return ws


# ------------------------------------------------------------------------------------------
# Finish & showcase finder
# ------------------------------------------------------------------------------------------
def find_finish_and_showcase(clip_path: str, duration: float, segments: list, profile: dict,
                             llm_fn, search_end: float | None = None) -> dict:
    """
    Look at the last part of the recipe window AND past it (until the next recipe / video end) for:
      finishSteps  - cooking that still belongs to this dish (combining, saucing, plating)
      showcase     - best shot of the finished dish (start/end)
      tasting      - a real tasting moment (only if someone visibly/audibly tastes)
      recipeEndSec - where this dish's story really ends
    """
    dish = profile.get("dishName") or "the dish"
    w_st = float(profile.get("windowStart", 0.0) or 0.0)
    w_en = float(profile.get("windowEnd", duration) or duration)
    s_end = min(duration, float(search_end) if search_end else duration, w_en + 420.0)
    a = max(w_st, w_en - max(45.0, 0.2 * (w_en - w_st)))
    b = max(a + 6.0, s_end)
    span = b - a
    n = 24 if span > 60 else 12
    times = [round(a + span * (i + 0.5) / n, 1) for i in range(n)]
    sheets = [_frame_sheet(clip_path, times[i:i + 12]) for i in range(0, len(times), 12)]
    sheets = [s for s in sheets if s]
    tail_txt = _paragraph_text(segments, a, b)
    sys_msg = (
        f"You are a food-video editor. The dish is \"{dish}\". The frame sheets show timestamps (seconds of the "
        f"original video) sampled from {a:.0f}s to {b:.0f}s - the END of this recipe and what follows it. The "
        "transcript of that range is given too.\n"
        "Find: (1) finishSteps: cooking for THIS dish still happening (adding the sauce/cheese, tossing, plating). "
        "(2) showcase: the single best moment where the FINISHED dish is clearly visible (plated or in the pan, "
        "appetising, steady) - 3 to 6 seconds. (3) tasting: ONLY if someone actually puts food in their mouth or "
        "clearly says they are tasting; otherwise null. (4) recipeEndSec: when this dish's story is over "
        "(before goodbye chatter or a different recipe).\n"
        "Never invent anything not visible or said. Return ONLY JSON: {\"finishSteps\":[{\"start\":0,\"end\":0,"
        "\"title\":\"2-5 words\",\"evidence\":\"what is seen/said\"}],\"showcase\":{\"start\":0,\"end\":0,"
        "\"description\":\"...\",\"confidence\":0.0},\"tasting\":null,\"recipeEndSec\":0}"
    )
    user = f"PROFILE STEPS: {json.dumps(profile.get('mustCoverSteps') or [], ensure_ascii=False)}\nTRANSCRIPT {a:.0f}-{b:.0f}s:\n{tail_txt or '(no speech)'}"
    res, src = llm_fn(sys_msg, user, inline_images=sheets) if sheets else llm_fn(sys_msg, user)
    out = {"searchRange": [round(a, 1), round(b, 1)], "finishSteps": [], "showcase": None, "tasting": None,
           "recipeEndSec": w_en, "source": src, "visual": bool(sheets) and str(src).startswith("gemini")}
    if not res:
        return out

    def _rng(d, lo=1.5, hi=14.0):
        try:
            s0, e0 = float(d.get("start")), float(d.get("end"))
        except Exception:
            return None
        if not (a - 2 <= s0 < e0 <= b + 2):
            return None
        if e0 - s0 < lo:
            e0 = min(b, s0 + lo)
        return round(s0, 2), round(min(e0, s0 + hi), 2)

    for fs in res.get("finishSteps") or []:
        r = _rng(fs, 2.0, 12.0) if isinstance(fs, dict) else None
        if r and r[0] >= w_en - 30:
            out["finishSteps"].append({"start": r[0], "end": r[1], "title": str(fs.get("title", "Finish the dish"))[:40],
                                       "evidence": str(fs.get("evidence", ""))[:120]})
    sc = res.get("showcase")
    if isinstance(sc, dict):
        r = _rng(sc, 3.0, 6.0)
        if r:
            out["showcase"] = {"start": r[0], "end": r[1], "description": str(sc.get("description", ""))[:140],
                               "confidence": float(sc.get("confidence", 0.6) or 0.6)}
    ta = res.get("tasting")
    if isinstance(ta, dict):
        r = _rng(ta, 2.0, 8.0)
        if r:
            out["tasting"] = {"start": r[0], "end": r[1]}
    try:
        re_ = float(res.get("recipeEndSec") or w_en)
        out["recipeEndSec"] = round(max(w_en, min(b, re_)), 2)
    except Exception:
        pass
    ends = [out["recipeEndSec"]] + [f["end"] for f in out["finishSteps"]]
    if out["showcase"]:
        ends.append(out["showcase"]["end"])
    if out["tasting"]:
        ends.append(out["tasting"]["end"])
    out["recipeEndSec"] = round(min(b, max(ends)), 2)
    return out


def refine_showcase(clip_path: str, sc: dict, dish: str, duration: float, llm_fn) -> dict:
    """Dense second look (~0.6 s spacing) around the coarse showcase pick: the steadiest, closest dish shot."""
    a, b = max(0.0, sc["start"] - 7.0), min(duration, sc["end"] + 7.0)
    n = 24
    times = [round(a + (b - a) * (i + 0.5) / n, 2) for i in range(n)]
    sheet = _frame_sheet(clip_path, times, cols=6, tile_w=170)
    if not sheet:
        return sc
    res, src = llm_fn(
        f"Frames (timestamps in corners) around the moment a cook shows the finished \"{dish}\". Pick the best "
        "CONSECUTIVE run where the finished dish is clearly visible, close, steady and appetising (not walking, not a "
        "blurry pan, not an empty counter). Return ONLY JSON: {\"bestStart\":0.0,\"bestEnd\":0.0,\"quality\":8,\"note\":\"...\"}",
        f"Dish: {dish}", inline_images=[sheet])
    if not res or not str(src).startswith("gemini"):
        return sc
    try:
        bs, be = float(res.get("bestStart")), float(res.get("bestEnd"))
    except Exception:
        return sc
    if not (a - 0.5 <= bs < be <= b + 0.5):
        return sc
    step = (b - a) / n
    bs, be = max(a, bs - step * 0.4), min(b, be + step * 0.4)   # frames are samples: include half a gap each side
    out = dict(sc)
    out.update({"start": round(bs, 2), "end": round(min(be, bs + 6.0), 2), "quality": res.get("quality"),
                "refined": True, "note": str(res.get("note", ""))[:120]})
    out["slowmo"] = (out["end"] - out["start"]) < 3.4
    return out


# ------------------------------------------------------------------------------------------
# Blueprint enforcement on the story clips (before rendering)
# ------------------------------------------------------------------------------------------
def _overlap(a0, a1, b0, b1) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def find_fun_moments(segments: list, dish: str, taken: list, llm_fn, lo: float, hi: float, max_moments: int = 2) -> list:
    """
    Pick up to `max_moments` genuinely fun, charming or funny beats (a joke, a playful aside, a delighted reaction) from the cook's
    speech so the reel is enjoyable to watch and not only instructions. Returns blueprint-ready MOMENT clips (<= 6 s each).
    `taken` = [(start, end)] ranges already in the cut.
    """
    rows = []
    for i, sg in enumerate(segments or []):
        a, b = float(sg.get("start", 0)), float(sg.get("end", 0))
        if b <= lo or a >= hi or not str(sg.get("text", "")).strip():
            continue
        rows.append({"id": i, "t": round(a, 1), "len": round(b - a, 1), "text": str(sg["text"]).strip()[:160], "humor": bool(sg.get("humorCue"))})
    if len(rows) < 6 or llm_fn is None:
        return []
    rows = rows[:260]
    system = (
        "You are the editor of a cooking reel that must be FUN to watch. From the cook's lines, pick up to "
        f"{max_moments} moments a viewer would smile or laugh at: a joke, a playful or self-deprecating aside, a funny comparison, a "
        "delighted reaction ('look how beautiful'), a cheeky remark. Each moment is ONE or TWO consecutive line ids, total length at most 6 seconds, "
        "must make sense on its own and must NOT be a greeting, shout-out, 'like and subscribe', sponsor talk, or plain instruction. "
        "If nothing is genuinely fun, return an empty list - never force it.\n"
        "Return ONLY JSON: {\"moments\":[{\"ids\":[12,13],\"why\":\"short reason\"}]}"
    )
    user = f"Dish: {dish}\nLINES:\n" + "\n".join(f"{r['id']}|{r['t']}s|{r['len']}s|{'H' if r['humor'] else ''}|{r['text']}" for r in rows)
    try:
        res, _src = llm_fn(system, user)
    except Exception:  # noqa: BLE001
        return []
    out = []
    for m in (res or {}).get("moments") or []:
        ids = [int(x) for x in (m.get("ids") or []) if str(x).lstrip("-").isdigit()][:2]
        sgs = [segments[i] for i in ids if 0 <= i < len(segments)]
        if not sgs:
            continue
        a, b = float(sgs[0]["start"]), float(sgs[-1]["end"])
        if b - a > 6.5 or b - a < 1.0:
            continue
        if any(_overlap(a, b, t0, t1) > 0.3 for t0, t1 in list(taken) + [(c["startSec"], c["endSec"]) for c in out]):
            continue
        ws = words_in_range(segments, a, b)
        out.append({"startSec": round(a, 2), "endSec": round(b, 2), "stage": "MOMENT", "stepTitle": "", "caption": " ".join(str(sg["text"]).strip() for sg in sgs)[:80],
                    "spokenText": " ".join(w["word"] for w in ws), "wordTimings": ws, "fromTranscript": True, "isSilentVisual": False,
                    "excitementScore": 0.85, "roiX": 0.5, "beat": "MOMENT", "addedBy": "fun_finder", "why": str(m.get("why", ""))[:80]})
        if len(out) >= max_moments:
            break
    return out


def enforce_blueprint(clips: list, finish: dict | None, template_key: str, segments: list, duration: float,
                      fun_moments: list | None = None) -> tuple[list, list]:
    """Returns (clips, actions). Clips are story-director clip dicts in play order."""
    tpl = TEMPLATES.get(template_key, TEMPLATES["story_led"])
    actions = []
    clips = [dict(c) for c in clips]
    for fm in fun_moments or []:
        if not any(_overlap(fm["startSec"], fm["endSec"], c["startSec"], c["endSec"]) > 0.3 for c in clips):
            clips.append(dict(fm))
            actions.append(f"added fun moment at {fm['startSec']:.0f}s ({fm.get('why', '')})")
    finish = finish or {}

    # Stages that make claims must be earned: a 'reveal/reaction' is not a taste test.
    for c in clips:
        if "REVEAL" in str(c.get("stage", "")).upper() or "REACTION" in str(c.get("stage", "")).upper():
            c["stage"] = "MOMENT"

    # 1) finishing steps that the transcript-based cut missed
    for fs in finish.get("finishSteps") or []:
        if any(_overlap(fs["start"], fs["end"], c["startSec"], c["endSec"]) > 0.3 * (fs["end"] - fs["start"]) for c in clips):
            continue
        ws = words_in_range(segments, fs["start"], fs["end"])
        clips.append({"startSec": fs["start"], "endSec": fs["end"], "stage": "RECIPE_STEP", "stepTitle": fs["title"],
                      "caption": fs["title"], "spokenText": " ".join(w["word"] for w in ws), "wordTimings": ws,
                      "fromTranscript": bool(ws), "isSilentVisual": not ws, "excitementScore": 0.6, "roiX": 0.5,
                      "beat": "STEP", "addedBy": "finish_finder"})
        actions.append(f"added finishing step '{fs['title']}' at {fs['start']:.0f}s")

    # keep chronological order of the story (single source video)
    clips.sort(key=lambda c: float(c["startSec"]))

    # 2) tasting (only if real)
    ta = finish.get("tasting")
    if ta and not any(_overlap(ta["start"], ta["end"], c["startSec"], c["endSec"]) > 1.0 for c in clips):
        ws = words_in_range(segments, ta["start"], ta["end"])
        clips.append({"startSec": ta["start"], "endSec": ta["end"], "stage": "TASTE", "stepTitle": "The taste test",
                      "caption": "The taste test", "spokenText": " ".join(w["word"] for w in ws), "wordTimings": ws,
                      "fromTranscript": bool(ws), "isSilentVisual": not ws, "excitementScore": 0.8, "roiX": 0.5,
                      "beat": "TASTE", "addedBy": "finish_finder"})
        actions.append(f"added real tasting moment at {ta['start']:.0f}s")
    elif ta:
        for c in clips:
            if _overlap(ta["start"], ta["end"], c["startSec"], c["endSec"]) > 1.0:
                c["stage"], c["beat"] = "TASTE", "TASTE"

    # 3) SHOWCASE: compulsory, always last
    sc = finish.get("showcase")
    if sc:
        clips = [c for c in clips if _overlap(sc["start"], sc["end"], c["startSec"], c["endSec"]) < 0.6 * (sc["end"] - sc["start"])]
        slow = bool(sc.get("slowmo"))
        ws = [] if slow else words_in_range(segments, sc["start"], sc["end"])
        clips.append({"startSec": sc["start"], "endSec": sc["end"], "stage": "SHOWCASE", "stepTitle": "The final dish",
                      "caption": "The final dish", "spokenText": " ".join(w["word"] for w in ws), "wordTimings": ws,
                      "fromTranscript": bool(ws), "isSilentVisual": not ws, "excitementScore": 0.95, "roiX": 0.5,
                      "beat": "SHOWCASE", "addedBy": "blueprint", "muteVoice": slow,
                      "slowFactor": round(max(1.0, min(2.2, 3.8 / max(0.8, sc["end"] - sc["start"]))), 2) if slow else 1.0})
        actions.append(f"showcase of the finished dish at {sc['start']:.0f}s placed at the end")
    else:
        actions.append("WARNING: no finished-dish shot found - the last clip is used as payoff")
        if clips:
            clips[-1]["beat"] = "SHOWCASE?"

    # 4) HOOK: cold-open teaser of the finished dish (template-dependent)
    if tpl["teaser"] and sc:
        mid = (sc["start"] + sc["end"]) / 2.0
        t0 = max(0.0, mid - 0.85)
        clips.insert(0, {"startSec": round(t0, 2), "endSec": round(t0 + 1.7, 2), "stage": "HOOK_TEASER",
                         "stepTitle": "", "caption": "", "spokenText": "", "wordTimings": [], "fromTranscript": False,
                         "isSilentVisual": True, "muteVoice": True, "excitementScore": 1.0, "roiX": 0.5,
                         "beat": "HOOK", "addedBy": "blueprint"})
        actions.append("cold-open teaser (1.7 s of the finished dish) added as hook")

    # beats for the rest
    for i, c in enumerate(clips):
        if c.get("beat"):
            continue
        st = str(c.get("stage", "")).upper()
        if i <= 1 and "HOOK" in st:
            c["beat"] = "INTRO"
        elif "TIP" in st or "SECRET" in st:
            c["beat"] = "TIP"
        elif "FUN" in st or "JOKE" in st or "MOMENT" in st:
            c["beat"] = "MOMENT"
        else:
            c["beat"] = "STEP"
    first_real = next((c for c in clips if c.get("beat") != "HOOK"), None)
    if first_real is not None and first_real.get("beat") == "STEP":
        first_real["beat"] = "INTRO"
    return clips, actions


# ------------------------------------------------------------------------------------------
# Fact-check titles + hook copywriting (one LLM call)
# ------------------------------------------------------------------------------------------
def factcheck_and_write_hook(clips: list, dish: str, template_key: str, vibe: dict | None, llm_fn,
                             language: str = "en") -> dict:
    rows = []
    for i, c in enumerate(clips):
        if c.get("beat") == "HOOK":
            continue
        rows.append({"i": i, "beat": c.get("beat"), "title": c.get("stepTitle", ""), "said": str(c.get("spokenText", ""))[:220],
                     "silentVisual": bool(c.get("isSilentVisual"))})
    tpl = TEMPLATES.get(template_key, TEMPLATES["story_led"])
    sys_msg = (
        "You are the head editor of a food Instagram account.\n"
        "TASK A - FACT CHECK: each clip has an on-screen step title. The dish name is known to be correct. Change a "
        "title ONLY if it claims something clearly false for that clip: an action that does not happen (e.g. 'Taste test' "
        "when nobody tastes), a wrong or never-used ingredient. Otherwise keep it exactly. Every title must name a cooking "
        "action or moment (verb + object, 2-5 words, e.g. 'Toast the black pepper'); never use a quote or filler like "
        "'Time is up' / 'Okay let's go'. For silentVisual clips the title describes the visible action and is fine. "
        "The INTRO clip may simply be the dish name.\n"
        + ("TASK B - HOOK: write `headline` (3-7 words) shown in the first 2.5 s, using ONE proven formula: "
           + "; ".join(HOOK_FORMULAS) +
           ". It must be true to this video, specific to the dish, no clickbait lies, no hashtags, max 1 emoji.\n"
           if tpl["headline"] else
           "TASK B - INTRO: write `intro`, ONE plain sentence (6-14 words) shown under the dish name at the start, giving "
           "the viewer a little background: what is being made and what goes into it or when it is made (e.g. 'A winter "
           "classic - fresh red carrots slow-cooked in milk and ghee'). Only facts from these clips, no hype, no emoji, "
           "no hashtags. Leave `headline` empty.\n")
        + (f"TASK C - `cta` (2-5 words) for the end card, in the spirit of '{tpl['cta']}'. " if tpl["cta"] else "TASK C - leave `cta` empty. ")
        + f"Write in language code '{language}'.\n"
        "Return ONLY JSON: {\"titles\":[{\"i\":0,\"title\":\"...\",\"changed\":false,\"why\":\"\"}],"
        "\"headline\":\"...\",\"intro\":\"...\",\"hookFormula\":\"...\",\"cta\":\"...\"}"
    )
    user = json.dumps({"dish": dish, "mood": (vibe or {}).get("mood"), "template": template_key, "clips": rows}, ensure_ascii=False)
    res, src = llm_fn(sys_msg, user)
    out = {"source": src, "changedTitles": [], "headline": "", "intro": "", "cta": tpl["cta"], "hookFormula": ""}
    if not res:
        return out
    for t in res.get("titles") or []:
        try:
            i = int(t.get("i"))
        except Exception:
            continue
        if 0 <= i < len(clips) and str(t.get("title", "")).strip():
            new = str(t["title"]).strip()[:40]
            if new != clips[i].get("stepTitle"):
                out["changedTitles"].append({"from": clips[i].get("stepTitle"), "to": new, "why": str(t.get("why", ""))[:80]})
                clips[i]["stepTitle"] = clips[i]["caption"] = new
    out["headline"] = str(res.get("headline", "")).strip()[:60] if tpl["headline"] else ""
    out["intro"] = re.sub(r"[#\U0001F300-\U0001FAFF\u2600-\u27BF]", "", str(res.get("intro", ""))).strip()[:110]
    out["hookFormula"] = str(res.get("hookFormula", ""))[:60]
    if tpl["cta"] and str(res.get("cta", "")).strip():
        out["cta"] = str(res["cta"]).strip()[:36]
    return out


# ------------------------------------------------------------------------------------------
# Verification checklist ("is everything important in this reel?")
# ------------------------------------------------------------------------------------------
def verify_reel_plan(items: list, timeline: list, total_dur: float, dish: str, must_cover: list, headline: str,
                     title_shown: bool, llm_fn=None) -> dict:
    """items: ordered candidate dicts (with beat, stepTitle, spokenText); timeline: [{tStart,tEnd}] same order."""
    checks = []
    beats = [it.get("beat") for it in items]
    # `headline` carries the intro / background line in the plain recipe-story style
    bg_ok = bool(headline) or any(it.get("beat") == "INTRO" and it.get("fromTranscript") for it in items[:2])
    checks.append({"name": "Intro gives background of the dish", "passed": bool(bg_ok),
                   "detail": ("intro line: " + headline) if headline else "spoken intro by the cook"})
    intro_ok = title_shown or any(_tokens(dish) & _tokens(it.get("spokenText", "")) for it, tl in zip(items, timeline) if tl["tStart"] < 10)
    checks.append({"name": "Intro: dish named in the first 10 s", "passed": bool(intro_ok), "detail": dish})
    sc_idx = [i for i, b in enumerate(beats) if b == "SHOWCASE"]
    sc_ok = bool(sc_idx) and timeline[sc_idx[-1]]["tStart"] >= 0.6 * total_dur and (timeline[sc_idx[-1]]["tEnd"] - timeline[sc_idx[-1]]["tStart"]) >= 2.5
    checks.append({"name": "Finished dish showcased at the end", "passed": bool(sc_ok),
                   "detail": f"{timeline[sc_idx[-1]]['tStart']:.1f}s" if sc_idx else "no showcase shot found in the footage"})
    steps = [it for it in items if it.get("beat") in ("STEP", "INTRO", "TIP")]
    checks.append({"name": "At least 3 recipe steps", "passed": len(steps) >= 3, "detail": f"{len(steps)} step clips"})

    coverage = None
    if llm_fn and must_cover:
        plan = [{"title": it.get("stepTitle"), "said": str(it.get("spokenText", ""))[:200], "beat": it.get("beat"),
                 "silentVisual": bool(it.get("isSilentVisual"))} for it in items if it.get("beat") != "HOOK"]
        res, _ = llm_fn(
            "You verify a planned cooking reel. For each MUST-COVER step say if the plan shows it (by title or what is "
            "said). unsupportedTitles = ONLY titles that claim something contradicted by what is said in that clip "
            "(silentVisual clips are visual descriptions and are acceptable; plain action titles are acceptable). "
            "Return ONLY JSON: {\"steps\":[{\"step\":\"...\",\"covered\":true}],\"unsupportedTitles\":[\"...\"]}",
            json.dumps({"dish": dish, "mustCover": must_cover, "plan": plan}, ensure_ascii=False),
        )
        if res:
            st = res.get("steps") or []
            covered = [s for s in st if s.get("covered")]
            coverage = {"covered": len(covered), "total": len(st), "missing": [s.get("step") for s in st if not s.get("covered")][:6],
                        "unsupportedTitles": (res.get("unsupportedTitles") or [])[:5]}
            checks.append({"name": f"Must-cover steps present ({len(covered)}/{len(st)})", "passed": len(st) == 0 or len(covered) >= max(1, len(st) - 1),
                           "detail": "; ".join(coverage["missing"]) or "all covered"})
            checks.append({"name": "Titles supported by footage", "passed": not coverage["unsupportedTitles"],
                           "detail": "; ".join(map(str, coverage["unsupportedTitles"])) or "ok"})
    last = items[-1] if items else {}
    end_ok = last.get("beat") == "SHOWCASE" or str(last.get("spokenText", "")).strip().endswith((".", "!", "?"))
    checks.append({"name": "Ends cleanly (no cut mid-sentence)", "passed": bool(end_ok), "detail": last.get("beat", "")})
    required = {"Intro gives background of the dish", "Intro: dish named in the first 10 s", "Finished dish showcased at the end"}
    return {"passed": all(c["passed"] for c in checks), "requiredBeatsPassed": all(c["passed"] for c in checks if c["name"] in required),
            "checks": checks, "coverage": coverage}


def verify_showcase_visual(final_path: str, total_dur: float, dish: str, llm_fn) -> dict | None:
    """Post-render: is the finished dish actually visible in the last seconds?"""
    if not os.environ.get("GEMINI_API_KEY"):
        return None
    times = [max(0.0, total_dur - x) for x in (5.0, 3.6, 2.4, 1.2)]
    sheet = _frame_sheet(final_path, times, cols=4, tile_w=200)
    if not sheet:
        return None
    res, src = llm_fn(
        f"These are the last frames of a cooking reel about \"{dish}\". Is the FINISHED dish clearly visible? "
        "Return ONLY JSON: {\"finishedDishVisible\":true,\"appetising\":8,\"note\":\"...\"}",
        f"Dish: {dish}", inline_images=[sheet])
    if not res or not str(src).startswith("gemini"):
        return None
    return {"finishedDishVisible": bool(res.get("finishedDishVisible")), "appetising": res.get("appetising"),
            "note": str(res.get("note", ""))[:140], "source": src}


# ------------------------------------------------------------------------------------------
# Final shot titles (all clips): one numbered frame per shot + what is said -> titles true to THIS dish
# ------------------------------------------------------------------------------------------
def _numbered_sheet(shots: list, cols: int = 4, tile_w: int = 230) -> str | None:
    try:
        import cv2
    except Exception:
        return None
    tiles, caps = [], {}
    for n, (path, t) in enumerate(shots):
        cap = caps.get(path)
        if cap is None:
            cap = caps[path] = cv2.VideoCapture(path)
        cap.set(cv2.CAP_PROP_POS_MSEC, float(t) * 1000.0)
        ok, fr = cap.read()
        if not ok or fr is None:
            fr = np.zeros((tile_w * 16 // 9, tile_w, 3), np.uint8)
        h, w = fr.shape[:2]
        fr = cv2.resize(fr, (tile_w, max(1, int(h * tile_w / max(1, w)))))
        cv2.rectangle(fr, (0, 0), (46, 30), (0, 0, 0), -1)
        cv2.putText(fr, str(n), (5, 23), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (255, 255, 255), 2)
        tiles.append(fr)
    for c in caps.values():
        c.release()
    if not tiles:
        return None
    th = max(t.shape[0] for t in tiles)
    tiles = [cv2.copyMakeBorder(t, 0, th - t.shape[0], 0, 0, cv2.BORDER_CONSTANT) for t in tiles]
    while len(tiles) % cols:
        tiles.append(np.zeros_like(tiles[0]))
    rows = [np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)]
    ok, buf = cv2.imencode(".jpg", np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 78])
    return base64.b64encode(buf.tobytes()).decode("ascii") if ok else None


def retitle_shots(items: list, dish: str, llm_fn) -> dict:
    """In place: sets stepTitle/caption of every STEP / INTRO shot. Returns a report."""
    rep = {"changed": [], "source": "none"}
    if llm_fn is None or not items:
        return rep
    shots, rows = [], []
    for n, it in enumerate(items):
        mid = (float(it["startSec"]) + float(it.get("endSec", it["startSec"] + 2))) / 2.0
        shots.append((it["clipPath"], mid))
        said = " ".join(str(w.get("word", "")) for w in (it.get("words") or []))[:160]
        rows.append({"n": n, "beat": it.get("beat") or "STEP", "current": it.get("stepTitle") or "", "said": said})
    sheet = _numbered_sheet(shots)
    system = (
        f"These are the shots of a home cooking video making {dish or 'a dish'}, in order; the attached image shows one "
        "numbered frame per shot. Write the on-screen step title for every shot:\n"
        "- 2-5 plain words naming the cooking action you can SEE (and hear in 'said'), e.g. 'Wash and peel the carrots', "
        "'Grate the carrots', 'Roast in ghee', 'Add milk', 'Cook on low flame', 'Add sugar', 'Add dry fruits', 'Serve'.\n"
        f"- Must be true for making {dish or 'this dish'}: never name food that is not in this dish (no meat, no sauce, "
        "no vegetables that are not there) and never guess ingredients you cannot see or hear.\n"
        "- Look at EACH frame on its own: a new ingredient going in (milk, sugar, khoya, dry fruits), covering / uncovering, "
        "roasting, grinding are different steps with different titles. Only shots that truly show the same action may "
        "share a title.\n"
        "- The INTRO and OUTRO shots get an empty title. Keep the SHOWCASE title as it is.\n"
        "Return ONLY JSON: {\"titles\":[{\"n\":0,\"title\":\"...\"}]}"
    )
    try:
        if not sheet:
            return {"changed": [], "source": "no frames"}
        res, src = llm_fn(system, json.dumps({"dish": dish, "shots": rows}, ensure_ascii=False), inline_images=[sheet], vision_only=True)
    except Exception as e:  # noqa: BLE001
        return {"changed": [], "source": f"error: {str(e)[:80]}"}
    rep["source"] = str(src)
    got = [t for t in (res or {}).get("titles") or [] if isinstance(t, dict)]
    # a lazy answer puts one title on most shots ("Add grated carrots" x14): keep the existing titles then
    step_ns = [n for n, it in enumerate(items) if it.get("beat") not in ("INTRO", "OUTRO", "SHOWCASE", "TASTE")]
    new_titles = [str(t.get("title") or "").strip().lower() for t in got if str(t.get("n", "")).isdigit() and int(t["n"]) in step_ns]
    old_distinct = len({str(items[n].get("stepTitle") or "").strip().lower() for n in step_ns})
    if new_titles and len(step_ns) >= 6:
        top = max(new_titles.count(x) for x in set(new_titles))
        if top > 0.4 * len(step_ns) and len(set(new_titles)) < old_distinct:
            rep["rejected"] = f"one title on {top}/{len(step_ns)} shots"
            return rep
    for t in got:
        try:
            n = int(t.get("n"))
        except Exception:  # noqa: BLE001
            continue
        if not (0 <= n < len(items)):
            continue
        it = items[n]
        if it.get("beat") in ("SHOWCASE", "TASTE", "OUTRO"):
            continue
        new = re.sub(r"[^\w\s'&-]", "", str(t.get("title") or "")).strip()[:40]
        if it.get("beat") == "INTRO":
            new = ""
        if new != (it.get("stepTitle") or ""):
            rep["changed"].append({"n": n, "from": it.get("stepTitle"), "to": new})
            it["stepTitle"] = new
            it["caption"] = new or it.get("caption", "")
    return rep


# ------------------------------------------------------------------------------------------
# Missing visual steps: look at the parts of a clip that are NOT in the cut for recipe steps that are visible
# (grinding in the mixer, adding an ingredient) but were never talked about clearly enough to be picked
# ------------------------------------------------------------------------------------------
def find_missing_visual_steps(clip_path: str, duration: float, covered: list, covered_titles: list, dish: str, llm_fn,
                              lo: float = 0.0, hi: float | None = None, notes: str = "", must_include: list | None = None,
                              max_steps: int = 4) -> list:
    hi = duration if hi is None else hi
    cov = sorted((max(lo, float(a)), min(hi, float(b))) for a, b in covered)
    gaps, cur = [], lo
    for a, b in cov:
        if a - cur >= 6.0:
            gaps.append((cur, a))
        cur = max(cur, b)
    if hi - cur >= 6.0:
        gaps.append((cur, hi))
    total_gap = sum(b - a for a, b in gaps)
    if total_gap < 6.0 or llm_fn is None:
        return []
    step = max(2.5, total_gap / 44.0)  # dense enough to catch a short action (a 6 s mixer run)
    times = []
    for a, b in gaps:
        t = a + 2.0
        while t < b - 1.5:
            times.append(round(t, 1))
            t += step
    times = times[:48]
    if not times:
        return []
    sheet = _numbered_sheet([(clip_path, t) for t in times], cols=6, tile_w=180)
    if not sheet:
        return []
    # only things you can SEE belong here (talk such as "winter / wedding talk" is handled by the clip planner)
    visual_must = [m for m in (must_include or []) if not re.search(r"talk|says|speak|story|baat|bol", str(m), re.I)]
    system = (
        f"The numbered frames come from the parts of a home cooking video making {dish or 'a dish'} that "
        "are NOT in the edit yet. Steps already in the edit: " + json.dumps(covered_titles[:20], ensure_ascii=False) + ". "
        f"Find up to {max_steps} recipe steps that are CLEARLY VISIBLE in these frames, are missing from the edit and are "
        "needed to understand how the dish is made (e.g. grinding in a mixer, a new cutting technique, adding an "
        "ingredient). Ignore repeats of steps already covered, people, empty counters and blurry frames."
        + (f" The cook's family asked to include these if you can SEE them: {json.dumps(visual_must, ensure_ascii=False)}." if visual_must else "")
        + " Only report a step if the frame you give really shows it (an appliance, ingredient or action visible in that "
        "frame). If nothing new is visible, return an empty list. Never guess from the dish name."
        + " Several different steps can sit next to each other (e.g. cutting carrots INTO a chopper, then running the mixer): report each one at its own frame. The title must name what that frame shows. Frames can be rotated sideways."
        + "\nReturn ONLY JSON: {\"steps\":[{\"frame\":7,\"title\":\"Grind in the mixer\",\"seen\":\"what is visible in that frame\"}]}"
    )
    try:
        res, _src = llm_fn(system, f"{len(times)} frames, numbered 0..{len(times) - 1}.", inline_images=[sheet], vision_only=True)
    except Exception:  # noqa: BLE001
        return []
    if not res:
        return []
    out = []
    for st in (res or {}).get("steps") or []:
        try:
            t = times[int(st.get("frame"))]
        except Exception:  # noqa: BLE001
            continue
        if not (lo <= t <= hi):
            continue
        a, b = max(lo, t - 1.5), min(hi, t + 4.5)  # long enough to see the action happen
        if any(_overlap(a, b, x, y) > 0.5 for x, y in cov) or any(_overlap(a, b, o["startSec"], o["endSec"]) > 0.5 for o in out):
            continue
        title = re.sub(r"[^\w\s'&-]", "", str(st.get("title") or "")).strip()[:40]
        if not title or any(o["title"].lower() == title.lower() for o in out):  # one window per step
            continue
        out.append({"startSec": round(a, 2), "endSec": round(b, 2), "title": title, "why": str(st.get("seen") or st.get("why") or "")[:80]})
        if len(out) >= max_steps:
            break
    return out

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

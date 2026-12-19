"""
Whole-Video Understanding for the Nani's Kitchen AI editor.

Runs after full transcription and BEFORE any clip is chosen:

  1. segment_recipes()        How many recipes does this video cover, and where does each
                              one start and end? (LLM over the whole timestamped transcript,
                              validated deterministically.)
  2. build_recipe_profile()   For the chosen recipe: write the *reference* version of the dish
                              from culinary knowledge (typical ingredients, steps, visual cues),
                              then compare every nearby paragraph against it and label it
                              ON_RECIPE / INTRO / TIP / OFF_TOPIC / OTHER_RECIPE. This finds the
                              true start/end, the cook's signature twists (kept on purpose), and
                              the chatter to exclude.
  3. analyze_vibe()           Mood, energy and a style choice (fonts, captions, transitions,
                              colour, per-section music, VFX) chosen only from style_library.

Everything degrades gracefully: if no LLM is reachable the whole video is treated as one
recipe and a default warm style is used.
"""
from __future__ import annotations

import hashlib
import json
import os
import re

from story_director import _call_story_llm_json, _format_sentence_table
from style_library import library_summary_for_llm, default_vibe

CACHE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "local-storage", "cache", "understanding"))

_STOP = set(
    "the a an and or but if then so to of in on at for with from by is are was were be been it its this that "
    "these those we you i he she they my your our their me us them just like now okay ok here there very really "
    "little bit gonna going get got go do does did have has had will would can could not no yes all some more "
    "what when how about over up down out into too also one two".split()
)


def _tokens(text: str) -> set:
    return {w for w in re.findall(r"[a-zA-Zऀ-ॿ]+", (text or "").lower()) if len(w) > 2 and w not in _STOP}


def _cache_key(*parts) -> str:
    h = hashlib.sha1()
    for p in parts:
        h.update(json.dumps(p, sort_keys=True, default=str).encode("utf-8"))
    return h.hexdigest()[:20]


def _cache_get(key: str):
    path = os.path.join(CACHE_DIR, key + ".json")
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        pass
    return None


def _cache_put(key: str, value) -> None:
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(os.path.join(CACHE_DIR, key + ".json"), "w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False)
    except Exception:
        pass


# --------------------------------------------------------------------------------------------
# 1. Recipe segmentation
# --------------------------------------------------------------------------------------------
def segment_recipes(paragraphs: list, duration: float, title: str = "") -> dict:
    """
    Identify every distinct recipe actually cooked in the video and its [startSec, endSec].
    `paragraphs` = output of story_director._format_sentence_table (whole video).
    """
    whole = {"recipes": [{"index": 0, "dishName": title or "Recipe", "startSec": 0.0, "endSec": round(duration, 2), "confidence": 0.5}], "source": "fallback_single"}
    if not paragraphs:
        return whole
    # Condense long transcripts into ~35s blocks so a 1-hour video fits comfortably in one call
    block = 35.0 if duration > 900.0 else 0.0
    rows = []
    for p in paragraphs:
        if rows and block and p["startSec"] - rows[-1]["t"] < block:
            if len(rows[-1]["text"]) < 260:
                rows[-1]["text"] = (rows[-1]["text"] + " " + p["text"])[:260]
            continue
        rows.append({"t": round(p["startSec"]), "text": p["text"][:200]})

    key = _cache_key("segment_v2", rows, round(duration))
    cached = _cache_get(key)
    if cached:
        cached["source"] = cached.get("source", "") + "+cache"
        return cached

    sys_msg = (
        "You are a cooking-video analyst. You get the COMPLETE timestamped transcript of one video "
        "(t = start second of each paragraph).\n"
        "Task: list every DISTINCT recipe/dish that is actually PREPARED or COOKED on camera, in order.\n"
        "Rules:\n"
        "- A recipe starts where the cook introduces it or begins preparing it; it ends after its final "
        "step/tasting/plating, right before the next dish is introduced or unrelated content starts.\n"
        "- Dishes only mentioned in passing, livestream chatter, viewer shout-outs, sponsor reads and "
        "channel outros are NOT recipes.\n"
        "- A side dish cooked as a separate process counts as its own recipe.\n"
        "- If the whole video is one recipe, return exactly one.\n"
        "Return ONLY JSON: {\"recipeCount\":1,\"recipes\":[{\"dishName\":\"...\",\"startSec\":0,\"endSec\":120,"
        "\"confidence\":0.9,\"evidence\":\"short reason\"}]}"
    )
    user_msg = f"Video title hint: {title or 'unknown'}\nDuration: {round(duration)}s\nTRANSCRIPT:\n{json.dumps(rows, ensure_ascii=False)}"
    res, src = _call_story_llm_json(sys_msg, user_msg)
    recipes = []
    for r in (res or {}).get("recipes") or []:
        try:
            st = max(0.0, float(r.get("startSec", 0)))
            en = min(float(duration), float(r.get("endSec", duration)))
        except Exception:
            continue
        if en - st < 15.0:
            continue
        recipes.append({
            "dishName": str(r.get("dishName") or "Recipe").strip()[:60],
            "startSec": round(st, 2),
            "endSec": round(en, 2),
            "confidence": float(r.get("confidence", 0.7) or 0.7),
            "evidence": str(r.get("evidence", ""))[:160],
        })
    if not recipes:
        return whole
    recipes.sort(key=lambda r: r["startSec"])
    # Remove overlaps deterministically (each recipe ends where the next begins)
    for i in range(len(recipes) - 1):
        if recipes[i]["endSec"] > recipes[i + 1]["startSec"]:
            recipes[i]["endSec"] = recipes[i + 1]["startSec"]
    recipes = [r for r in recipes if r["endSec"] - r["startSec"] >= 15.0]
    for i, r in enumerate(recipes):
        r["index"] = i
    out = {"recipes": recipes, "source": src}
    _cache_put(key, out)
    return out


def choose_recipe(seg: dict, cfg: dict) -> dict:
    """Pick the target recipe: explicit name match > explicit index > the first recipe."""
    recipes = seg.get("recipes") or []
    if not recipes:
        return {}
    want_name = str(cfg.get("targetRecipe") or "").strip().lower()
    if want_name:
        wt = _tokens(want_name)
        best = max(recipes, key=lambda r: len(wt & _tokens(r["dishName"])))
        if wt & _tokens(best["dishName"]):
            return best
    try:
        idx = int(cfg.get("recipeIndex", 0) or 0)
    except Exception:
        idx = 0
    return recipes[max(0, min(len(recipes) - 1, idx))]


# --------------------------------------------------------------------------------------------
# 2. Reference recipe + paragraph relevance
# --------------------------------------------------------------------------------------------
def build_recipe_profile(paragraphs: list, recipe: dict, duration: float, multi_recipe: bool) -> dict:
    """
    Compare the video against a reference version of the dish and refine the recipe window.
    Returns {dishName, windowStart, windowEnd, excludedRanges, reference, signatureElements,
             mustCoverSteps, labels, source}.
    """
    dish = recipe.get("dishName") or "Recipe"
    r_st, r_en = float(recipe.get("startSec", 0.0)), float(recipe.get("endSec", duration))
    margin = 25.0 if multi_recipe else 0.0
    w_st, w_en = max(0.0, r_st - margin), min(duration, r_en + margin)
    cand = [p for p in paragraphs if p["endSec"] >= w_st and p["startSec"] <= w_en]
    profile = {
        "dishName": dish,
        "windowStart": round(r_st, 2),
        "windowEnd": round(r_en, 2),
        "excludedRanges": [],
        "reference": {},
        "signatureElements": [],
        "mustCoverSteps": [],
        "labels": {},
        "source": "fallback",
    }
    if not cand:
        return profile

    rows = [{"id": i, "t": f"{round(p['startSec'], 1)}-{round(p['endSec'], 1)}", "text": p["text"][:260]} for i, p in enumerate(cand)]
    key = _cache_key("profile_v2", dish, rows)
    cached = _cache_get(key)
    if cached is None:
        sys_msg = (
            "You are a culinary expert and video story editor.\n"
            f"TARGET DISH: \"{dish}\".\n"
            "STEP 1 - From your culinary knowledge write the REFERENCE recipe for this dish: typical ingredients, "
            "the usual ordered steps, and the visual doneness cues.\n"
            "STEP 2 - Compare EVERY transcript paragraph below with that reference and label it:\n"
            "  INTRO = introduces/plans THIS dish; ON_RECIPE = prepares/cooks/explains THIS dish (incl. its "
            "ingredients, techniques, doneness checks, tasting, plating); TIP = a useful tip about THIS dish;\n"
            "  OFF_TOPIC = chatter unrelated to cooking this dish (shout-outs, greetings to viewers, schedules, "
            "sponsor, asking for likes/shares, unrelated stories); OTHER_RECIPE = preparing or introducing a "
            "DIFFERENT dish.\n"
            "A special mixture or ingredient that is not in the reference but is clearly used FOR this dish is "
            "a signature element of this cook - keep it as ON_RECIPE.\n"
            "STEP 3 - Give mustCoverSteps: the 4-8 essential steps a first-time cook must see, in order, describing "
            "ONLY what this cook actually says/does in these paragraphs. Never add ingredients or techniques from the "
            "reference that the cook did not use (if the cook says 'no butter', do not mention butter).\n"
            "Return ONLY JSON: {\"reference\":{\"ingredients\":[\"...\"],\"steps\":[\"...\"],\"visualCues\":[\"...\"]},"
            "\"signatureElements\":[\"...\"],\"mustCoverSteps\":[\"...\"],"
            "\"labels\":[{\"id\":0,\"label\":\"ON_RECIPE\"}],\"summary\":\"one line\"}"
        )
        user_msg = f"PARAGRAPHS ({len(rows)}):\n{json.dumps(rows, ensure_ascii=False)}"
        res, src = _call_story_llm_json(sys_msg, user_msg)
        cached = {"res": res, "src": src}
        if res:
            _cache_put(key, cached)
    res, src = cached.get("res"), cached.get("src", "none")
    if not res:
        return profile

    labels = {}
    for item in res.get("labels") or []:
        try:
            i = int(item.get("id"))
        except Exception:
            continue
        if 0 <= i < len(cand):
            labels[i] = str(item.get("label", "ON_RECIPE")).upper()
    ref = res.get("reference") or {}
    ref_tokens = set()
    for ing in ref.get("ingredients") or []:
        ref_tokens |= _tokens(str(ing))
    for el in res.get("signatureElements") or []:
        ref_tokens |= _tokens(str(el))

    keep = {"ON_RECIPE", "INTRO", "TIP"}
    # Lexical safety net: a paragraph naming several reference ingredients is about this dish
    for i, p in enumerate(cand):
        lab = labels.get(i, "ON_RECIPE")
        overlap = len(_tokens(p["text"]) & ref_tokens)
        if lab == "OFF_TOPIC" and overlap >= 3:
            labels[i] = "ON_RECIPE"
        elif i not in labels:
            labels[i] = "ON_RECIPE" if (overlap >= 1 or not multi_recipe) else "OFF_TOPIC"

    # Window = the contiguous run of on-recipe paragraphs that overlaps the segmenter's recipe span most.
    runs, cur = [], []
    for i, p in enumerate(cand):
        if labels.get(i) in keep:
            cur.append(i)
        elif labels.get(i) == "OTHER_RECIPE":
            if cur:
                runs.append(cur)
            cur = []
        else:  # OFF_TOPIC inside a recipe does not end it
            continue
    if cur:
        runs.append(cur)

    def _overlap(run):
        s, e = cand[run[0]]["startSec"], cand[run[-1]]["endSec"]
        return max(0.0, min(e, r_en) - max(s, r_st))

    if runs:
        best = max(runs, key=_overlap)
        if _overlap(best) > 0:
            profile["windowStart"] = round(max(0.0, cand[best[0]]["startSec"] - 0.3), 2)
            profile["windowEnd"] = round(min(duration, cand[best[-1]]["endSec"] + 0.5), 2)

    ws, we = profile["windowStart"], profile["windowEnd"]
    excluded = []
    for i, p in enumerate(cand):
        if labels.get(i) in ("OFF_TOPIC", "OTHER_RECIPE") and p["endSec"] > ws and p["startSec"] < we:
            excluded.append([round(p["startSec"], 2), round(p["endSec"], 2), labels[i]])

    profile.update({
        "excludedRanges": excluded,
        "reference": {
            "ingredients": [str(x) for x in (ref.get("ingredients") or [])][:20],
            "steps": [str(x) for x in (ref.get("steps") or [])][:12],
            "visualCues": [str(x) for x in (ref.get("visualCues") or [])][:8],
        },
        "signatureElements": [str(x) for x in (res.get("signatureElements") or [])][:6],
        "mustCoverSteps": [str(x) for x in (res.get("mustCoverSteps") or [])][:8],
        "labelCounts": {lab: sum(1 for v in labels.values() if v == lab) for lab in set(labels.values())},
        "summary": str(res.get("summary", ""))[:200],
        "source": src,
    })
    return profile


def filter_paragraphs_to_recipe(paragraphs: list, profile: dict) -> list:
    """Keep only paragraphs inside the recipe window and not inside excluded (off-topic) ranges."""
    if not profile:
        return paragraphs
    ws, we = float(profile.get("windowStart", 0.0)), float(profile.get("windowEnd", 1e9))
    excl = [(float(a), float(b)) for a, b, *_ in (profile.get("excludedRanges") or [])]
    out = []
    for p in paragraphs:
        mid = (p["startSec"] + p["endSec"]) / 2.0
        if not (ws - 0.5 <= mid <= we + 0.5):
            continue
        if any(a - 0.05 <= mid <= b + 0.05 for a, b in excl):
            continue
        q = dict(p)
        q["startSec"] = round(max(q["startSec"], ws), 2)
        q["endSec"] = round(min(q["endSec"], we), 2)
        if q["endSec"] - q["startSec"] >= 0.8:
            out.append(q)
    return out


# --------------------------------------------------------------------------------------------
# 3. Vibe analysis -> style choices (validated later by style_library.build_style_plan)
# --------------------------------------------------------------------------------------------
def analyze_vibe(profile: dict, paragraphs: list, user_prompt: str, fmt: str, title: str) -> dict:
    vibe = default_vibe()
    if not paragraphs:
        return vibe
    text = " ".join(p["text"] for p in paragraphs)[:3500]
    exc = [float(p.get("excitement", 0.55)) for p in paragraphs]
    humor = sum(1 for p in paragraphs if p.get("humorCue"))
    spoken_sec = sum(max(0.0, p["endSec"] - p["startSec"]) for p in paragraphs) or 1.0
    words = sum(len(p["text"].split()) for p in paragraphs)
    stats = {
        "avgExcitement": round(sum(exc) / max(1, len(exc)), 2),
        "humorMoments": humor,
        "wordsPerMinute": round(words / spoken_sec * 60.0),
        "paragraphs": len(paragraphs),
    }
    key = _cache_key("vibe_v1", profile.get("dishName"), text[:1500], user_prompt, fmt, stats)
    cached = _cache_get(key)
    if cached:
        vibe.update(cached)
        vibe["source"] = "cache"
        return vibe

    lib = library_summary_for_llm()
    sys_msg = (
        "You are the Creative Director for short cooking videos (Instagram Reels / YouTube).\n"
        "Read what the cook says and decide the VIBE, then pick a style ONLY from the allowed options.\n"
        "Principles: classy and appetising, never overdone. One caption theme for the whole video; an accent "
        "animation only for funny/reveal moments; mostly hard cuts with one designed transition at story-section "
        "changes; music that matches each section (HOOK, PROCESS, FUN, PAYOFF) with at most one mood change; "
        "subtle VFX. Festive/winter dishes may use warm festive touches; nostalgic family stories suit soft piano; "
        "playful banter suits jolly music. Honour the user's request if they gave one.\n"
        f"ALLOWED OPTIONS: {json.dumps(lib)}\n"
        "Return ONLY JSON: {\"mood\":\"warm|playful|nostalgic|festive|calm|energetic|elegant|emotional\","
        "\"energy\":\"low|medium|high\",\"captionStyle\":\"...\",\"captionAnimation\":\"...\",\"accentAnimation\":\"...\","
        "\"titleFont\":\"...\",\"colorLook\":\"...\",\"transitionFamily\":\"...\",\"sectionTransition\":\"...\","
        "\"music\":{\"HOOK\":\"...\",\"PROCESS\":\"...\",\"FUN\":\"...\",\"PAYOFF\":\"...\"},\"particles\":\"...\","
        "\"vfxLevel\":\"none|subtle|medium\",\"reason\":\"one sentence\"}"
    )
    user_msg = (
        f"Dish: {profile.get('dishName') or title}\nFormat: {fmt}\nUser request: {user_prompt or '(none)'}\n"
        f"Delivery stats: {json.dumps(stats)}\nWhat the cook says (excerpt):\n{text}"
    )
    res, src = _call_story_llm_json(sys_msg, user_msg)
    if res:
        clean = {k: res[k] for k in (
            "mood", "energy", "captionStyle", "captionAnimation", "accentAnimation", "titleFont", "colorLook",
            "transitionFamily", "sectionTransition", "music", "particles", "vfxLevel", "reason") if k in res}
        _cache_put(key, clean)
        vibe.update(clean)
        vibe["source"] = src
    vibe["stats"] = stats
    return vibe


# --------------------------------------------------------------------------------------------
# Orchestrator
# --------------------------------------------------------------------------------------------
def understand_video(segments: list, duration: float, cfg: dict, title: str, fmt: str, user_prompt: str) -> dict:
    """Full understanding pass. Returns dict used by the story director and the style planner."""
    paragraphs = _format_sentence_table(segments, duration=duration)
    # Short clips (< 2 min) are assumed to be a single recipe; skip the segmentation call.
    if duration < 120.0:
        seg = {"recipes": [{"index": 0, "dishName": title or "Recipe", "startSec": 0.0, "endSec": round(duration, 2), "confidence": 0.6}], "source": "short_clip"}
    else:
        seg = segment_recipes(paragraphs, duration, title)
    recipes = seg.get("recipes") or []
    chosen = choose_recipe(seg, cfg)
    multi = len(recipes) > 1
    profile = build_recipe_profile(paragraphs, chosen, duration, multi) if chosen else {}
    focus = filter_paragraphs_to_recipe(paragraphs, profile)
    vibe = analyze_vibe(profile, focus or paragraphs, user_prompt, fmt, title)
    return {
        "recipesFound": [{k: r[k] for k in ("index", "dishName", "startSec", "endSec")} for r in recipes],
        "recipeCount": len(recipes),
        "segmentationSource": seg.get("source"),
        "selectedRecipe": {k: chosen.get(k) for k in ("index", "dishName", "startSec", "endSec")} if chosen else None,
        "profile": profile,
        "focusParagraphCount": len(focus),
        "totalParagraphCount": len(paragraphs),
        "vibe": vibe,
        "_focusParagraphs": focus,  # internal (not serialised into the summary)
    }

"""Write full recipes from a cooking video's transcript (one recipe per distinct dish made in the video).
Usage: python video_recipes.py --in-file <json file>  (or --in-b64 for short input)  -> prints VIDEO_RECIPES_JSON:{"recipes":[...]}
Input JSON: {"transcript": str, "dishes": [str],
             optional: "dish": str (dish identified by the editor), "background": str, "visualSteps": [str] (steps seen on
             camera, in order), "language": "hi"|"en"|...}
Hindi / Hinglish home measures ("thoda sa ghee", "ek katori doodh", "aadha kilo gajar") are converted to standard English
measurements; her own words are kept in originalExpression, and every estimate is flagged needsUserConfirmation.
Also importable: build_recipes(inp) -> list, find_existing_recipe(title, recipes) -> dict | None."""
import argparse, base64, json, re, sys, os

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Standard conversions for Indian home-kitchen measures (used in the prompt and to check / fill the model's numbers)
MEASURE_GUIDE = (
    "Indian home measures -> standard (convert, keep her words in originalExpression):\n"
    "- chutki / chutki bhar / ek chutki (pinch) = 1/8 tsp\n"
    "- thoda sa / thoda / zara sa / halka sa (a little): spices & salt 1/2 tsp; ghee / oil / butter 1 tbsp; sugar 2 tbsp; "
    "milk / water 1/4 cup; nuts / dry fruits 2 tbsp  -> needsUserConfirmation true\n"
    "- chhota chammach / chammach (teaspoon) = 1 tsp; bada chammach / karchhi-wala chammach (tablespoon) = 1 tbsp; plain "
    "'chammach' for ghee/sugar = 1 tbsp, for spices = 1 tsp\n"
    "- katori (small bowl) = 1 cup (240 ml); aadhi katori = 1/2 cup\n"
    "- glass / gilaas = 1 cup (250 ml)\n"
    "- mutthi / mutthi bhar (a fistful) = 1/4 cup (about 30 g nuts)\n"
    "- kilo = 1 kg, aadha kilo = 500 g, pav / paav = 250 g, dedh kilo = 1.5 kg, sawa = x1.25, paune = x0.75, dhai = 2.5\n"
    "- litre = 1 L, aadha litre = 500 ml\n"
    "- swaad anusaar / swad ke hisaab se / andaaze se = to taste (estimatedQuantity 0, unit 'to taste')\n"
    "- Hindi numbers: ek 1, do 2, teen 3, char 4, paanch 5, chhe 6, saat 7, aath 8, nau 9, das 10, aadha 0.5, dedh 1.5, dhai 2.5\n"
)

SYS = (
    "You write recipe cards for a home cook's recipe book from the transcript of her cooking video, so she (and her family) "
    "can cook the dish again from the card. The transcript may be Hindi, Hinglish (Roman Hindi) or English and comes from "
    "speech recognition: fix obvious mishearings from the cooking context, but never invent.\n"
    "Return ONLY JSON: {\"recipes\":[{\"title\":str,\"cuisine\":str,\"prepTimeMinutes\":int,\"cookTimeMinutes\":int,\"servings\":int,"
    "\"description\":str(one appetising line),\"isWinterSpecial\":bool,\"naniTips\":[str],\"ingredients\":[{\"name\":str,\"originalExpression\":str,"
    "\"estimatedQuantity\":number,\"unit\":str,\"needsUserConfirmation\":bool}],"
    "\"steps\":[{\"instruction\":str,\"visualCue\":str}]}]}\n"
    "Rules:\n"
    "- One recipe per DISTINCT dish actually cooked in the video (a sauce or side that is a dish in its own right counts; a "
    "garnish does not). If a dish name is given, use exactly that name for that dish.\n"
    "- Everything in clear ENGLISH: ingredient name in English with the Hindi name in brackets, e.g. 'Carrots (gajar)', "
    "'Ghee (clarified butter)', 'Khoya (milk solids)'. The name in brackets must be the correct Hindi name of THAT "
    "ingredient (milk powder is not maida); leave the brackets out if unsure. Units only from: g, kg, ml, L, tsp, tbsp, cup, piece, pinch, to taste.\n"
    "- originalExpression = her own words for the amount, copied from the transcript (e.g. 'aadha kilo', 'teen chamach'); "
    "EMPTY if she did not say an amount for that ingredient - never write 'thoda sa' unless she said it for it.\n"
    "- Convert her measures with the guide below. A vague amount ('thoda sa'), or an amount she never said, is a sensible "
    "estimate for the dish and the stated quantity of the main ingredient, with needsUserConfirmation true. A clear amount "
    "('aadha kilo', '2 chammach') has needsUserConfirmation false.\n"
    "- Use only ingredients and actions that appear in the transcript or in the steps seen on camera. Steps are in order, one "
    "action each, clear English, with heat level and time when she said them (e.g. 'Cover and cook on low flame for 5 "
    "minutes'). visualCue = how it should look at that point, if she said or showed it.\n"
    "- naniTips: her own tips and reasons (why low flame, what to watch for, when this dish is made), in English, max 5.\n"
    "- isWinterSpecial true if she says it is a winter / sardi / seasonal dish.\n"
    "- Ignore chit-chat, the camera person, jokes and sponsor talk. If no cooking happens, return {\"recipes\":[]}.\n\n"
    + MEASURE_GUIDE
)

_NUM = {"ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "chhe": 6, "che": 6, "saat": 7,
        "aath": 8, "nau": 9, "das": 10, "aadha": 0.5, "aadhi": 0.5, "adha": 0.5, "dedh": 1.5, "dhai": 2.5, "dhaai": 2.5,
        "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "आधा": 0.5, "आधी": 0.5, "डेढ़": 1.5, "ढाई": 2.5}
_UNITS = [  # (regex on her words, quantity per 1, unit, vague?)
    (r"chutki|चुटकी", 0.125, "tsp", True),
    (r"chhota chamm?ach|छोटा चम्मच", 1, "tsp", False),
    (r"bada chamm?ach|बड़ा चम्मच", 1, "tbsp", False),
    (r"chamm?ach|chamach|चम्मच", 1, "tbsp", False),
    (r"katori|कटोरी", 1, "cup", False),
    (r"gilaas|glass|गिलास", 1, "cup", False),
    (r"mutthi|मुट्ठी", 0.25, "cup", True),
    (r"pa+v\b|पाव", 250, "g", False),
    (r"kilo|kg|किलो", 1, "kg", False),
    (r"lit(?:re|er)|लीटर", 1, "L", False),
    (r"gram|ग्राम|\bg\b", 1, "g", False),
]
_VAGUE = re.compile(r"thoda|thodi|zara|jara|halka|halki|थोड़ा|थोड़ी|ज़रा|हल्का", re.I)
_TASTE = re.compile(r"swa+d|andaz|andaaz|taste|स्वाद|अंदाज़", re.I)


def convert_hindi_measure(expr: str):
    """'aadha kilo' -> (0.5, 'kg', False); 'do chammach' -> (2, 'tbsp', False); 'thoda sa' -> (None, None, True);
    'swaad anusaar' -> (0, 'to taste', False). None when nothing is recognised."""
    e = str(expr or "").strip().lower()
    if not e:
        return None
    if _TASTE.search(e):
        return 0, "to taste", False
    n = None
    m = re.search(r"(\d+(?:[.,]\d+)?)", e)
    if m:
        n = float(m.group(1).replace(",", "."))
    else:
        for w, v in _NUM.items():
            if re.search(rf"(?<!\w){re.escape(w)}(?!\w)", e):
                n = v if n is None else (n + v if v == 0.5 and n >= 1 else n)
    if re.search(r"sawa|सवा", e):
        n = (n or 1) * 1.25
    if re.search(r"paune|पौने", e):
        n = (n or 1) * 0.75
    for rx, per, unit, vague in _UNITS:
        if re.search(rx, e):
            q = round((n if n is not None else 1) * per, 3)
            if unit == "kg" and q < 1:
                q, unit = round(q * 1000), "g"
            if unit == "L" and q < 1:
                q, unit = round(q * 1000), "ml"
            return q, unit, bool(vague or _VAGUE.search(e))
    if _VAGUE.search(e):
        return None, None, True
    return None


def _clean_ingredient(i):
    if isinstance(i, str):
        return {"name": i.strip(), "originalExpression": "", "estimatedQuantity": 0, "unit": "", "needsUserConfirmation": True}
    if not isinstance(i, dict) or not str(i.get("name") or "").strip():
        return None
    out = {"name": str(i["name"]).strip(), "originalExpression": str(i.get("originalExpression") or "").strip(),
           "estimatedQuantity": 0.0, "unit": str(i.get("unit") or "").strip(),
           "needsUserConfirmation": bool(i.get("needsUserConfirmation", False))}
    try:
        out["estimatedQuantity"] = float(i.get("estimatedQuantity") or 0)
    except (TypeError, ValueError):
        out["estimatedQuantity"] = 0.0
    conv = convert_hindi_measure(out["originalExpression"])
    if conv:
        q, unit, vague = conv
        if q is not None and (out["estimatedQuantity"] <= 0 or not out["unit"]) and unit:
            out["estimatedQuantity"], out["unit"] = float(q), unit   # fill what the model left empty
        if vague:
            out["needsUserConfirmation"] = True
    if out["estimatedQuantity"] <= 0 and out["unit"] != "to taste":
        out["needsUserConfirmation"] = True  # an amount nobody stated must be checked by the cook
    q = out["estimatedQuantity"]
    out["estimatedQuantity"] = int(q) if float(q).is_integer() else round(q, 3)
    return out


def _norm(r: dict) -> dict | None:
    steps = r.get("steps") or r.get("instructions") or r.get("method") or r.get("timeline") or []
    clean = []
    for st in steps:
        if isinstance(st, str):
            clean.append({"instruction": st, "visualCue": ""})
        elif isinstance(st, dict):
            txt = st.get("instruction") or st.get("translatedInstruction") or st.get("step") or st.get("text") or ""
            if txt:
                clean.append({"instruction": str(txt), "visualCue": str(st.get("visualCue") or "")})
    ings = [x for x in (_clean_ingredient(i) for i in (r.get("ingredients") or [])) if x]
    if not r.get("title") or len(clean) < 2 or len(ings) < 2:
        return None
    r["steps"] = clean
    r["ingredients"] = ings
    r["naniTips"] = [str(t) for t in (r.get("naniTips") or []) if str(t).strip()][:5]
    r["isWinterSpecial"] = bool(r.get("isWinterSpecial", False))
    return r


def _chunks(text: str, size: int = 9000, overlap: int = 1000, limit: int = 8) -> list:
    if len(text) <= size:
        return [text]
    step = size - overlap
    parts = [text[i:i + size] for i in range(0, len(text), step)]
    if len(parts) > limit:   # sample evenly so a long compilation still gets every region represented
        idx = [round(i * (len(parts) - 1) / (limit - 1)) for i in range(limit)]
        parts = [parts[i] for i in idx]
    return parts


def _llm(system: str, user: str):
    """kitchen_assistant's LLM chain (the backend's), falling back to the editor's story LLM chain."""
    try:
        import kitchen_assistant as ka
        raw = ka.llm(system, [{"role": "user", "content": user}], json_mode=True, max_tokens=4000, timeout=60)[0]
        j = ka._json(raw)
        if isinstance(j, dict):
            return j
    except Exception as e:  # noqa: BLE001
        print("video recipes (kitchen llm) failed:", e, file=sys.stderr)
    try:
        from story_director import _call_story_llm_json
        j, _src = _call_story_llm_json(system, user)
        return j if isinstance(j, dict) else None
    except Exception as e:  # noqa: BLE001
        print("video recipes (story llm) failed:", e, file=sys.stderr)
    return None


def _one(chunk: str, inp: dict) -> list:
    dishes = [str(d) for d in (inp.get("dishes") or []) if d]
    ctx = []
    if inp.get("dish"):
        ctx.append(f"Dish made in this video (identified by the editor): {inp['dish']}")
    if inp.get("background"):
        ctx.append(f"About the dish: {inp['background']}")
    if dishes:
        ctx.append(f"Dishes already detected (may be INCOMPLETE - find every other distinct dish too): {dishes}")
    if inp.get("visualSteps"):
        ctx.append("Steps seen on camera, in order (some were done without talking, e.g. grinding in the mixer): "
                   + json.dumps(inp["visualSteps"][:40], ensure_ascii=False))
    if inp.get("language") and inp["language"] != "en":
        ctx.append(f"Spoken language: {inp['language']} (transcript in Roman Hinglish or Devanagari)")
    user = "\n".join(ctx) + f"\n\nTRANSCRIPT (the cook's own voice only):\n{chunk}"
    j = _llm(SYS, user)
    if isinstance(j, dict) and isinstance(j.get("recipes"), list):
        return [x for x in (_norm(r) for r in j["recipes"] if isinstance(r, dict)) if x]
    return []


def _key(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(title).lower()).strip()


_STOP = {"ka", "ki", "ke", "da", "di", "de", "the", "and", "aur", "with", "recipe", "nani", "s", "style", "homemade", "special", "a", "of"}


def _tokens(title: str) -> set:
    t = re.sub(r"\(.*?\)", " ", str(title).lower())
    return {w for w in re.findall(r"[a-z0-9]+", t) if w not in _STOP}


def same_dish(a: str, b: str) -> bool:
    """'Gajar Halwa' == 'Gajar ka Halwa' == 'Gajar Ka Halwa (250g)'; 'Gajar Halwa' != 'Gajar Kheer'."""
    x, y = _key(re.sub(r"\(.*?\)", " ", str(a))), _key(re.sub(r"\(.*?\)", " ", str(b)))
    if len(x) < 3 or len(y) < 3:
        return False
    if x == y or x in y or y in x:
        return True
    ta, tb = _tokens(a), _tokens(b)
    return bool(ta) and bool(tb) and (ta <= tb or tb <= ta)


def find_existing_recipe(title: str, recipes: list) -> dict | None:
    for r in recipes or []:
        if isinstance(r, dict) and same_dish(r.get("title", ""), title):
            return r
    return None


def _said(expr: str, transcript_norm: str) -> bool:
    toks = re.findall(r"\w+", str(expr).lower())
    if not toks:
        return False
    return " ".join(toks) in transcript_norm


def build_recipes(inp: dict) -> list:
    from concurrent.futures import ThreadPoolExecutor
    transcript = str(inp.get("transcript", ""))
    chunks = _chunks(transcript)
    with ThreadPoolExecutor(max_workers=2) as ex:
        results = list(ex.map(lambda c: _one(c, inp), chunks))
    merged, seen = [], []
    for res in results:
        for r in res:
            if inp.get("dish") and len(chunks) == 1 and same_dish(r["title"], inp["dish"]):
                r["title"] = str(inp["dish"]).strip()  # the editor's dish name, so the book matches the video
            k = _key(r["title"])
            if any(k == s or k in s or s in k or same_dish(k, s) for s in seen):
                continue
            seen.append(k)
            merged.append(r)
    # her words must really be in the transcript: an invented "thoda sa" is cleared and the amount marked to confirm
    t_norm = " ".join(re.findall(r"\w+", transcript.lower()))
    for r in merged:
        for ing in r["ingredients"]:
            if ing.get("originalExpression") and not _said(ing["originalExpression"], t_norm):
                ing["originalExpression"] = ""
                ing["needsUserConfirmation"] = True
    for r in merged[:3]:
        try:
            _andaaz_pass(r, inp, transcript, t_norm)
        except Exception as e:  # noqa: BLE001
            print(f"[andaaz] skipped: {str(e)[:120]}", file=sys.stderr)
    return merged


def _rows_for(inp: dict, transcript: str) -> list:
    rows = [r for r in (inp.get("segments") or []) if isinstance(r, dict) and str(r.get("text") or "").strip()]
    if rows:
        return rows
    parts = [p.strip() for p in re.split(r"(?<=[.!?\u0964])\s+|\n+", transcript) if p.strip()]
    return [{"clip": None, "start": None, "end": None, "text": p} for p in parts[:400]]


def _andaaz_pass(r: dict, inp: dict, transcript: str, t_norm: str) -> None:
    """AWS Strands 'Andaaz-Se' archivist: links each amount to the words she really said (and when), converts home
    measures with the deterministic converter, and adds a short glossary of her kitchen words. Everything the agent
    returns is re-checked here: a phrase that is not in the transcript is dropped, numbers come only from
    convert_hindi_measure, and an amount is only filled where the draft had none."""
    from strands_andaaz_agent import align_andaaz_se_with_strands
    rows = _rows_for(inp, transcript)
    res, info = align_andaaz_se_with_strands(rows, inp.get("visualSteps") or [], inp.get("dish") or "", recipe=r,
                                             convert=convert_hindi_measure)
    if not info.get("ok") or not isinstance(res, dict):
        return
    kept = []
    for a in (res.get("alignments") or [])[:40]:
        if not isinstance(a, dict):
            continue
        phrase = str(a.get("spokenPhrase") or "").strip()
        name = str(a.get("ingredient") or "").strip().lower()
        if not phrase or not name or not _said(phrase, t_norm):
            continue
        hit = next((row for row in rows if phrase.lower() in str(row.get("text", "")).lower()), None)
        rec = {"ingredient": a.get("ingredient"), "spokenPhrase": phrase,
               "clip": hit.get("clip") if hit else None, "timestampSec": hit.get("start") if hit else None,
               "visualCue": str(a.get("visualCue") or "")[:160]}
        conv = convert_hindi_measure(phrase)
        if conv:
            q, unit, vague = conv
            rec.update(standardQuantity=q, standardUnit=unit, needsUserConfirmation=bool(vague or q is None))
        kept.append(rec)
        ing = next((i for i in r["ingredients"] if name in i["name"].lower() or i["name"].lower() in name), None)
        if ing and conv and not ing.get("originalExpression"):
            q, unit, vague = conv
            ing["originalExpression"] = phrase
            if q is not None and ing["estimatedQuantity"] <= 0 and unit:
                ing["estimatedQuantity"] = int(q) if float(q).is_integer() else q
                ing["unit"] = unit
                ing["needsUserConfirmation"] = bool(vague)
            elif vague:
                ing["needsUserConfirmation"] = True
    gloss = []
    for g in (res.get("glossary") or [])[:12]:
        if isinstance(g, dict) and g.get("term") and g.get("meaning") and _said(str(g["term"]), t_norm):
            gloss.append({"term": str(g["term"])[:40], "meaning": str(g["meaning"])[:160]})
    r["andaazAlignments"] = kept
    r["culinaryGlossary"] = gloss[:8]
    r["archivedBy"] = {k: info.get(k) for k in ("agent", "provider", "model", "toolCalls")} | {"agent": "andaaz-se-archivist"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in-b64")
    ap.add_argument("--in-file")   # long transcripts do not fit on a Windows command line
    a = ap.parse_args()
    if a.in_file:
        with open(a.in_file, encoding="utf-8") as fh:
            inp = json.load(fh)
    else:
        inp = json.loads(base64.b64decode(a.in_b64).decode("utf-8"))
    print("VIDEO_RECIPES_JSON:" + json.dumps({"recipes": build_recipes(inp)}, ensure_ascii=False))


if __name__ == "__main__":
    main()

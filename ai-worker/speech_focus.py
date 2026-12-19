"""
Speech focus for the Nani's Kitchen AI editor.

1. detect_speech_language - Whisper auto-detects the spoken language on a sample of the clip, so Hindi /
   Hinglish speech is transcribed as Hindi instead of being forced (and garbled) into English.
2. romanize_segments      - Devanagari transcripts -> Roman Hinglish captions, word for word, so the word
   timings stay exact.
3. mark_background_speech - finds lines that are NOT the main cook talking about the dish: the camera person
   ("move left", "is it recording?"), people in the background, TV / phone, mic tests and Whisper
   hallucinations in noise. Those lines are left out of the story, out of the captions and muted in the cut.
4. plan_project           - multi-clip projects: ONE dish for all clips, and takes that are only mic tests /
   setup are skipped.
"""
from __future__ import annotations

import json
import os
import re
import subprocess

import numpy as np

DEVANAGARI = re.compile(r"[ऀ-ॿ]")
ARABIC = re.compile(r"[؀-ۿ]")
HINDI_FAMILY = {"hindi": "hi", "urdu": "hi", "punjabi": "hi", "hi": "hi", "ur": "hi", "pa": "hi",
                "marathi": "mr", "mr": "mr", "gujarati": "hi", "gu": "hi", "nepali": "hi", "ne": "hi"}
OTHER_VOICE = {"camera", "test", "background", "other_speaker"}
HALLUCINATIONS = {"thank you", "thank you very much", "thanks for watching", "thank you for watching", "you", "bye",
                  "bye bye", "please subscribe", "subscribe", "like and subscribe", "music", "applause", "silence",
                  "hmm", "uh", "um", "okay", "ok"}


# ------------------------------------------------------------------------------------------------
# 1. Spoken language
# ------------------------------------------------------------------------------------------------
def detect_speech_language(ffmpeg: str, clip_path: str, duration: float, tmpdir: str) -> dict:
    """Returns {"language": "hi"|"en"|"mr"|..., "detected": raw name, "source": ...}. Falls back to 'en'."""
    from transcriber import _detect_speech_intervals, _extract_mp3_16k, _multipart_post
    key = os.environ.get("GROQ_API_KEY")
    if not key:
        return {"language": "en", "detected": "", "source": "no-groq-key"}
    try:
        iv = _detect_speech_intervals(ffmpeg, clip_path, duration) or [(0.0, min(duration, 40.0))]
    except Exception:  # noqa: BLE001
        iv = [(0.0, min(duration, 40.0))]
    # the longest voiced stretch from the middle part of the clip (openings are often mic checks)
    iv = sorted(iv, key=lambda x: (x[1] - x[0]) * (1.3 if 0.15 * duration < x[0] < 0.85 * duration else 1.0), reverse=True)
    st, en = iv[0]
    st = max(0.0, st)
    dur = max(4.0, min(40.0, en - st))
    sample = os.path.join(tmpdir, "lang_probe.mp3")
    if not _extract_mp3_16k(ffmpeg, clip_path, sample, start_sec=st, dur_sec=dur):
        return {"language": "en", "detected": "", "source": "extract-failed"}
    try:
        data = _multipart_post("https://api.groq.com/openai/v1/audio/transcriptions",
                               {"Authorization": f"Bearer {key}", "User-Agent": "curl/8.5.0"},
                               [("model", "whisper-large-v3"), ("response_format", "verbose_json")],
                               "file", sample, "audio/mpeg") or {}
    except Exception as e:  # noqa: BLE001
        return {"language": "en", "detected": "", "source": f"probe-error: {str(e)[:80]}"}
    raw = str(data.get("language") or "").strip().lower()
    text = str(data.get("text") or "")
    lang = HINDI_FAMILY.get(raw)
    if not lang and (DEVANAGARI.search(text) or ARABIC.search(text)):
        lang = "hi"
    return {"language": lang or ("en" if raw in ("english", "en", "") else raw[:2]), "detected": raw,
            "source": "whisper-large-v3 probe", "sample": [round(st, 1), round(st + dur, 1)], "sampleText": text[:160]}


# ------------------------------------------------------------------------------------------------
# 2. Devanagari -> Roman Hinglish (word for word, timings untouched)
# ------------------------------------------------------------------------------------------------
def _seg_words(sg: dict) -> list:
    ws = sg.get("words") or []
    return [str(w.get("word", "")).strip() for w in ws] if ws else str(sg.get("text", "")).split()


def romanize_segments(segments: list, llm_fn) -> dict:
    """In place. Returns a small report."""
    todo = [i for i, sg in enumerate(segments) if DEVANAGARI.search(str(sg.get("text", "")))]
    rep = {"lines": len(todo), "romanized": 0, "proportional": 0}
    if not todo or llm_fn is None:
        return rep
    system = (
        "You transliterate Hindi kitchen speech for Instagram captions. For every line, convert EACH word separately "
        "into the Roman (Hinglish) spelling Indians use on Instagram: गाजर->gajar, कद्दूकस->kaddukas, डालो->daalo, "
        "दूध->doodh, घी->ghee, चीनी->cheeni, हलवा->halwa, धीरे->dheere. English words written in Devanagari go back to "
        "normal English spelling (पैन->pan, ओके->okay, मिनट->minute). Do NOT translate and do NOT add or drop words: "
        "the output list for a line must have EXACTLY the same number of items, in the same order. Punctuation stays "
        "attached to its word. Return ONLY JSON: {\"lines\":[{\"i\":0,\"w\":[\"...\"]}]}"
    )
    for b in range(0, len(todo), 35):
        batch = todo[b:b + 35]
        user = json.dumps({"lines": [{"i": i, "w": _seg_words(segments[i])} for i in batch]}, ensure_ascii=False)
        res = None
        for _try in range(2):
            try:
                res, _src = llm_fn(system, user)
            except Exception:  # noqa: BLE001
                res = None
            if res:
                break
        got = {}
        for ln in (res or {}).get("lines") or []:
            try:
                got[int(ln.get("i"))] = [str(x).strip() for x in (ln.get("w") or []) if str(x).strip()]
            except Exception:  # noqa: BLE001
                continue
        for i in batch:
            new = got.get(i)
            if not new:
                continue
            sg = segments[i]
            ws = sg.get("words") or []
            if ws:
                if len(new) == len(ws):
                    for w, nw in zip(ws, new):
                        w["word"] = nw
                else:  # spread the romanized words over the original time span
                    a, z = float(ws[0]["start"]), float(ws[-1]["end"])
                    step = (z - a) / max(1, len(new))
                    sg["words"] = [{"word": nw, "start": round(a + k * step, 3), "end": round(a + (k + 1) * step, 3)} for k, nw in enumerate(new)]
                    rep["proportional"] += 1
                sg["text"] = " ".join(w["word"] for w in sg["words"])
            else:
                sg["text"] = " ".join(new)
            rep["romanized"] += 1
    return rep


# ------------------------------------------------------------------------------------------------
# 3. Background voices, camera-person talk, mic tests, hallucinations
# ------------------------------------------------------------------------------------------------
def _voice_band_pcm(ffmpeg: str, clip_path: str) -> np.ndarray | None:
    try:
        proc = subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-i", clip_path, "-vn", "-ac", "1", "-ar", "16000",
                               "-af", "highpass=f=120,lowpass=f=4000", "-f", "s16le", "-"], capture_output=True, timeout=240)
        if proc.returncode != 0 or not proc.stdout:
            return None
        return np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    except Exception:  # noqa: BLE001
        return None


def f0_track(pcm: np.ndarray, sr: int = 16000, frame: int = 640, hop: int = 320) -> tuple[np.ndarray, np.ndarray]:
    """Voice pitch (Hz) per 20 ms hop by normalized autocorrelation; 0 where unvoiced. Returns (times, f0)."""
    if pcm is None or pcm.size < frame * 2:
        return np.zeros(0), np.zeros(0)
    n = 1 + (pcm.size - frame) // hop
    lo, hi = sr // 400, sr // 70  # 70-400 Hz
    win = np.hanning(frame).astype(np.float32)
    f0 = np.zeros(n, np.float32)
    gate = 10 ** (-48 / 20)
    for b in range(0, n, 3000):
        idx = np.arange(b, min(n, b + 3000))
        fr = np.stack([pcm[i * hop: i * hop + frame] for i in idx]) * win
        rms = np.sqrt(np.mean(fr ** 2, axis=1))
        spec = np.fft.rfft(fr, 2 * frame, axis=1)
        ac = np.fft.irfft(np.abs(spec) ** 2, axis=1)[:, :frame]
        ac = ac / (ac[:, :1] + 1e-9)
        seg = ac[:, lo:hi]
        mx = seg.max(axis=1)
        # smallest lag reaching 90% of the best peak -> avoids sub-harmonic (octave-down) errors
        first = np.argmax(seg >= (0.9 * mx)[:, None], axis=1) + lo
        ok = (mx > 0.45) & (rms > gate)
        f0[idx] = np.where(ok, sr / first, 0.0)
    return np.arange(n) * hop / sr + frame / (2 * sr), f0


def _span(sg: dict) -> tuple[float, float]:
    ws = sg.get("words") or []
    if ws:
        return float(ws[0]["start"]), float(ws[-1]["end"])
    return float(sg.get("start", 0)), float(sg.get("end", 0))


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s']", " ", (t or "").lower())).strip()


def split_into_clauses(segments: list, min_words: int = 3) -> list:
    """Whisper often glues the camera person's line and the cook's next words into one segment; judge clauses instead."""
    out = []
    for sg in segments or []:
        ws = sg.get("words") or []
        if len(ws) < 2 * min_words:
            out.append(sg)
            continue
        groups, cur = [], []
        for k, w in enumerate(ws):
            cur.append(w)
            rest = len(ws) - k - 1
            if re.search(r"[.,?!;\u0964]$", str(w.get("word", "")).strip()) and len(cur) >= min_words and rest >= min_words:
                groups.append(cur)
                cur = []
        if cur:
            groups.append(cur)
        if len(groups) == 1:
            out.append(sg)
            continue
        for g in groups:
            out.append(dict(sg, start=round(float(g[0]["start"]), 2), end=round(float(g[-1]["end"]), 2),
                            text=" ".join(str(x["word"]).strip() for x in g), words=g))
    return out


def mark_background_speech(ffmpeg: str, clip_path: str, segments: list, dish: str, llm_fn, main_voice_only: bool = True,
                           notes: str = "", ref_pitch: float | None = None) -> dict:
    """
    ref_pitch: the cook's voice pitch learned from the long takes of the same project. A short clip (e.g. the closing
    talk, where the camera person prompts her for half the clip) cannot learn it reliably from itself.
    Flags segments that should not be in the reel. Returns
      {"keep": [segments], "dropped": [{start,end,text,why}], "muteRanges": [(a,b)], "refDb": float, "llmUsed": bool}
    The main cook speaks most of the time; the decision is made from what is said (camera person / background /
    off-topic) with loudness as a hint, plus hard rules for hallucinations and bracketed noise tags.
    """
    segments = split_into_clauses(segments)
    n = len(segments or [])
    out = {"keep": list(segments or []), "dropped": [], "muteRanges": [], "refDb": None, "llmUsed": False}
    if n == 0:
        return out
    pcm = _voice_band_pcm(ffmpeg, clip_path)
    dbs = []
    for sg in segments:
        a, b = _span(sg)
        if pcm is None or b <= a:
            dbs.append(None)
            continue
        x = pcm[int(a * 16000): int(b * 16000)]
        dbs.append(float(20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-6)) if x.size > 400 else None)
    valid = [(d, _span(s)[1] - _span(s)[0]) for d, s in zip(dbs, segments) if d is not None]
    ref = None
    if valid:
        order = sorted(valid)
        half, acc = sum(w for _d, w in order) / 2.0, 0.0
        for d, w in order:
            acc += w
            if acc >= half:
                ref = d
                break
    out["refDb"] = round(ref, 1) if ref is not None else None
    rel = [round(d - ref, 1) if (d is not None and ref is not None) else None for d in dbs]

    # voice pitch per line: the main cook's typical pitch is learned from the whole clip; a line in a clearly
    # different voice (e.g. a man's voice when the cook is a woman) is someone else, however loud and clear it is
    tt, ff = f0_track(pcm) if pcm is not None else (np.zeros(0), np.zeros(0))
    f0s, nv = [], []
    for sg in segments:
        a, b = _span(sg)
        m = (tt >= a) & (tt <= b) & (ff > 0)
        nv.append(int(m.sum()))
        f0s.append(float(np.median(ff[m])) if m.sum() >= 8 else None)
    pv = [(f, w) for f, w in zip(f0s, nv) if f]
    ref_f0 = None
    if pv:
        order = sorted(pv)
        half, acc = sum(w for _f, w in order) / 2.0, 0.0
        for f, w in order:
            acc += w
            if acc >= half:
                ref_f0 = f
                break
    known_ref = bool(ref_pitch and 70.0 < float(ref_pitch) < 400.0)
    if known_ref:
        ref_f0 = float(ref_pitch)
    out["mainPitchHz"] = round(ref_f0) if ref_f0 else None
    out["pitchFrom"] = "project" if known_ref else "clip"
    pitch_other = set()
    if ref_f0 and main_voice_only:
        # lower voice (a man next to a woman cook): 1.28x apart is clear; higher: only very different (a child) - an
        # excited cook's pitch rises a lot, so the upper bound is generous
        def differs(f, strong=True):
            r = f / ref_f0
            return (r < 1 / (1.28 if strong else 1.18)) or (r > (1.65 if strong else 1.5))
        cand = {i for i, f in enumerate(f0s) if f and nv[i] >= 10 and differs(f)}
        # short / unmeasurable lines right next to a different-voice line belong to that speaker (a quick "tava?")
        changed = True
        while changed:
            changed = False
            for i, sg in enumerate(segments):
                if i in cand:
                    continue
                a, b = _span(sg)
                if b - a > 2.2 or (f0s[i] and not differs(f0s[i], strong=False)):
                    continue
                for j in (i - 1, i + 1):
                    if j in cand and 0 <= j < len(segments):
                        ja, jb = _span(segments[j])
                        if min(abs(a - jb), abs(ja - b)) <= 1.2:
                            cand.add(i)
                            changed = True
                            break
        tot = sum(nv) or 1
        if known_ref or sum(nv[i] for i in cand) < 0.5 * tot:  # a "different voice" can never be the majority of the speech
            pitch_other = set(cand)

    why, kind_of = {}, {}
    # hard rules: noise tags, Whisper hallucinations in noise, loops of the same sentence
    for i, sg in enumerate(segments):
        t = str(sg.get("text", "")).strip()
        nt = _norm(t)
        if not nt or re.fullmatch(r"[\[\(\*].*[\]\)\*]", t):
            why[i] = "noise tag / no words"
        elif nt in HALLUCINATIONS and (rel[i] is None or rel[i] < -4):
            why[i] = "filler in background noise"
        elif i >= 2 and len(nt.split()) >= 3 and nt == _norm(segments[i - 1].get("text", "")) == _norm(segments[i - 2].get("text", "")):
            why[i] = "repeated line (transcription loop)"
        elif i in pitch_other:
            why[i] = (f"different voice ({f0s[i]:.0f} Hz vs cook {ref_f0:.0f} Hz)" if f0s[i] else "next to a different-voice line")
            kind_of[i] = "other_speaker"

    # meaning-based pass: who is speaking and is it about the cooking
    if llm_fn is not None:
        rows = [f"{i}|{float(sg.get('start', 0)):.1f}s|{'' if rel[i] is None else rel[i]}dB|"
                f"{'' if not (f0s[i] and ref_f0) else ('same' if abs(np.log(f0s[i] / ref_f0)) < np.log(1.2) else f'{f0s[i]:.0f}Hz')}|"
                f"{str(sg.get('text', '')).strip()[:150]}"
                for i, sg in enumerate(segments) if i not in why]
        system = (
            "You clean the transcript of a home cooking video before it is edited. The MAIN COOK talks to the viewer "
            "about the dish most of the time. Mark lines that must NOT appear in the final video:\n"
            "- the camera person or a helper giving directions or talking to the cook instead of the viewer: 'move a bit "
            "left', 'zoom in', 'is it recording?', 'start now', 'one more time', 'stop, stop', and the same in Hindi / "
            "Hinglish: 'phone se position le lo', 'start karo', 'aaram se karo', 'thoda side ho jao', 'ruko ruko', "
            "'ho gaya?', 'chalu hai?', 'dobara bolo';\n"
            "- mic / camera tests: 'hello hello', 'one two three', 'am I audible';\n"
            "- other people talking in the background, side conversations, TV, phone calls, kids;\n"
            "- talk unrelated to the cooking (family chat, complaints), and garbled lines where you cannot tell at all what "
            "is meant. A line with imperfect words that still names an ingredient, quantity, heat level or action (e.g. "
            "'cheeni ... dheemi aanch', 'ghee daalo') is NOT garbled - keep it.\n"
            "KEEP everything the cook says about the dish, ingredients, quantities, steps, tips, memories of the dish "
            "and reactions to it, even if casual. When unsure, KEEP. The dB column is loudness relative to the typical "
            "line: a much quieter line (e.g. -12 dB) is more likely someone away from the mic. The pitch column says "
            "whether the line is in the cook's own voice ('same') or a different voice (its pitch in Hz): a different "
            "voice giving instructions ('tawa palat', 'aise kar', 'idhar dikhao') is the camera person.\n"
            "For each dropped line give kind: camera (camera person / helper), test (mic or camera test), background "
            "(other people, TV, phone), offtopic (the cook talking about something unrelated) or garbled (speech recognition "
            "nonsense).\n"
            "Return ONLY JSON: {\"drop\":[{\"id\":12,\"kind\":\"camera\",\"why\":\"short reason\"}]}"
        )
        drops, kinds = {}, {}
        for b in range(0, len(rows), 160):
            chunk = rows[b:b + 160]
            try:
                res, _src = llm_fn(system, f"Dish: {dish or 'unknown'}\n"
                                   + (f"Editor's notes from the cook's family: {notes}\n" if notes else "")
                                   + f"Main cook's voice pitch: {round(ref_f0) if ref_f0 else 'unknown'} Hz\n"
                                   "LINES (id|time|loudness|voice pitch: 'same' = the cook's voice|text):\n" + "\n".join(chunk))
            except Exception:  # noqa: BLE001
                res = None
            if res is not None:
                out["llmUsed"] = True
            for d in (res or {}).get("drop") or []:
                try:
                    k = int(d.get("id"))
                except Exception:  # noqa: BLE001
                    continue
                if 0 <= k < n and k not in why:
                    drops[k] = str(d.get("why") or "not the main cook")[:60]
                    kinds[k] = str(d.get("kind") or "background").lower()
        # guard: other-voice decisions covering almost half the lines mean the model misunderstood - keep clear cases only
        voice_ids = [k for k in drops if kinds.get(k) in OTHER_VOICE]
        if len(voice_ids) > 0.45 * n:
            for k in voice_ids:
                if rel[k] is None or rel[k] >= -8:
                    drops.pop(k, None)
        why.update(drops)
        kind_of.update(kinds)
    else:
        for i in range(n):
            if i not in why and rel[i] is not None and rel[i] < -15 and len(str(segments[i].get("text", "")).split()) <= 6:
                why[i] = "far from the mic (quiet)"
                kind_of[i] = "background"

    keep, dropped, mute = [], [], []
    for i, sg in enumerate(segments):
        if i in why:
            a, b = _span(sg)
            kd = kind_of.get(i, "noise")
            # other people's voices are muted in the cut; the cook's own unclear / off-topic lines are only left out of
            # the story and the captions (muting them would cut her voice out of the shot)
            muted = kd in OTHER_VOICE
            dropped.append({"start": round(a, 2), "end": round(b, 2), "text": str(sg.get("text", ""))[:120], "why": why[i],
                            "kind": kd, "muted": muted, "relDb": rel[i]})
            if muted:
                mute.append((max(0.0, a - 0.08), b + 0.12))
        else:
            keep.append(sg)
    out.update({"keep": keep, "dropped": dropped, "muteRanges": mute})
    return out


def mute_ranges_for(clip_ranges: list, start: float, end: float) -> list:
    """Clip-relative [(a,b)] of muted background speech inside [start, end]."""
    out = []
    for a, b in clip_ranges or []:
        if b <= start or a >= end:
            continue
        out.append((round(max(0.0, a - start), 3), round(min(end, b) - start, 3)))
    return out


# ------------------------------------------------------------------------------------------------
# 4. Multi-clip project: one dish, skip mic tests / setup takes
# ------------------------------------------------------------------------------------------------
def plan_project(clips: list, title: str, llm_fn, notes: str = "") -> dict:
    """
    clips: [{"i", "name", "dur", "text", "hasSpeech", "sheet" (b64 jpeg or None)}]
    Returns {"dish", "background", "skip": {i: why}, "source"}.
    """
    out = {"dish": "", "background": "", "skip": {}, "order": [], "closing": [], "source": "none"}
    if llm_fn is None or not clips:
        return out
    lines = []
    for c in clips:
        lines.append(f"CLIP {c['i']} ({c['name']}, {c['dur']:.0f}s, image {c['i']}): "
                     + (c["text"][:1400] if c.get("hasSpeech") else "[no speech]"))
    images = [c["sheet"] for c in clips if c.get("sheet")]
    system = (
        "Several raw clips (in recording order) were filmed for ONE home cooking video. Frame strips of the clips are "
        "attached in the same order. Decide:\n"
        "1. dish: the ONE dish being made across the clips, in the name Indian home cooks use (e.g. 'Gajar ka Halwa'). "
        "Speech may be Hindi/Hinglish and partly garbled by speech recognition - read through it.\n"
        "2. background: one plain sentence (max 14 words) telling a viewer what is being made and what goes into it, "
        "only from what the clips show or say.\n"
        "3. skip: clips that contain NO part of the cooking at all - only a mic / camera test ('hello hello', 'one two "
        "three', 'am I audible'), an accidental recording, or setup with nothing cooking on screen. Never skip a clip "
        "that shows any cooking step, ingredient or the finished dish, and never skip one where the cook introduces the "
        "dish, lists ingredients or quantities, or talks about the dish (that is the intro). When unsure, keep it.\n"
        "4. order: ALL clip numbers in the order things happened in the kitchen (file names can be out of order): "
        "intro / ingredients first, then preparation, cooking, and the finished dish last.\n"
        "5. closing: clips recorded AFTER the dish was ready in which the cook talks about the finished dish (taste, when it "
        "is made - winter, weddings, festivals - memories). They play after the finished-dish shot as the ending.\n"
        "Return ONLY JSON: {\"dish\":\"...\",\"background\":\"...\",\"skip\":[{\"clip\":0,\"why\":\"...\"}],"
        "\"order\":[0,1,2],\"closing\":[2]}"
    )
    try:
        res, src = llm_fn(system, f"Title given by the user: {title or '-'}\n" + (f"Editor's notes: {notes}\n" if notes else "")
                          + "\n" + "\n\n".join(lines), inline_images=images or None)
    except TypeError:
        res, src = llm_fn(system, f"Title given by the user: {title or '-'}\n\n" + "\n\n".join(lines))
    except Exception as e:  # noqa: BLE001
        res, src = None, f"error: {str(e)[:80]}"
    if not res:
        out["source"] = str(src)
        return out
    out["source"] = str(src)
    out["dish"] = str(res.get("dish") or "").strip()[:60]
    out["background"] = str(res.get("background") or "").strip()[:120]
    ids = {c["i"] for c in clips}
    for s in res.get("skip") or []:
        try:
            k = int(s.get("clip"))
        except Exception:  # noqa: BLE001
            continue
        if k in ids:
            out["skip"][k] = str(s.get("why") or "not part of the cooking")[:80]
    order = []
    for k in res.get("order") or []:
        try:
            k = int(k)
        except Exception:  # noqa: BLE001
            continue
        if k in ids and k not in order:
            order.append(k)
    out["order"] = order + [c["i"] for c in clips if c["i"] not in order]
    closing = []
    for k in res.get("closing") or []:
        try:
            k = int(k)
        except Exception:  # noqa: BLE001
            continue
        if k in ids:
            closing.append(k)
    out["closing"] = closing[:2] if len(closing) < len(clips) else []
    for k in out["closing"]:
        out["skip"].pop(k, None)  # the closing talk is wanted, never skipped
    # never skip everything, and never skip long takes (a long take always holds some cooking)
    long_ids = {c["i"] for c in clips if c["dur"] >= 60}
    out["skip"] = {k: v for k, v in out["skip"].items() if k not in long_ids}
    if len(out["skip"]) >= len(clips):
        out["skip"] = {}
    return out


# ------------------------------------------------------------------------------------------------
# 5. Caption proofreading (word for word, so timings stay exact)
# ------------------------------------------------------------------------------------------------
def proofread_segments(segments: list, dish: str, llm_fn, notes: str = "") -> dict:
    """In place: fixes clearly misheard words in the cook's lines using the cooking context. Returns a report."""
    rep = {"lines": len(segments or []), "fixedLines": 0, "examples": [], "unclearRanges": []}
    if llm_fn is None or not segments:
        return rep
    system = (
        f"These are speech-recognition captions (Roman Hinglish / English) of a home cook making {dish or 'a dish'}. "
        "Fix ONLY words that were clearly misheard, using the cooking context and the neighbouring lines: e.g. "
        "'chheodne ke liye dhokhe' -> 'chheelne ke liye dho ke', 'gaijar' -> 'gajar', 'kaddukash' -> 'kaddukas', "
        "'ilaychi', 'kishmish', 'badaam', 'dheemi aanch'. Keep the cook's own words, grammar and style - do not "
        "translate, paraphrase, shorten or add. Each output line must have EXACTLY as many items as its input line; use "
        "\"\" for a word that is pure noise. If a line is already fine, return it unchanged.\n"
        "Add \"unclear\": true ONLY to a line a Hindi speaker could not understand at all - mostly invented / "
        "non-existent words (garbled recognition). Its caption will be hidden (the audio stays). Short, simple or slightly "
        "wrong lines ('log par poora pakana chahiye', 'aai se', 'tawa khaala') are NOT unclear: fix them or keep them. "
        "When in doubt, it is not unclear.\n"
        "Return ONLY JSON: {\"lines\":[{\"i\":0,\"w\":[\"...\"],\"unclear\":false}]}"
    )
    for b in range(0, len(segments), 40):
        batch = list(range(b, min(len(segments), b + 40)))
        payload = {"lines": [{"i": i, "w": _seg_words(segments[i])} for i in batch]}
        try:
            res, _src = llm_fn(system, (f"Editor's notes: {notes}\n" if notes else "") + json.dumps(payload, ensure_ascii=False))
        except Exception:  # noqa: BLE001
            res = None
        for ln in (res or {}).get("lines") or []:
            try:
                i = int(ln.get("i"))
            except Exception:  # noqa: BLE001
                continue
            if i not in batch:
                continue
            sg = segments[i]
            if ln.get("unclear") is True:
                sg["unclear"] = True
                rep["unclearRanges"].append((float(sg.get("start", 0.0)), float(sg.get("end", 0.0)), str(sg.get("text", ""))[:60]))
                continue
            ws = sg.get("words") or []
            new = [str(x).strip() for x in (ln.get("w") or [])]
            if not ws or len(new) != len(ws):
                continue
            if [str(w.get("word", "")).strip() for w in ws] == new:
                continue
            before = sg.get("text", "")
            keep = []
            for w, nw in zip(ws, new):
                if nw:
                    w["word"] = nw
                    keep.append(w)
            if not keep:
                continue
            sg["words"] = keep
            sg["text"] = " ".join(w["word"] for w in keep)
            rep["fixedLines"] += 1
            if len(rep["examples"]) < 12:
                rep["examples"].append({"from": before[:90], "to": sg["text"][:90]})
    return rep

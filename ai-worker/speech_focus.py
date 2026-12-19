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

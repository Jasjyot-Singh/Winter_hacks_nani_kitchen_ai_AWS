"""
Caption Sync Engine for the Nani's Kitchen AI editor.

Why captions used to appear early:
  * captions were LLM summaries whose words were paired by index with spoken word timings;
  * the whole caption appeared at clip start, which includes visual pre-roll before speech;
  * Whisper word starts often sit in the silence before the word.

This module builds verbatim, phrase-by-phrase captions on the FINAL EDITED TIMELINE:
  1. Transcribe the assembled voice track (before music is mixed) with word timestamps, so cuts,
     cross-fades and speed changes can never misalign captions. Falls back to mapping the source
     transcript's word times through the edit timeline.
  2. Reconcile text with the full-context source transcript (better spelling of dish words).
  3. Group words into short readable phrases (pauses, punctuation, line length, never across cuts).
  4. Snap every phrase start to the real acoustic speech onset (energy envelope), and shift the
     phrase's word timings with it.
  5. Verify: measure caption-start vs. speech-onset offsets and flag early/late/no-speech phrases.
"""
from __future__ import annotations

import difflib
import os
import re
import subprocess
import time

import numpy as np

SR = 16000
HOP = 160  # 10 ms


def _norm(tok: str) -> str:
    return re.sub(r"[^\w']", "", (tok or "").lower(), flags=re.UNICODE)


# --------------------------------------------------------------------------------------------
# Audio helpers
# --------------------------------------------------------------------------------------------
def extract_voice_wav(ffmpeg: str, media_path: str, out_wav: str) -> bool:
    """Plain 16 kHz mono PCM (no denoise/loudnorm/mp3: those can add latency to timestamps)."""
    try:
        subprocess.run(
            [ffmpeg, "-nostdin", "-y", "-i", media_path, "-vn", "-ac", "1", "-ar", str(SR), "-c:a", "pcm_s16le", out_wav],
            check=True, capture_output=True, timeout=120,
        )
        return os.path.exists(out_wav) and os.path.getsize(out_wav) > 4000
    except Exception:
        return False


def load_energy_envelope(wav_path: str) -> dict | None:
    """10 ms log-energy envelope + adaptive speech threshold."""
    try:
        with open(wav_path, "rb") as f:
            raw = f.read()
        data_idx = raw.find(b"data")
        pcm = raw[data_idx + 8:] if data_idx >= 0 else raw[44:]
        y = np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype=np.int16).astype(np.float32) / 32768.0
        if len(y) < SR // 2:
            return None
        # light high-pass via first difference to suppress rumble before measuring energy
        y = np.append(y[0], y[1:] - 0.95 * y[:-1])
        n = len(y) // HOP
        frames = y[: n * HOP].reshape(n, HOP)
        e_db = 10.0 * np.log10(np.mean(frames ** 2, axis=1) + 1e-10)
        floor = float(np.percentile(e_db, 15))
        peak = float(np.percentile(e_db, 92))
        thr = floor + 0.38 * max(6.0, peak - floor)
        return {"e": e_db, "thr": thr, "floor": floor, "peak": peak, "n": n}
    except Exception:
        return None


def find_onset(env: dict, t: float, before: float = 0.30, after: float = 0.45) -> float | None:
    """Speech onset closest to t: a frame above threshold for >=40 ms preceded by >=60 ms below it."""
    if not env:
        return None
    e, thr, n = env["e"], env["thr"], env["n"]
    i0 = max(4, int((t - before) * 100))
    i1 = min(n - 4, int((t + after) * 100))
    best, best_d = None, None
    for i in range(i0, i1):
        if e[i] >= thr and np.all(e[i:i + 4] >= thr - 2.0) and np.all(e[max(0, i - 6):i] < thr):
            cand = i / 100.0
            d = abs(cand - t)
            if best_d is None or d < best_d:
                best, best_d = cand, d
    if best is None:
        # Already speaking at t (no rising edge): treat t as valid if energy is high there
        k = int(t * 100)
        if 0 <= k < n and e[k] >= thr:
            return t
    return best


def speech_ratio(env: dict, t0: float, t1: float) -> float:
    if not env or t1 <= t0:
        return 0.0
    a, b = max(0, int(t0 * 100)), min(env["n"], int(t1 * 100))
    if b <= a:
        return 0.0
    return float(np.mean(env["e"][a:b] >= env["thr"] - 3.0))


def find_first_sustained_onset(env: dict, a: float, b: float, sustain_frames: int = 10, pre_quiet: int = 5) -> float | None:
    """First rising edge in [a, b] followed by >= sustain_frames*10 ms of voiced energy."""
    if not env or b <= a:
        return None
    e, thr, n = env["e"], env["thr"], env["n"]
    i0, i1 = max(pre_quiet, int(a * 100)), min(n - sustain_frames, int(b * 100))
    for i in range(i0, i1):
        if e[i] >= thr and np.mean(e[i:i + sustain_frames] >= thr - 3.0) >= 0.8 and np.all(e[i - pre_quiet:i] < thr):
            return i / 100.0
    return None


def fix_stretched_words(words: list, env: dict | None, max_dur: float = 0.9) -> int:
    """
    Whisper often stretches a short word ('okay', 'and') across a pause, gluing it to the end of the
    previous sentence. A word longer than max_dur that spans silence is moved to the last voice
    burst inside its span (right before the next word).
    """
    if not env or not words:
        return 0
    fixed = 0
    edges = _rising_edges(env)
    for i, w in enumerate(words):
        ws, we = float(w["start"]), float(w["end"])
        if we - ws <= max_dur or speech_ratio(env, ws, we) >= 0.65:
            continue
        nxt = float(words[i + 1]["start"]) if i + 1 < len(words) else we
        lim = min(we, nxt) - 0.08
        cand = edges[(edges >= ws + 0.25) & (edges <= lim)] if len(edges) else []
        if len(cand):
            new_st = float(cand[-1])
            w["start"] = round(new_st, 3)
            w["end"] = round(max(new_st + 0.12, min(we, nxt - 0.02, new_st + 0.6)), 3)
            fixed += 1
    return fixed


def anchor_word_starts(words: list, env: dict | None, gap_min: float = 0.22) -> int:
    """
    Whisper places a word that follows a pause too EARLY (it starts the word inside the silence,
    sometimes by 1-2 s). For every word that follows a pause, move its start to the first
    sustained voice onset between the previous word's end and the next word's start.
    In continuous speech only tiny (<=120 ms) corrections towards a real onset are made, so a
    caption is never pushed late mid-sentence. Returns the number of re-anchored words.
    """
    if not env or not words:
        return 0
    fixed = 0
    for i, w in enumerate(words):
        ws, we = float(w["start"]), float(w["end"])
        prev_end = float(words[i - 1]["end"]) if i > 0 else 0.0
        nxt = float(words[i + 1]["start"]) if i + 1 < len(words) else we + 0.5
        voiced = speech_ratio(env, ws, ws + 0.15) >= 0.5
        if voiced:
            # Speech already present at the reported start: only allow a small move EARLIER to a rising edge.
            onset = find_onset(env, ws, before=0.25, after=0.04)
            if onset is not None and 0.03 <= ws - onset <= 0.25 and onset >= prev_end - 0.02:
                w["start"] = round(onset, 3)
                fixed += 1
        elif ws - prev_end >= gap_min * 0.5 or i == 0 or (we - ws) > 0.9:
            # Whisper started the word inside silence: move it to the first real voice onset after ws.
            onset = find_first_sustained_onset(env, ws, min(nxt, max(we + 0.3, ws + 0.6)), sustain_frames=6, pre_quiet=3)
            if onset is not None and onset - ws >= 0.03:
                w["start"] = round(onset, 3)
                w["end"] = round(max(onset + 0.08, we), 3)
                fixed += 1
    return fixed


# --------------------------------------------------------------------------------------------
# Local whisper.cpp with DTW token timestamps: the timing source of truth
# (cloud Whisper tends to start a word that follows a pause at the END of the previous speech burst)
# --------------------------------------------------------------------------------------------
_WCPP_BINS = [r"C:\whisper_cpp\Release\whisper-cli.exe", r"C:\whisper_cpp\whisper-cli.exe", r"D:\whisper_cpp\whisper-cli.exe"]
_WCPP_MODELS = [(r"C:\whisper_cpp\ggml-base.bin", "base"), (r"C:\whisper_cpp\ggml-base.en.bin", "base.en"),
                (r"C:\whisper_cpp\ggml-small-q5_1.bin", "small"), (r"C:\whisper_cpp\ggml-small.bin", "small")]
DTW_LAG = 0.14  # measured median lag of whisper.cpp DTW token times vs. the voice onset


def whisper_cpp_available() -> bool:
    return any(os.path.exists(b) for b in _WCPP_BINS) and any(os.path.exists(m) for m, _ in _WCPP_MODELS)


def whisper_cpp_dtw_words(wav: str, language: str = "en", tmpdir: str | None = None) -> list | None:
    import json as _json
    exe = next((b for b in _WCPP_BINS if os.path.exists(b)), None)
    model = next(((m, preset) for m, preset in _WCPP_MODELS if os.path.exists(m)), None)
    if not exe or not model:
        return None
    wav = os.path.abspath(wav)
    lang = (language or "en").lower()
    lang = lang if lang in ("en", "hi", "mr") else "auto"
    out_base = os.path.join(os.path.abspath(tmpdir) if tmpdir else os.path.dirname(wav), os.path.splitext(os.path.basename(wav))[0] + "_dtw")
    try:
        subprocess.run([exe, "-m", model[0], "-f", wav, "-l", lang, "-t", str(max(4, (os.cpu_count() or 8) - 2)),
                        "-dtw", model[1], "-nfa", "-ojf", "-of", out_base, "-np"],
                       capture_output=True, timeout=600, cwd=os.path.dirname(exe))
        with open(out_base + ".json", "r", encoding="utf-8", errors="ignore") as f:
            d = _json.load(f)
    except Exception:
        return None
    words = []
    for seg in d.get("transcription") or []:
        for t in seg.get("tokens") or []:
            tx = str(t.get("text", ""))
            if tx.startswith("[_") or not tx.strip():
                continue
            dt = float(t.get("t_dtw", -1)) / 100.0
            if dt < 0:
                dt = float((t.get("offsets") or {}).get("from", 0)) / 1000.0
            if tx.startswith(" ") or not words:
                words.append({"word": tx.strip(), "dtw": dt})
            else:
                words[-1]["word"] += tx
    words = [w for w in words if _norm(w["word"])]
    return words or None


def voice_onset_at(env: dict | None, t: float, before: float = 0.05, after: float = 0.25, quiet: float = 0.15) -> float | None:
    """A voice onset right at time t (preceded by >= quiet s of near-silence), else None."""
    if not env:
        return None
    for e in _rising_edges(env):
        if t - before <= e <= t + after and speech_ratio(env, e - quiet - 0.02, e - 0.02) <= 0.2:
            return float(e)
    return None


def envelope_lag_ms(env_a: dict | None, env_b: dict | None, max_lag: int = 50) -> int | None:
    """Cross-correlation lag (ms) of b relative to a, from 10 ms energy envelopes."""
    if not env_a or not env_b:
        return None
    a, b = env_a["e"], env_b["e"]
    n = min(len(a), len(b))
    if n < 300:
        return None
    a = a[:n] - a[:n].mean()
    b = b[:n] - b[:n].mean()
    best, best_l = None, 0
    for l in range(-max_lag, max_lag + 1):
        v = float(np.dot(a[max(0, l):n + min(0, l)], b[max(0, -l):n - max(0, l)]))
        if best is None or v > best:
            best, best_l = v, l
    return best_l * 10


def _rising_edges(env: dict) -> np.ndarray:
    e, thr = env["e"], env["thr"]
    above = e >= thr
    idx = [i for i in range(4, len(e) - 3) if above[i] and not above[i - 3:i].any() and above[i:i + 3].mean() >= 0.66]
    return np.array(idx, dtype=float) / 100.0


def retime_with_dtw(words: list, dtw_words: list, env: dict | None, gross: float = 0.6) -> dict:
    """
    Consensus timing. Cloud Whisper times are kept unless the local DTW engine disagrees by more
    than `gross` seconds (the classic failure: a word after a pause glued to the previous burst).
    Then the speech-energy envelope decides: the candidate with a voice onset closest to it wins.
    """
    a = [_norm(w["word"]) for w in words]
    b = [_norm(w["word"]) for w in dtw_words]
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    dtw_t = [None] * len(words)
    for blk in sm.get_matching_blocks():
        for j in range(blk.size):
            dtw_t[blk.a + j] = float(dtw_words[blk.b + j]["dtw"]) - DTW_LAG
    matched = sum(1 for x in dtw_t if x is not None)
    if matched < max(3, 0.4 * len(words)):
        return {"dtwMatched": matched, "dtwApplied": False}
    edges = _rising_edges(env) if env else np.array([])

    def edge_near(t, before=0.35, after=0.25):
        if not len(edges):
            return None
        c = edges[(edges >= t - before) & (edges <= t + after)]
        return float(c[np.argmin(np.abs(c - t))]) if len(c) else None

    overridden, prev = 0, -1.0
    for i, w in enumerate(words):
        g = float(w["start"])
        d = dtw_t[i]
        new = g
        g_end = float(w["end"])
        if d is not None and (g_end - g) > 0.9 and g + 0.3 <= d <= g_end + 0.1:
            # Stretched cloud word (glued across a pause) and DTW places it near the end of the stretch:
            # trust DTW, snapped to a nearby voice onset when there is one.
            ed = edge_near(d, before=0.2, after=0.15)
            new = ed if ed is not None else d
        elif d is not None and abs(d - g) > gross:
            eg, ed = edge_near(g), edge_near(d)
            dist_g = abs(eg - g) if eg is not None else 9.0
            dist_d = abs(ed - d) if ed is not None else 9.0
            voiced_before_g = speech_ratio(env, g - 0.3, g) >= 0.6 if env else False
            if dist_d < dist_g or (eg is None and voiced_before_g):
                new = ed if ed is not None else d
        next_g = float(words[i + 1]["start"]) if i + 1 < len(words) else float("inf")
        if abs(new - g) > 3.0 or new >= next_g - 0.04:
            new = g  # never move a word past its successor or by an implausible amount (DTW mismatch)
        new = max(new, prev + 0.05)
        if abs(new - g) > 0.05:
            nxt = float(words[i + 1]["start"]) if i + 1 < len(words) else new + 0.6
            dur = max(0.12, float(w["end"]) - g)
            w["start"] = round(new, 3)
            w["end"] = round(max(new + 0.08, min(max(nxt, new + 0.1) - 0.02, new + min(dur, 1.0))), 3)
            if abs(new - g) > gross:
                overridden += 1
        prev = float(w["start"])
    return {"dtwMatched": matched, "dtwApplied": True, "dtwOverrides": overridden}


def _quiet_cut_points(env: dict | None, total: float, target: float = 20.0, lo: float = 14.0, hi: float = 26.0) -> list:
    cuts, t = [0.0], 0.0
    while total - t > hi:
        a, b = t + lo, min(total - 3.0, t + hi)
        best = t + target
        if env:
            e = env["e"]
            i0, i1 = int(a * 100), int(b * 100)
            if i1 - i0 > 30:
                sm = np.convolve(e[i0:i1], np.ones(30) / 30.0, mode="same")
                best = (i0 + int(np.argmin(sm))) / 100.0
        cuts.append(round(best, 2))
        t = best
    cuts.append(round(total, 2))
    return cuts


def transcribe_windowed(ffmpeg: str, wav: str, env: dict | None, total: float, tmpdir: str, transcribe_fn,
                        language: str = "en", tag: str = "tw", cut_offset: float = 0.0) -> list:
    """Transcribe ~20 s pieces cut at quiet points: Whisper word timings are far tighter on short audio.
    cut_offset shifts the piece boundaries (used by the QA judge so it is independent of the build pass)."""
    from concurrent.futures import ThreadPoolExecutor
    cuts = _quiet_cut_points(env, total)
    if cut_offset > 0 and len(cuts) > 2:
        inner = [c + cut_offset for c in cuts[1:-1] if c + cut_offset < total - 3.0]
        cuts = sorted(set([0.0] + inner + [cuts[-1]]))
    pieces = list(zip(cuts[:-1], cuts[1:]))

    def run(k_ab):
        k, (a, b) = k_ab
        pw = os.path.join(tmpdir, f"{tag}_{k}.wav")
        segs = []
        try:
            subprocess.run([ffmpeg, "-nostdin", "-y", "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", wav, "-c:a", "pcm_s16le", pw],
                           check=True, capture_output=True, timeout=60)
            has_speech = speech_ratio(env, a, b) >= 0.12 if env else True
            for attempt in range(4):
                try:
                    segs = transcribe_fn(pw, language=language) or []
                except Exception:
                    segs = []
                if segs or not has_speech:
                    break
                time.sleep(3.0 * (attempt + 1) + 0.5 * k)  # rate-limited (429) or transient failure: back off
        except Exception:
            segs = []
        out = []
        for s in segs:
            for w in s.get("words") or []:
                txt = str(w.get("word", "")).strip()
                if txt and float(w["start"]) < (b - a) - 0.02:
                    out.append({"word": txt, "start": round(a + float(w["start"]), 3), "end": round(min(b, a + float(w["end"])), 3)})
        return k, out

    with ThreadPoolExecutor(max_workers=3) as ex:
        results = dict(ex.map(run, enumerate(pieces)))
    words = [w for k in sorted(results) for w in results[k]]
    words.sort(key=lambda w: w["start"])
    return words


# --------------------------------------------------------------------------------------------
# Word sources
# --------------------------------------------------------------------------------------------
def map_source_words(timeline_items: list) -> list:
    """Map source-video word times into edited-timeline time (fallback / text reference)."""
    out = []
    for k, it in enumerate(timeline_items):
        raw_st = float(it["rawStart"])
        raw_en = raw_st + float(it["rawDur"])
        speed = float(it.get("speed", 1.0)) or 1.0
        t0 = float(it["tStart"])
        t_lim = float(it["tEnd"])
        for w in it.get("words") or []:
            ws = float(w.get("start", raw_st + float(w.get("relStart", 0.0))))
            we = float(w.get("end", raw_st + float(w.get("relEnd", 0.2))))
            if we < raw_st or ws > raw_en:
                continue
            ts = t0 + (max(ws, raw_st) - raw_st) / speed
            te = t0 + (min(we, raw_en) - raw_st) / speed
            if ts >= t_lim - 0.05:
                continue
            out.append({"word": str(w["word"]).strip(), "start": round(ts, 3), "end": round(max(ts + 0.06, min(te, t_lim)), 3), "item": k})
    out.sort(key=lambda w: w["start"])
    return out


def _item_for_time(timeline_items: list, t: float) -> int:
    best = 0
    for k, it in enumerate(timeline_items):
        if float(it["tStart"]) - 0.02 <= t:
            best = k
    return best


def reconcile(timeline_words: list, expected: list, timeline_items: list, env: dict | None = None) -> tuple[list, dict]:
    """Timeline (heard) words give timing; matched source words give spelling."""
    if not timeline_words:
        return expected, {"source": "mapped_source_words", "matched": 0}
    a = [_norm(w["word"]) for w in timeline_words]
    b = [_norm(w["word"]) for w in expected]
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    out = [dict(w) for w in timeline_words]
    matched, voted = 0, 0
    for blk in sm.get_matching_blocks():
        for j in range(blk.size):
            hw, ew = out[blk.a + j], expected[blk.b + j]
            hw["word"] = ew["word"]
            matched += 1
            # Two independent Whisper runs (source video vs. edited timeline) disagree on this word:
            # trust the one where the clean voice track actually has speech.
            hs, es = float(hw["start"]), float(ew["start"])
            if env and abs(hs - es) > 0.35:
                rh, re_ = speech_ratio(env, hs, hs + 0.2), speech_ratio(env, es, es + 0.2)
                if re_ > rh + 0.2:
                    d = float(hw["end"]) - hs
                    hw["start"] = round(es, 3)
                    hw["end"] = round(es + max(0.08, min(d, float(ew["end"]) - es if float(ew["end"]) > es else d)), 3)
                    voted += 1
    for w in out:
        w["item"] = _item_for_time(timeline_items, float(w["start"]) + 0.02)
    ratio = matched / max(1, len(expected))
    out.sort(key=lambda w: float(w["start"]))
    for k in range(1, len(out)):
        if float(out[k]["start"]) < float(out[k - 1]["start"]) + 0.02:
            out[k]["start"] = round(float(out[k - 1]["start"]) + 0.02, 3)
    return out, {"source": "timeline_transcription", "matched": matched, "votedToSource": voted, "expectedWords": len(expected), "heardWords": len(out), "agreement": round(ratio, 2)}


# --------------------------------------------------------------------------------------------
# Phrase building + onset snapping
# --------------------------------------------------------------------------------------------
def build_phrases(words: list, max_words: int, max_chars: int, emphasis_vocab: set | None = None) -> list:
    phrases, cur = [], []
    emphasis_vocab = emphasis_vocab or set()

    def flush():
        if cur:
            phrases.append({"words": list(cur)})
            cur.clear()

    for i, w in enumerate(words):
        if cur:
            prev = cur[-1]
            gap = float(w["start"]) - float(prev["end"])
            text_len = len(" ".join(x["word"] for x in cur)) + 1 + len(w["word"])
            if (
                gap > 0.32
                or w.get("item") != prev.get("item")
                or len(cur) >= max_words
                or text_len > max_chars
                or str(prev["word"]).endswith((".", "!", "?"))
                or (str(prev["word"]).endswith(",") and len(cur) >= 2)
            ):
                flush()
        cur.append(dict(w))
    flush()

    # avoid one-word orphan phrases when the neighbour has room
    merged = []
    for ph in phrases:
        if merged and len(ph["words"]) == 1 and len(merged[-1]["words"]) < max_words \
                and ph["words"][0].get("item") == merged[-1]["words"][-1].get("item") \
                and float(ph["words"][0]["start"]) - float(merged[-1]["words"][-1]["end"]) < 0.5 \
                and len(" ".join(x["word"] for x in merged[-1]["words"] + ph["words"])) <= max_chars + 6:
            merged[-1]["words"].extend(ph["words"])
        else:
            merged.append(ph)
    for ph in merged:
        for w in ph["words"]:
            w["emphasis"] = _norm(w["word"]) in emphasis_vocab
    return merged


def snap_and_time(phrases: list, env: dict | None, total_dur: float, lead: float = 0.05, hold: float = 0.30) -> list:
    """Words are already onset-anchored; compute on-screen start/end for each phrase."""
    for i, ph in enumerate(phrases):
        ws = ph["words"]
        st = max(0.0, float(ws[0]["start"]) - lead)
        en = float(ws[-1]["end"]) + hold
        nxt = float(phrases[i + 1]["words"][0]["start"]) - lead - 0.03 if i + 1 < len(phrases) else total_dur - 0.05
        en = min(en, nxt, total_dur - 0.05)
        # a stretched word timing (silent stretch inside a shot) must not keep a caption up for many seconds
        en = min(en, st + max(1.4, 0.62 * len(ws) + 0.9))
        if en - st < 0.45:
            en = min(nxt, total_dur - 0.05, st + 0.45)
        ph["start"] = round(st, 3)
        ph["end"] = round(max(st + 0.2, en), 3)
        ph["text"] = " ".join(str(w["word"]) for w in ws)
        ph["item"] = ws[0].get("item", 0)
    return phrases


def verify_sync(phrases: list, env: dict | None, tol_early: float = 0.12, tol_late: float = 0.20) -> dict:
    """Measure caption start vs. detected speech onset for every phrase."""
    offsets, early, late, no_speech = [], [], [], []
    for i, ph in enumerate(phrases):
        w0 = float(ph["words"][0]["start"])
        prev_end = float(phrases[i - 1]["words"][-1]["end"]) if i > 0 else max(0.0, w0 - 1.0)
        if env and w0 - prev_end >= 0.22:
            onset = find_first_sustained_onset(env, prev_end + 0.03, w0 + 0.6)
        else:
            onset = find_onset(env, w0, before=0.15, after=0.15) if env else None
        if onset is None:
            if env and speech_ratio(env, ph["start"], ph["end"]) < 0.15:
                no_speech.append(i)
            continue
        off = float(ph["start"]) - onset
        offsets.append(off)
        if off < -tol_early:
            early.append(i)
        elif off > tol_late:
            late.append(i)
    if not offsets:
        return {"measured": 0, "passed": env is None, "note": "no onsets measurable"}
    arr = np.array(offsets)
    within = float(np.mean((arr >= -tol_early) & (arr <= tol_late)))
    return {
        "measured": len(offsets),
        "medianOffsetMs": int(round(float(np.median(arr)) * 1000)),
        "p90AbsOffsetMs": int(round(float(np.percentile(np.abs(arr), 90)) * 1000)),
        "withinTolerancePct": round(within * 100.0, 1),
        "earlyPhrases": early[:20],
        "latePhrases": late[:20],
        "noSpeechPhrases": no_speech[:20],
        "passed": bool(within >= 0.9 and len(no_speech) <= max(1, len(phrases) // 15)),
    }


def ingredient_chips(phrases: list, vocab: list, max_chips: int = 6, min_gap: float = 3.0) -> list:
    """First on-screen mention of each key ingredient -> a small chip at that moment."""
    chips, seen, last_t = [], set(), -99.0
    vocab_norm = []
    for v in vocab or []:
        toks = [t for t in re.findall(r"[\w']+", str(v).lower()) if len(t) > 2]
        if toks:
            vocab_norm.append((str(v).strip(), toks))
    for ph in phrases:
        for w in ph["words"]:
            nw = _norm(w["word"])
            for label, toks in vocab_norm:
                if label in seen or nw not in toks:
                    continue
                t = float(w["start"])
                if t - last_t < min_gap:
                    continue
                chips.append({"t": round(t, 2), "text": label[:26]})
                seen.add(label)
                last_t = t
                break
        if len(chips) >= max_chips:
            break
    return chips


# --------------------------------------------------------------------------------------------
# Orchestrator
# --------------------------------------------------------------------------------------------
def _coverage(heard: list, expected: list, tol: float = 1.5) -> float:
    """Fraction of expected (mapped source) words that have a heard word within +-tol seconds."""
    if not expected:
        return 1.0
    if not heard:
        return 0.0
    hs = np.array(sorted(float(w["start"]) for w in heard))
    hit = 0
    for w in expected:
        t = float(w["start"])
        k = int(np.searchsorted(hs, t))
        near = [abs(hs[j] - t) for j in (k - 1, k) if 0 <= j < len(hs)]
        if near and min(near) <= tol:
            hit += 1
    return hit / len(expected)


def _fill_coverage_gaps(words: list, expected: list, min_gap: float = 2.0) -> int:
    """Insert mapped source words into spans > min_gap s where the timeline transcription heard nothing."""
    if not expected:
        return 0
    starts = sorted(float(w["start"]) for w in words)
    bounds = [-1e9] + starts + [1e9]
    added = []
    for w in expected:
        t = float(w["start"])
        k = int(np.searchsorted(np.array(starts), t)) if starts else 0
        lo, hi = bounds[k], bounds[k + 1]
        if (hi - lo) > min_gap and t - lo > 0.6 and hi - t > 0.6:
            nw = dict(w)
            nw["fromSource"] = True
            added.append(nw)
    if added:
        words.extend(added)
        words.sort(key=lambda x: float(x["start"]))
    return len(added)


def build_synced_captions(
    ffmpeg: str,
    voice_timeline_path: str,
    timeline_items: list,
    total_dur: float,
    tmpdir: str,
    language: str = "en",
    vertical: bool = True,
    emphasis_vocab: set | None = None,
    transcribe_fn=None,
) -> dict:
    """
    timeline_items: [{tStart, tEnd, rawStart, rawDur, speed, words(source abs times)}] in edit order.
    transcribe_fn(audio_path, language) -> list of segments with 'words' (cloud whisper), optional.
    """
    expected = map_source_words(timeline_items)
    wav = os.path.join(tmpdir, "timeline_voice.wav")
    env = None
    heard = []
    if extract_voice_wav(ffmpeg, voice_timeline_path, wav):
        env = load_energy_envelope(wav)
        if transcribe_fn is not None:
            try:
                heard = [w for w in transcribe_windowed(ffmpeg, wav, env, total_dur, tmpdir, transcribe_fn, language, tag="tl")
                         if float(w["start"]) <= total_dur]
            except Exception:
                heard = []

    words, rec = reconcile(heard, expected, timeline_items, env)
    cov = _coverage(heard, expected)
    rec["heardCoverage"] = round(cov, 2)
    if heard and expected and rec.get("agreement", 1.0) < 0.7 and cov < 0.8:
        # Timeline transcription is unreliable (rate limits / holes): use the source transcript mapped
        # through the edit timeline, then let DTW + onset anchoring correct its timing.
        words = [dict(w) for w in expected]
        rec["source"] = "mapped_source_words (fallback: agreement %.2f, coverage %.2f)" % (rec.get("agreement", 0.0), cov)
    else:
        rec["gapFilledWords"] = _fill_coverage_gaps(words, expected)
    rec["stretchedFixed"] = fix_stretched_words(words, env)
    dtw_words = whisper_cpp_dtw_words(wav, language, tmpdir) if os.path.exists(wav) else None
    if dtw_words:
        rec.update(retime_with_dtw(words, dtw_words, env))
    rec["anchoredWords"] = anchor_word_starts(words, env)
    for w in words:
        w["item"] = _item_for_time(timeline_items, float(w["start"]) + 0.02)
    max_words, max_chars = (5, 24) if vertical else (8, 42)
    phrases = build_phrases(words, max_words, max_chars, emphasis_vocab)
    phrases = snap_and_time(phrases, env, total_dur)
    report = verify_sync(phrases, env)
    # Energy-only onsets are confused by kitchen noise (sizzle, clatter): informative estimate only.
    report["estimatePassed"] = report.pop("passed", None)
    report["note"] = "energy-onset estimate; the authoritative timing check is finalQa.captionSync"
    report.update(rec)
    report["phrases"] = len(phrases)
    report["snappedPhrases"] = sum(1 for p in phrases if abs(p.get("snapDeltaSec", 0.0)) > 0)
    return {"phrases": phrases, "report": report, "envelope": env}

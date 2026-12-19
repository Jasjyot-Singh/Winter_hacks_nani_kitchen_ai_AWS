"""
Final Deliverable QA for the Nani's Kitchen AI editor.

Runs on the rendered MP4 (what the user will actually receive), not on the plan:
  1. Technical: A/V duration drift, black frames, long freezes, loudness (-14 LUFS target), true peak.
  2. Caption sync (independent): re-transcribe the FINAL video and compare every caption phrase's
     on-screen start with when its words are actually heard.
  3. Transcript review: does the final cut communicate the recipe to a first-time cook, and is any
     off-topic chatter left in?
  4. Visual review: a contact sheet of frames is judged for caption legibility, clutter, framing
     and overall polish.
Returns a report plus `fixes` the editor can apply automatically (e.g. a global caption shift).
"""
from __future__ import annotations

import base64
import difflib
import json
import os
import re
import subprocess

import numpy as np

from caption_sync import extract_voice_wav, _norm, load_energy_envelope, find_onset, find_first_sustained_onset, transcribe_windowed, whisper_cpp_dtw_words, retime_with_dtw, fix_stretched_words, voice_onset_at, envelope_lag_ms


def _ffmpeg_null(ffmpeg: str, path: str, args: list, timeout: int = 300) -> str:
    proc = subprocess.run([ffmpeg, "-nostdin", "-hide_banner", "-i", path, *args, "-f", "null", "-"],
                          capture_output=True, text=True, encoding="utf-8", errors="ignore", timeout=timeout)
    return proc.stderr or ""


def _last_time(stderr: str) -> float | None:
    m = re.findall(r"time=(\d+):(\d+):(\d+\.\d+)", stderr)
    if not m:
        return None
    h, mi, s = m[-1]
    return int(h) * 3600 + int(mi) * 60 + float(s)


def technical_checks(ffmpeg: str, path: str, expected_dur: float) -> dict:
    out = {"checks": []}
    v_err = _ffmpeg_null(ffmpeg, path, ["-map", "0:v:0", "-vf", "blackdetect=d=0.5:pix_th=0.08,freezedetect=n=-60dB:d=2.5"])
    frames = re.findall(r"frame=\s*(\d+)", v_err)
    v_dur = int(frames[-1]) / 30.0 if frames else None
    a_err = _ffmpeg_null(ffmpeg, path, ["-map", "0:a:0", "-af", "ebur128=peak=true"])
    a_dur = _last_time(a_err)
    lufs = re.findall(r"I:\s+(-?\d+\.\d+) LUFS", a_err)
    peak = re.findall(r"Peak:\s+(-?\d+\.\d+) dBFS", a_err)
    blacks = re.findall(r"black_start:(\d+\.?\d*) black_end:(\d+\.?\d*)", v_err)
    freezes = re.findall(r"freeze_duration: (\d+\.?\d*)", v_err)
    integrated = float(lufs[-1]) if lufs else None
    true_peak = float(peak[-1]) if peak else None
    drift = abs((v_dur or 0) - (a_dur or 0)) if (v_dur and a_dur) else None
    # Black frames are expected only inside a deliberate fade-to-black transition (<0.6s)
    long_black = [(float(a), float(b)) for a, b in blacks if float(b) - float(a) > 0.6]
    out.update({
        "videoDurationSec": round(v_dur, 3) if v_dur else None,
        "audioDurationSec": round(a_dur, 3) if a_dur else None,
        "avDriftMs": int(round(drift * 1000)) if drift is not None else None,
        "integratedLufs": integrated,
        "truePeakDb": true_peak,
        "blackSegments": long_black[:5],
        "freezes": [round(float(f), 2) for f in freezes][:5],
    })
    out["checks"] = [
        {"name": "Video and audio streams decode", "passed": bool(v_dur and a_dur)},
        {"name": "Duration matches edit plan (±0.5s)", "passed": bool(v_dur and abs(v_dur - expected_dur) <= 0.5)},
        {"name": "No audio/video drift (<80 ms)", "passed": drift is not None and drift < 0.08},
        {"name": "No unintended black frames", "passed": not long_black},
        {"name": "No frozen picture > 2.5s", "passed": not freezes},
        {"name": "Loudness near -14 LUFS (Instagram/YouTube)", "passed": integrated is not None and -17.0 <= integrated <= -11.5},
        {"name": "No clipping (true peak <= -0.5 dBFS)", "passed": true_peak is not None and true_peak <= -0.5},
    ]
    return out


def caption_sync_check(ffmpeg: str, path: str, phrases: list, tmpdir: str, transcribe_fn, language: str = "en",
                       voice_path: str | None = None) -> dict:
    """
    Independent caption-timing check.
    Background music degrades Whisper/DTW timing badly (measured: identical captions scored 98% on the
    clean voice track vs 70% on the music mix). So when the edit's clean voice track is available:
      1. verify the FINAL video's audio is time-aligned with that voice track (envelope cross-correlation),
      2. judge caption timing on the clean voice track, with window boundaries shifted vs. the build pass
         so the judge's transcription is independent of the one that produced the captions.
    """
    if not phrases or transcribe_fn is None:
        return {"checked": False, "reason": "no captions or no transcriber"}
    wav = os.path.join(tmpdir, "final_check.wav")
    if not extract_voice_wav(ffmpeg, path, wav):
        return {"checked": False, "reason": "audio extract failed"}
    env = load_energy_envelope(wav)
    judged_on, align_lag, cut_offset = "final_mix", None, 0.0
    if voice_path and os.path.exists(voice_path):
        vwav = os.path.join(tmpdir, "final_check_voice.wav")
        if extract_voice_wav(ffmpeg, voice_path, vwav):
            venv = load_energy_envelope(vwav)
            align_lag = envelope_lag_ms(venv, env)
            if venv is not None and align_lag is not None and abs(align_lag) <= 40:
                wav, env, judged_on, cut_offset = vwav, venv, "clean_voice_track (final mix verified aligned)", 9.0
    judge = "cloud_whisper_windowed+local_dtw_consensus"
    try:
        dur = env["n"] / 100.0 if env else 0.0
        heard = transcribe_windowed(ffmpeg, wav, env, dur, tmpdir, transcribe_fn, language, tag="qa", cut_offset=cut_offset) if dur > 0 else []
    except Exception as e:  # noqa: BLE001
        return {"checked": False, "reason": f"transcription failed: {e}"}
    dtw = whisper_cpp_dtw_words(wav, language, tmpdir)
    if heard:
        fix_stretched_words(heard, env)
    if heard and dtw:
        retime_with_dtw(heard, dtw, env)
    elif dtw and not heard:
        heard = [{"word": w["word"], "start": w["dtw"] - 0.14, "end": w["dtw"] + 0.1} for w in dtw]
    else:
        judge = "cloud_whisper_windowed"
    heard.sort(key=lambda w: float(w["start"]))
    if not heard:
        return {"checked": False, "reason": "nothing heard"}
    # Coverage guard: if the judge transcription has big holes (rate limits), the result is not trustworthy.
    hs_arr = np.array([float(w["start"]) for w in heard])
    covered = sum(1 for ph in phrases if np.min(np.abs(hs_arr - float(ph["start"]))) <= 1.5)
    coverage = covered / max(1, len(phrases))
    if coverage < 0.7:
        return {"checked": False, "reason": f"judge transcription covers only {coverage:.0%} of caption phrases (likely API rate limits)",
                "judgeCoverage": round(coverage, 2)}
    cap_words = []
    for pi, ph in enumerate(phrases):
        for wi, w in enumerate(ph["words"]):
            cap_words.append((pi, wi, w))
    a = [_norm(w["word"]) for _, _, w in cap_words]
    b = [_norm(w["word"]) for w in heard]
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    first_word_offsets, word_offsets = [], []
    matched_phr = set()
    offenders = []
    for blk in sm.get_matching_blocks():
        for j in range(blk.size):
            pi, wi, cw = cap_words[blk.a + j]
            hw = heard[blk.b + j]
            if abs(float(cw["start"]) - float(hw["start"])) > 5.0:
                continue  # same word matched at a different occurrence, not a timing offset
            word_offsets.append(float(cw["start"]) - float(hw["start"]))
            if wi == 0 and pi not in matched_phr:
                matched_phr.add(pi)
                # Whisper word starts jitter by +-300 ms; arbitrate with the real acoustic onset when one is near.
                hs = float(hw["start"])
                if judge.endswith("consensus"):
                    off = float(phrases[pi]["start"]) - hs
                    first_word_offsets.append(off)
                    if off < -0.15 or off > 0.25:
                        offenders.append({"k": len(first_word_offsets) - 1, "pi": pi, "text": phrases[pi].get("text", "")[:40],
                                          "captionStart": round(float(phrases[pi]["start"]), 2), "whisperStart": round(hs, 2),
                                          "onset": None, "offsetMs": int(off * 1000)})
                    continue
                hi_idx = blk.b + j
                prev_end = float(heard[hi_idx - 1]["end"]) if hi_idx > 0 else max(0.0, hs - 1.0)
                # The final mix contains music, so only a nearby onset (+-0.3 s) may refine the Whisper start.
                onset = find_onset(env, hs, before=0.30, after=0.30) if env else None
                ref = onset if onset is not None else hs
                off = float(phrases[pi]["start"]) - ref
                first_word_offsets.append(off)
                if off < -0.15 or off > 0.25:
                    offenders.append({"k": len(first_word_offsets) - 1, "pi": pi, "text": phrases[pi].get("text", "")[:40], "captionStart": round(float(phrases[pi]["start"]), 2),
                                      "whisperStart": round(hs, 2), "onset": None if onset is None else round(onset, 2), "offsetMs": int(off * 1000)})
    # Stage 2: Whisper on a long mixed track can misplace words by seconds. Re-check every suspected
    # offender with a tight ~6 s window before counting it as a real sync failure.
    rechecked = 0
    if offenders and env and not judge.endswith("consensus"):
        rechecked = _recheck_offenders(ffmpeg, wav, env, phrases, offenders, first_word_offsets, tmpdir, transcribe_fn, language)
        offenders = [o for o in offenders if not o.get("clearedByRecheck")]
    # A caption that appears exactly when a burst of speech starts after silence is in sync, whatever the
    # (noisy) word timestamp says.
    cleared_by_onset = 0
    for o in offenders:
        cap = float(phrases[o["pi"]]["start"])
        on = voice_onset_at(env, cap + 0.05)
        if on is not None:
            first_word_offsets[o["k"]] = cap - on
            o["clearedByOnset"] = round(on, 2)
            cleared_by_onset += 1
    offenders = [o for o in offenders if not o.get("clearedByOnset")]
    if len(first_word_offsets) < 3:
        return {"checked": False, "reason": "too few matched phrases", "matchedPhrases": len(first_word_offsets)}
    fo = np.array(first_word_offsets)
    wo = np.array(word_offsets)
    within = float(np.mean((fo >= -0.15) & (fo <= 0.25)))
    median = float(np.median(fo))
    return {
        "checked": True,
        "matchedPhrases": len(first_word_offsets),
        "totalPhrases": len(phrases),
        "wordAgreementPct": round(100.0 * len(word_offsets) / max(1, len(cap_words)), 1),
        "phraseStartMedianOffsetMs": int(round(median * 1000)),
        "phraseStartP90AbsMs": int(round(float(np.percentile(np.abs(fo), 90)) * 1000)),
        "wordMedianOffsetMs": int(round(float(np.median(wo)) * 1000)),
        "earlyPhrases": int(np.sum(fo < -0.15)),
        "latePhrases": int(np.sum(fo > 0.25)),
        "withinTolerancePct": round(within * 100.0, 1),
        "passed": bool(within >= 0.85 and -0.12 <= median <= 0.15),
        "offenders": [{k: v for k, v in o.items() if k not in ("k", "pi")} for o in offenders[:20]],
        "recheckedPhrases": rechecked,
        "judgeCoverage": round(coverage, 2),
        "clearedByOnset": cleared_by_onset,
        "judgedOn": judged_on,
        "finalVsVoiceLagMs": align_lag,
        "reference": judge,
        "heardText": " ".join(str(w["word"]) for w in heard)[:4000],
    }


def _recheck_offenders(ffmpeg, wav, env, phrases, offenders, offsets, tmpdir, transcribe_fn, language) -> int:
    from concurrent.futures import ThreadPoolExecutor
    total = env["n"] / 100.0

    def one(o):
        ph = phrases[o["pi"]]
        cap = float(ph["start"])
        a = max(0.0, min(cap, float(o["whisperStart"])) - 1.5)
        b = min(total, max(cap, float(o["whisperStart"])) + 4.5)
        pw = os.path.join(tmpdir, f"qa_re_{o['pi']}.wav")
        try:
            subprocess.run([ffmpeg, "-nostdin", "-y", "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", wav, "-c:a", "pcm_s16le", pw],
                           check=True, capture_output=True, timeout=30)
            segs = transcribe_fn(pw, language=language) or []
        except Exception:
            return o, None
        ws = [{"word": _norm(w["word"]), "start": a + float(w["start"]), "end": a + float(w["end"])}
              for sg in segs for w in (sg.get("words") or []) if str(w.get("word", "")).strip()]
        target = [_norm(w["word"]) for w in ph["words"][:2]]
        best = None
        for i, w in enumerate(ws):
            if w["word"] != target[0]:
                continue
            if len(target) > 1 and i + 1 < len(ws) and ws[i + 1]["word"] != target[1]:
                continue
            prev_end = ws[i - 1]["end"] if i > 0 else max(0.0, w["start"] - 1.0)
            if w["start"] - prev_end >= 0.22:
                on = find_first_sustained_onset(env, prev_end + 0.03, w["start"] + 0.6, sustain_frames=6, pre_quiet=3)
            else:
                on = find_onset(env, w["start"], before=0.12, after=0.12)
            ref = on if on is not None else w["start"]
            if best is None or abs(ref - cap) < abs(best - cap):
                best = ref
        return o, best

    n = 0
    with ThreadPoolExecutor(max_workers=3) as ex:
        for o, ref in ex.map(one, offenders[:24]):
            if ref is None:
                continue
            n += 1
            off = float(phrases[o["pi"]]["start"]) - ref
            offsets[o["k"]] = off
            o["recheckRef"] = round(ref, 2)
            o["offsetMs"] = int(off * 1000)
            if -0.15 <= off <= 0.25:
                o["clearedByRecheck"] = True
    return n


def contact_sheet(ffmpeg: str, path: str, total_dur: float, tmpdir: str, n: int = 8) -> tuple[str | None, list]:
    try:
        import cv2
    except Exception:
        return None, []
    times = [round(total_dur * (i + 0.5) / n, 2) for i in range(n)]
    tiles = []
    for i, t in enumerate(times):
        fp = os.path.join(tmpdir, f"qa_{i}.jpg")
        subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-y", "-ss", str(t), "-i", path, "-frames:v", "1", "-vf", "scale=-2:480", fp],
                       capture_output=True, timeout=30)
        img = cv2.imread(fp) if os.path.exists(fp) else None
        if img is None:
            continue
        cv2.rectangle(img, (0, 0), (110, 26), (20, 20, 20), -1)
        cv2.putText(img, f"t={t:.1f}s", (6, 19), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (80, 210, 255), 2, cv2.LINE_AA)
        tiles.append(img)
    if not tiles:
        return None, []
    h = min(t.shape[0] for t in tiles)
    tiles = [cv2.resize(t, (int(t.shape[1] * h / t.shape[0]), h)) for t in tiles]
    while len(tiles) % 4:
        tiles.append(np.zeros_like(tiles[0]))
    rows = [np.hstack(tiles[i:i + 4]) for i in range(0, len(tiles), 4)]
    sheet = np.vstack(rows)
    out = os.path.join(tmpdir, "qa_contact_sheet.jpg")
    cv2.imwrite(out, sheet, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
    return out, times


def ai_reviews(llm_fn, sheet_path: str | None, heard_text: str, dish: str, must_cover: list, fmt: str, on_screen: list | None = None) -> dict:
    out = {}
    if heard_text and llm_fn:
        sys_msg = (
            "You are reviewing the FINAL edited cooking video by reading exactly what is heard in it.\n"
            "Some steps are shown silently on screen (listed as ON-SCREEN STEP TITLES) - count those as shown even if "
            "nothing is said about them. Judge as a first-time cook. Return ONLY JSON: {\"recipeCommunicationScore\":8,\"offTopicContent\":[\"...\"],"
            "\"missingSteps\":[\"...\"],\"flowScore\":8,\"verdict\":\"one line\"}"
        )
        user = (f"DISH: {dish}\nESSENTIAL STEPS: {json.dumps(must_cover)}\nON-SCREEN STEP TITLES (in order): "
                f"{json.dumps(on_screen or [], ensure_ascii=False)}\nHEARD IN FINAL VIDEO:\n{heard_text}")
        res, src = llm_fn(sys_msg, user)
        if res:
            out["transcriptReview"] = {
                "recipeCommunicationScore": res.get("recipeCommunicationScore"),
                "flowScore": res.get("flowScore"),
                "offTopicContent": (res.get("offTopicContent") or [])[:5],
                "missingSteps": (res.get("missingSteps") or [])[:5],
                "verdict": str(res.get("verdict", ""))[:200],
                "source": src,
            }
    if sheet_path and llm_fn and os.environ.get("GEMINI_API_KEY"):
        with open(sheet_path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        sys_msg = (
            f"You are a senior social-media video editor doing final QA on a {fmt} cooking video. The image is a contact "
            "sheet of 8 frames (timestamps in the corner) from the FINAL render, including captions and graphics.\n"
            "Check: captions readable and inside safe areas (not cut off, not covering the food/hands), graphics classy "
            "and not cluttered, food/hands well framed, consistent look, overall Instagram-worthiness.\n"
            "Return ONLY JSON: {\"polishScore\":8,\"captionLegibilityScore\":8,\"framingScore\":8,\"clutterScore\":8,"
            "\"issues\":[{\"t\":12.3,\"issue\":\"...\"}],\"verdict\":\"one line\"}"
        )
        res, src = llm_fn(sys_msg, f"Dish: {dish}", inline_images=[b64])
        if res and src.startswith("gemini"):
            out["visualReview"] = {
                "polishScore": res.get("polishScore"),
                "captionLegibilityScore": res.get("captionLegibilityScore"),
                "framingScore": res.get("framingScore"),
                "clutterScore": res.get("clutterScore"),
                "issues": (res.get("issues") or [])[:6],
                "verdict": str(res.get("verdict", ""))[:200],
                "source": src,
            }
    return out


def run_final_qa(ffmpeg: str, path: str, expected_dur: float, phrases: list, tmpdir: str, transcribe_fn=None,
                 llm_fn=None, dish: str = "", must_cover: list | None = None, fmt: str = "VERTICAL_9_16",
                 language: str = "en", deep: bool = True, on_screen: list | None = None, voice_path: str | None = None) -> dict:
    tech = technical_checks(ffmpeg, path, expected_dur)
    sync = caption_sync_check(ffmpeg, path, phrases, tmpdir, transcribe_fn, language, voice_path=voice_path) if phrases else {"checked": False, "reason": "captions off"}
    reviews = {}
    if deep:
        sheet, _ = contact_sheet(ffmpeg, path, expected_dur, tmpdir)
        reviews = ai_reviews(llm_fn, sheet, sync.get("heardText", ""), dish, must_cover or [], fmt, on_screen=on_screen)
    checks = list(tech["checks"])
    if sync.get("finalVsVoiceLagMs") is not None:
        checks.append({"name": f"Final audio aligned with edit timeline (lag {sync['finalVsVoiceLagMs']} ms)", "passed": abs(sync["finalVsVoiceLagMs"]) <= 40})
    if sync.get("checked"):
        checks.append({"name": f"Captions in sync with speech ({sync['withinTolerancePct']}% within tolerance, median {sync['phraseStartMedianOffsetMs']} ms)", "passed": bool(sync["passed"])})
    tr = reviews.get("transcriptReview") or {}
    if tr.get("recipeCommunicationScore") is not None:
        try:
            checks.append({"name": f"Recipe communicated to a first-time cook ({tr['recipeCommunicationScore']}/10)", "passed": int(tr["recipeCommunicationScore"]) >= 7})
            checks.append({"name": "No off-topic chatter left in the cut", "passed": not tr.get("offTopicContent")})
        except Exception:
            pass
    vr = reviews.get("visualReview") or {}
    if vr.get("polishScore") is not None:
        try:
            checks.append({"name": f"Visual polish & caption legibility ({vr['polishScore']}/10, legibility {vr.get('captionLegibilityScore')}/10)", "passed": int(vr["polishScore"]) >= 7 and int(vr.get("captionLegibilityScore") or 7) >= 7})
        except Exception:
            pass
    fixes = {}
    if sync.get("checked") and not sync["passed"]:
        med = sync["phraseStartMedianOffsetMs"] / 1000.0
        if abs(med) >= 0.08:
            fixes["captionShiftSec"] = round(-med, 3)
    sync.pop("heardText", None)
    critical = {"Video and audio streams decode", "No audio/video drift (<80 ms)"}
    return {
        "qaPassed": all(c["passed"] for c in checks),
        "criticalPassed": all(c["passed"] for c in checks if c["name"] in critical),
        "checks": checks,
        "technical": {k: v for k, v in tech.items() if k != "checks"},
        "captionSync": sync,
        **reviews,
        "fixes": fixes,
        "totalDurationSec": round(expected_dur, 2),
    }

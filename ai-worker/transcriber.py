"""
Full-Video Transcription, Scene Understanding & Meaning-Driven Clip Selector
for Nani's Kitchen AI.

Pipeline for every uploaded video:
  1. Extract 16kHz mono WAV via FFmpeg and detect speech segments.
  2. Transcribe the COMPLETE video first using best available engine:
       - GROQ_API_KEY (whisper-large-v3-turbo, Hindi/Marathi/English word+segment timestamps)
       - OPENAI_API_KEY (whisper-1 verbose_json)
       - GEMINI_API_KEY (gemini-2.0-flash audio+video transcription)
       - Local whisper.cpp / faster-whisper if present
       - Built-in Windows System.Speech (offline 0-dependency fallback)
  3. Inspect visual cooking details via OpenCV (cv2) + PySceneDetect.
  4. Use Ollama (qwen3:4b) to clean up transcription typos, understand what the video is
     saying/showing as a whole, pick the most interesting spoken/visual moments, and match
     exact captions cleanly to the timeline (never using static canned lines).
"""
import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
import numpy as np

sys.path.insert(0, r"D:\py_deps")

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")


def _extract_wav_16k(ffmpeg: str, clip_path: str, out_wav: str, start_sec: float = 0.0, dur_sec: float | None = None) -> bool:
    """Extract denoised, normalized 16kHz mono speech WAV (reduces fan/stove rumble)."""
    ss_args = ["-ss", str(round(max(0.0, start_sec), 2))] if start_sec > 0.0 else []
    t_args = ["-t", str(round(dur_sec, 2))] if dur_sec else []
    try:
        subprocess.run(
            [
                ffmpeg, "-nostdin", "-y", *ss_args, "-i", clip_path, *t_args,
                "-vn", "-ac", "1", "-ar", "16000",
                "-af", "highpass=f=85,lowpass=f=7500,afftdn=nf=-25,loudnorm",
                "-f", "wav", out_wav,
            ],
            check=True, capture_output=True, timeout=30
        )
        return os.path.exists(out_wav) and os.path.getsize(out_wav) > 4000
    except Exception:
        try:
            subprocess.run(
                [ffmpeg, "-nostdin", "-y", *ss_args, "-i", clip_path, *t_args, "-vn", "-ac", "1", "-ar", "16000", "-f", "wav", out_wav],
                check=True, capture_output=True, timeout=25
            )
            return os.path.exists(out_wav) and os.path.getsize(out_wav) > 4000
        except Exception:
            return False


def _detect_speech_intervals(ffmpeg: str, clip_path: str, duration: float) -> list:
    """Detect non-silent spoken/active audio intervals via low-threshold audio-only silencedetect."""
    try:
        proc = subprocess.run(
            [ffmpeg, "-nostdin", "-vn", "-i", clip_path, "-af", "silencedetect=noise=-36dB:d=0.65", "-f", "null", "-"],
            capture_output=True, text=True, encoding="utf-8", errors="ignore", timeout=75
        )
        starts = [float(x) for x in re.findall(r"silence_start:\s*([\d.]+)", proc.stderr)]
        ends = [float(x) for x in re.findall(r"silence_end:\s*([\d.]+)", proc.stderr)]
        if not starts and not ends:
            return [(0.0, round(duration, 2))]

        voiced = []
        cur = 0.0
        idx_e = 0
        for s in starts:
            if s > cur + 0.35:
                voiced.append((round(max(0.0, cur - 0.15), 2), round(min(duration, s + 0.15), 2)))
            while idx_e < len(ends) and ends[idx_e] < s:
                idx_e += 1
            if idx_e < len(ends):
                cur = ends[idx_e]
                idx_e += 1
            else:
                cur = duration
        if duration > cur + 0.35:
            voiced.append((round(max(0.0, cur - 0.15), 2), round(duration, 2)))
        return voiced or [(0.0, round(duration, 2))]
    except Exception:
        return [(0.0, round(duration, 2))]


def _multipart_post(url: str, headers: dict, fields: list | dict, file_field: str, file_path: str, mime: str) -> dict | None:
    boundary = "----NaniWhisperBoundary987654"
    parts = []
    items = fields.items() if isinstance(fields, dict) else fields
    for k, v in items:
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8")
        )
    with open(file_path, "rb") as f:
        fdata = f.read()
    fname = os.path.basename(file_path)
    parts.append(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"{file_field}\"; filename=\"{fname}\"\r\n"
        f"Content-Type: {mime}\r\n\r\n".encode("utf-8") + fdata + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    body = b"".join(parts)
    req_headers = dict(headers)
    req_headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    req = urllib.request.Request(url, data=body, headers=req_headers)
    resp = urllib.request.urlopen(req, timeout=25).read().decode("utf-8")
    return json.loads(resp)


def _attach_words_to_segments(segs: list, words: list) -> list:
    """Assign every word to exactly ONE segment (by its midpoint) as an independent copy.

    Previously a word near a boundary was shared (same dict object) by two neighbouring
    segments, so the later per-chunk time offset was applied to it twice and boundary
    words jumped tens/hundreds of seconds forward, corrupting captions and clip cuts.
    """
    if not words:
        return segs
    for s in segs:
        s["words"] = []
    if not segs:
        return segs
    for w in words:
        mid = (float(w["start"]) + float(w["end"])) / 2.0
        best_i, best_d = 0, None
        for i, s in enumerate(segs):
            st, en = float(s["start"]), float(s["end"])
            d = 0.0 if st - 0.08 <= mid <= en + 0.08 else min(abs(mid - st), abs(mid - en))
            if best_d is None or d < best_d:
                best_i, best_d = i, d
            if d == 0.0:
                break
        segs[best_i]["words"].append(dict(w))
    return segs


def _transcribe_with_cloud_whisper(audio_path: str, language: str = "en") -> list | None:
    mime = "audio/mpeg" if audio_path.lower().endswith(".mp3") else "audio/wav"
    lang_norm = (language or "en").strip().lower()
    culinary_prompt = (
        "Home cooking recipe tutorial, kitchen stories and jokes, ingredients, "
        "ghee, paneer, pasta, gnocchi, pecorino, pepper, garlic, simmer, roast, stir, taste."
    )
    if lang_norm in ("hi", "mr"):
        # Hindi kitchen vocabulary (Devanagari) so Whisper does not drift into English or Urdu script
        culinary_prompt = "रसोई में खाना बनाने की रेसिपी: सामग्री, घी, दूध, चीनी, मसाला, कढ़ाई, कद्दूकस, धीमी आंच, चलाते रहो, पकाओ।"
    groq_key = os.environ.get("GROQ_API_KEY")
    if groq_key:
        import time as _time
        for _try in range(2):
            try:
                fields = [
                    # Hindi / Marathi: the full large-v3 model is clearly more accurate than turbo on home-kitchen audio
                    ("model", "whisper-large-v3" if lang_norm in ("hi", "mr") else "whisper-large-v3-turbo"),
                    ("response_format", "verbose_json"),
                    ("timestamp_granularities[]", "word"),
                    ("timestamp_granularities[]", "segment"),
                    ("prompt", culinary_prompt),
                ]
                if lang_norm in ("en", "hi", "mr"):
                    fields.append(("language", lang_norm))
                data = _multipart_post(
                    "https://api.groq.com/openai/v1/audio/transcriptions",
                    {"Authorization": f"Bearer {groq_key}", "User-Agent": "curl/8.5.0"},
                    fields,
                    "file", audio_path, mime
                )
                segs = data.get("segments") or []
                words = [
                    {"word": str(w.get("word", "")).strip(), "start": round(float(w["start"]), 3), "end": round(float(w["end"]), 3)}
                    for w in (data.get("words") or []) if str(w.get("word", "")).strip()
                ]
                if segs:
                    out = [{"start": round(float(s["start"]), 2), "end": round(float(s["end"]), 2), "text": s["text"].strip()} for s in segs if s.get("text", "").strip()]
                    return _attach_words_to_segments(out, words)
                break
            except Exception as _ge:
                if _try == 0 and ("429" in str(_ge) or "Too Many Requests" in str(_ge)):
                    _time.sleep(2.5)
                    continue
                break

    openai_key = os.environ.get("OPENAI_API_KEY")
    if openai_key:
        try:
            data = _multipart_post(
                "https://api.openai.com/v1/audio/transcriptions",
                {"Authorization": f"Bearer {openai_key}"},
                [
                    ("model", "whisper-1"),
                    ("response_format", "verbose_json"),
                    ("timestamp_granularities[]", "word"),
                    ("timestamp_granularities[]", "segment"),
                ],
                "file", audio_path, mime
            )
            segs = data.get("segments") or []
            words = [
                {"word": str(w.get("word", "")).strip(), "start": round(float(w["start"]), 3), "end": round(float(w["end"]), 3)}
                for w in (data.get("words") or []) if str(w.get("word", "")).strip()
            ]
            if segs:
                out = [{"start": round(float(s["start"]), 2), "end": round(float(s["end"]), 2), "text": s["text"].strip()} for s in segs if s.get("text", "").strip()]
                return _attach_words_to_segments(out, words)
        except Exception:
            pass
    return None


def _find_whisper_cpp() -> tuple[str | None, str | None, str]:
    exe_candidates = [
        r"C:\whisper_cpp\Release\whisper-cli.exe",
        r"C:\whisper_cpp\whisper-cli.exe",
        r"D:\whisper_cpp\whisper-cli.exe",
    ]
    model_candidates = [
        (r"C:\whisper_cpp\ggml-small-q5_1.bin", "whisper_cpp_small"),
        (r"C:\whisper_cpp\ggml-small.en-q5_1.bin", "whisper_cpp_small_en"),
        (r"C:\whisper_cpp\ggml-small.bin", "whisper_cpp_small"),
        (r"C:\whisper_cpp\ggml-base.bin", "whisper_cpp_base"),
        (r"C:\whisper_cpp\ggml-tiny.bin", "whisper_cpp_tiny"),
        (r"D:\whisper_cpp\ggml-base.bin", "whisper_cpp_base"),
    ]
    exe = next((p for p in exe_candidates if os.path.exists(p)), None)
    for mpath, mlabel in model_candidates:
        if os.path.exists(mpath):
            return exe, mpath, mlabel
    return exe, None, "none"


def _normalize_culinary_text(txt: str) -> str:
    """Clean common Whisper phonetic slips on cooking dishes and ingredients."""
    replacements = [
        (r"\bnyoki\b|\bgnochi\b|\bgnocci\b", "gnocchi"),
        (r"\bpecorini\b|\bpicorino\b", "pecorino"),
        (r"\bcashio\b|\bcaccio\b", "cacio"),
        (r"\bgajar ka halva\b", "gajar ka halwa"),
        (r"\bjaggery gur\b", "jaggery gud"),
    ]
    out = txt
    for pat, rep in replacements:
        out = re.sub(pat, rep, out, flags=re.IGNORECASE)
    return out


def _sanitize_timeline(segs: list, duration: float) -> list:
    """Drop impossible word/segment times, keep words monotonic, and sort segments chronologically."""
    clean = []
    max_t = float(duration) + 0.5
    for s in segs:
        words = [
            w for w in (s.get("words") or [])
            if 0.0 <= float(w["start"]) <= max_t and float(w["end"]) <= max_t + 0.5 and float(w["end"]) >= float(w["start"])
        ]
        s = dict(s)
        s["words"] = words
        if words:
            s["start"] = round(float(words[0]["start"]), 2)
            s["end"] = round(max(float(words[-1]["end"]), s["start"] + 0.3), 2)
        if float(s.get("start", 0.0)) > max_t or not str(s.get("text", "")).strip():
            continue
        s["end"] = round(min(float(s["end"]), max_t), 2)
        clean.append(s)
    clean.sort(key=lambda x: float(x["start"]))
    return clean


def _split_segments_into_clauses(segs: list) -> list:
    """Split Whisper segments into balanced, complete spoken clauses (avoiding fragmented stubs)."""
    clauses = []
    for s in segs:
        words = s.get("words") or []
        if len(words) < 8:
            if s.get("text"):
                s = dict(s)
                s["text"] = _normalize_culinary_text(s["text"])
            clauses.append(s)
            continue
        buf = []
        for idx, w in enumerate(words):
            buf.append(w)
            txt = w["word"]
            next_gap = (float(words[idx + 1]["start"]) - float(w["end"])) if idx + 1 < len(words) else 1.5
            dur_buf = float(buf[-1]["end"]) - float(buf[0]["start"])
            ends_sentence = txt.endswith((".", "!", "?")) and len(buf) >= 5 and dur_buf >= 1.8
            ends_clause = txt.endswith(",") and len(buf) >= 9 and dur_buf >= 3.0
            if (ends_sentence or ends_clause or (next_gap > 1.25 and len(buf) >= 6) or len(buf) >= 18):
                st = round(float(buf[0]["start"]), 2)
                en = round(float(buf[-1]["end"]), 2)
                clauses.append({
                    "start": st,
                    "end": max(st + 1.8, en),
                    "text": _normalize_culinary_text(" ".join(x["word"] for x in buf).strip()),
                    "words": buf,
                })
                buf = []
        if buf:
            if clauses and len(buf) < 5 and (float(buf[0]["start"]) - clauses[-1]["end"]) < 1.8:
                prev = clauses[-1]
                prev_words = (prev.get("words") or []) + buf
                clauses[-1] = {
                    "start": prev["start"],
                    "end": round(max(prev["end"], float(buf[-1]["end"])), 2),
                    "text": _normalize_culinary_text(" ".join(x["word"] for x in prev_words).strip()),
                    "words": prev_words,
                }
            else:
                st = round(float(buf[0]["start"]), 2)
                en = round(float(buf[-1]["end"]), 2)
                clauses.append({
                    "start": st,
                    "end": max(st + 1.8, en),
                    "text": _normalize_culinary_text(" ".join(x["word"] for x in buf).strip()),
                    "words": buf,
                })
    return clauses or segs


def _transcribe_with_whisper_cpp(wav_path: str, tmpdir: str, language: str = "en", offset_sec: float = 0.0, tag: str = "0") -> tuple[list | None, str]:
    """Offline 8-thread whisper.cpp transcription with culinary domain prompt, language lock & noise filtering."""
    exe, mdl, mlabel = _find_whisper_cpp()
    if not exe or not mdl:
        return None, "none"
    out_prefix = os.path.join(tmpdir, f"wcpp_out_{tag}")
    lang_flag = (language or "en").strip().lower()
    if lang_flag not in ("en", "hi", "mr", "auto"):
        lang_flag = "en"
    culinary_prompt = (
        "Home cooking recipe tutorial: hello, ingredients, ghee, oil, butter, onion, garlic, ginger, "
        "pepper, chili, tomato, carrot, spices, masala, salt, pan, pot, stir, chop, dice, sauté, simmer, roast, boil, taste, serve, plate."
    )
    try:
        subprocess.run(
            [
                exe, "-t", "8", "-m", mdl, "-f", wav_path,
                "-l", lang_flag,
                "--prompt", culinary_prompt,
                "-et", "2.4", "-lpt", "-1.0",
                "-ojf", "-of", out_prefix,
            ],
            check=True, capture_output=True, timeout=75
        )
        json_path = out_prefix + ".json"
        if not os.path.exists(json_path):
            return None, "none"
        with open(json_path, "r", encoding="utf-8", errors="ignore") as f:
            data = json.load(f)
        out = []
        for item in data.get("transcription") or []:
            raw_txt = str(item.get("text", "")).strip()
            txt = re.sub(r"\[[^\]]+\]|\([^)]+\)", "", raw_txt).strip()
            if not txt:
                continue
            off = item.get("offsets") or {}
            st_sec = round(offset_sec + float(off.get("from", 0)) / 1000.0, 2)
            en_sec = round(offset_sec + float(off.get("to", float(off.get("from", 0)) + 1800)) / 1000.0, 2)
            # Group sub-word BPE tokens into clean word-level timestamps
            words = []
            cur_word = ""
            cur_st = None
            cur_en = None
            for tok in item.get("tokens") or []:
                raw_t = str(tok.get("text", ""))
                if not raw_t or raw_t.startswith("[_") or re.fullmatch(r"\[[^\]]+\]", raw_t.strip()):
                    continue
                t_off = tok.get("offsets") or {}
                t0 = round(offset_sec + float(t_off.get("from", 0)) / 1000.0, 3)
                t1 = round(offset_sec + float(t_off.get("to", float(t_off.get("from", 0)) + 80)) / 1000.0, 3)
                if raw_t.startswith(" ") and cur_word.strip():
                    words.append({"word": cur_word.strip(), "start": cur_st, "end": max(cur_st + 0.06, cur_en)})
                    cur_word = raw_t.lstrip()
                    cur_st, cur_en = t0, t1
                else:
                    if not cur_word:
                        cur_st = t0
                    cur_word += raw_t.lstrip() if not cur_word else raw_t
                    cur_en = t1
            if cur_word.strip():
                words.append({"word": cur_word.strip(), "start": cur_st if cur_st is not None else st_sec, "end": max((cur_st or st_sec) + 0.06, cur_en or en_sec)})
            out.append({
                "start": st_sec,
                "end": max(st_sec + 0.4, en_sec),
                "text": txt,
                "words": words,
            })
        return (_split_segments_into_clauses(out) if out else None), mlabel
    except Exception:
        return None, "none"


def _transcribe_with_faster_whisper(wav_path: str) -> list | None:
    try:
        from faster_whisper import WhisperModel
        model = WhisperModel("tiny", device="cpu", compute_type="int8")
        segments, _ = model.transcribe(wav_path, word_timestamps=True)
        out = []
        for s in segments:
            if not s.text.strip():
                continue
            words = [
                {"word": w.word.strip(), "start": round(w.start, 3), "end": round(w.end, 3)}
                for w in (s.words or []) if w.word.strip()
            ]
            out.append({"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip(), "words": words})
        return out or None
    except Exception:
        return None


def _transcribe_with_windows_sapi(ffmpeg: str, clip_path: str, intervals: list, tmpdir: str) -> list | None:
    """Offline Windows built-in SpeechRecognitionEngine chunked cleanly by voiced intervals."""
    results = []
    chunk_items = []
    for idx, (st, en) in enumerate(intervals[:8]):
        if en - st < 0.45:
            continue
        cwav = os.path.join(tmpdir, f"sp_{idx}.wav")
        try:
            subprocess.run(
                [ffmpeg, "-nostdin", "-y", "-ss", str(st), "-t", str(min(18.0, en - st)), "-i", clip_path,
                 "-vn", "-ac", "1", "-ar", "16000", "-f", "wav", cwav],
                check=True, capture_output=True, timeout=10

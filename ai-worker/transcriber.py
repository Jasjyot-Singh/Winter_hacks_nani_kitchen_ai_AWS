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
            )
            if os.path.exists(cwav) and os.path.getsize(cwav) > 3200:
                chunk_items.append((st, en, cwav))
        except Exception:
            continue

    if not chunk_items:
        return None

    ps_lines = [
        "Add-Type -AssemblyName System.Speech",
        "$rec = New-Object System.Speech.Recognition.SpeechRecognitionEngine([System.Globalization.CultureInfo]::new('en-US'))",
        "$rec.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))",
    ]
    for st, en, cwav in chunk_items:
        c_esc = cwav.replace("'", "''")
        ps_lines.append(
            f"$txt=@(); try {{ $rec.SetInputToWaveFile('{c_esc}'); while($true){{ $r=$rec.Recognize(); if($null -eq $r){{break}}; $txt += $r.Text }} }} catch {{}}; "
            f"if($txt.Count -gt 0){{ Write-Output ('SEG|{st}|{en}|' + ($txt -join ' ')) }}"
        )
    ps_lines.append("$rec.Dispose()")

    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "\n".join(ps_lines)],
            capture_output=True, text=True, encoding="utf-8", errors="ignore", timeout=30
        )
        for line in proc.stdout.splitlines():
            if line.startswith("SEG|"):
                parts = line.split("|", 3)
                if len(parts) == 4 and parts[3].strip():
                    results.append({
                        "start": round(float(parts[1]), 2),
                        "end": round(float(parts[2]), 2),
                        "text": parts[3].strip(),
                    })
    except Exception:
        return None
    return results or None


def _pack_voiced_chunks(intervals: list, max_chunk_dur: float = 26.0, gap_merge: float = 2.0, max_chunks: int = 18) -> list:
    """Merge nearby VAD speech intervals into compact <=26s batches covering the entire video timeline."""
    if not intervals:
        return []
    merged = []
    cur_s, cur_e = float(intervals[0][0]), float(intervals[0][1])
    for st, en in intervals[1:]:
        st, en = float(st), float(en)
        if st - cur_e <= gap_merge and (en - cur_s) <= max_chunk_dur:
            cur_e = max(cur_e, en)
        else:
            merged.append((round(cur_s, 2), round(cur_e, 2)))
            cur_s, cur_e = st, en
    merged.append((round(cur_s, 2), round(cur_e, 2)))

    # Break any unusually long continuous monologue > max_chunk_dur into slices
    packed = []
    for st, en in merged:
        t = st
        while t < en - 0.35:
            slice_e = min(en, t + max_chunk_dur)
            if slice_e - t >= 0.7:
                packed.append((round(t, 2), round(slice_e, 2)))
            t = slice_e

    if len(packed) > max_chunks:
        packed = [packed[int(i * (len(packed) - 1) / (max_chunks - 1))] for i in range(max_chunks)]
    return packed


def _attach_acoustic_excitement_scores(ffmpeg: str, clip_path: str, segs: list) -> None:
    """Detect vocal energy surges, laughter bursts & punchline excitement across every spoken clause."""
    if not segs:
        return
    humor_lexicon = ("haha", "laugh", "funny", "joke", "omg", "oh my", "look how", "huh?", "wow", "wait what", "secret", "amazing", "crazy", "careful")
    try:
        max_end = max(float(s["end"]) for s in segs) + 1.0
        proc = subprocess.run(
            [ffmpeg, "-nostdin", "-v", "quiet", "-t", str(min(1800.0, max_end)), "-i", clip_path, "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "pipe:1"],
            capture_output=True, timeout=20
        )
        raw = proc.stdout
        if len(raw) >= 16000:
            y = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
            global_rms = float(np.sqrt(np.mean(y ** 2))) + 1e-5
            for s in segs:
                i0 = max(0, int(float(s["start"]) * 8000))
                i1 = min(len(y), int(float(s["end"]) * 8000))
                if i1 - i0 < 400:
                    s["excitementScore"] = 0.5
                    continue
                seg_y = y[i0:i1]
                seg_rms = float(np.sqrt(np.mean(seg_y ** 2)))
                peak_ratio = float(np.max(np.abs(seg_y))) / (seg_rms + 1e-5)
                zcr = float(np.mean(np.abs(np.diff(np.signbit(seg_y)))))
                txt_low = str(s.get("text", "")).lower()
                lex_boost = 0.25 if any(k in txt_low for k in humor_lexicon) or "!" in txt_low else 0.0
                score = min(1.0, round(0.35 * min(2.0, seg_rms / global_rms) + 0.12 * min(4.0, peak_ratio / 3.0) + 0.6 * min(0.4, zcr) + lex_boost, 2))
                s["excitementScore"] = score
                s["humorCue"] = bool(score >= 0.72 or lex_boost > 0)
            return
    except Exception:
        pass
    for s in segs:
        txt_low = str(s.get("text", "")).lower()
        has_lex = any(k in txt_low for k in humor_lexicon) or "!" in txt_low
        s["excitementScore"] = 0.8 if has_lex else 0.55
        s["humorCue"] = has_lex


def _extract_mp3_16k(ffmpeg: str, clip_path: str, out_mp3: str, start_sec: float = 0.0, dur_sec: float | None = None) -> bool:
    """Extract denoised 16kHz mono speech MP3 (32kbps, ~220KB/min) for fast 100% cloud transcription."""
    ss_args = ["-ss", str(round(max(0.0, start_sec), 2))] if start_sec > 0.0 else []
    t_args = ["-t", str(round(dur_sec, 2))] if dur_sec else []
    try:
        subprocess.run(
            [
                ffmpeg, "-nostdin", "-y", *ss_args, "-i", clip_path, *t_args,
                "-vn", "-ac", "1", "-ar", "16000",
                "-af", "highpass=f=85,lowpass=f=7500,afftdn=nf=-25,loudnorm",
                "-c:a", "libmp3lame", "-b:a", "32k", out_mp3,
            ],
            check=True, capture_output=True, timeout=35
        )
        return os.path.exists(out_mp3) and os.path.getsize(out_mp3) > 1200
    except Exception:
        return False


def _repair_collapsed_segments(ffmpeg: str, clip_path: str, info: dict, tmpdir: str, language: str) -> dict:
    """Whisper sometimes collapses 20-30 s of real speech into one short garbage line (quiet voice, kitchen noise).
    A line with far too few words for its length is transcribed again in 10 s pieces and replaced."""
    segs = info.get("segments") or []
    if not segs or not (os.environ.get("GROQ_API_KEY") or os.environ.get("OPENAI_API_KEY")):
        return info
    out, repaired = [], 0
    for sg in segs:
        st, en = float(sg.get("start", 0.0)), float(sg.get("end", 0.0))
        n_words = len(str(sg.get("text", "")).split())
        if en - st < 8.0 or n_words / max(0.1, en - st) >= 0.9:
            out.append(sg)
            continue
        fresh = []
        t = st
        while t < en - 0.5:
            c_dur = min(10.5, en - t)
            mp3 = os.path.join(tmpdir, f"repair_{repaired}_{int(t * 10)}.mp3")
            got = None
            if _extract_mp3_16k(ffmpeg, clip_path, mp3, start_sec=t, dur_sec=c_dur):
                got = _transcribe_with_cloud_whisper(mp3, language=language)
            for cs in got or []:
                cs["start"] = round(t + float(cs["start"]), 2)
                cs["end"] = round(min(en, t + float(cs["end"])), 2)
                for wd in cs.get("words") or []:
                    wd["start"] = round(t + float(wd["start"]), 3)
                    wd["end"] = round(t + float(wd["end"]), 3)
                if cs["end"] > cs["start"] and str(cs.get("text", "")).strip():
                    fresh.append(cs)
            t += 10.0
        fresh_words = sum(len(str(c.get("text", "")).split()) for c in fresh)
        if fresh and fresh_words > n_words * 1.5:
            out.extend(_split_segments_into_clauses(fresh))
            repaired += 1
        else:
            out.append(sg)
    if repaired:
        info = dict(info)
        info["segments"] = out
        info["words"] = [wd for s_ in out for wd in (s_.get("words") or [])]
        info["fullText"] = " ".join(s_["text"] for s_ in out).strip()
        info["repairedSegments"] = repaired
    return info


def transcribe_full_video(ffmpeg: str, clip_path: str, duration: float, has_audio: bool, tmpdir: str, language: str = "en") -> dict:
    info = _transcribe_full_video_raw(ffmpeg, clip_path, duration, has_audio, tmpdir, language)
    try:
        return _repair_collapsed_segments(ffmpeg, clip_path, info, tmpdir, language)
    except Exception:  # noqa: BLE001
        return info


def _transcribe_full_video_raw(ffmpeg: str, clip_path: str, duration: float, has_audio: bool, tmpdir: str, language: str = "en") -> dict:
    """
    100% VAD-Driven Full-Timeline Transcription:
      - With cloud Whisper keys (GROQ_API_KEY / OPENAI_API_KEY): packs ALL voiced speech into
        55s denoised MP3 batches (up to 80 chunks = full timeline coverage) and transcribes in parallel.
      - Offline fallback: VAD + whisper.cpp with culinary prompt & excitement scoring.
    """
    if not has_audio:
        return {"hasSpeech": False, "engine": "none", "segments": [], "words": [], "fullText": ""}

    # Optional Amazon Transcribe path (enabled strictly via NANI_USE_AWS_TRANSCRIBE=true + NANI_S3_BUCKET; capped at 25 min by default to protect 60-min Free Tier)
    max_aws_sec = float(os.environ.get("NANI_TRANSCRIBE_MAX_SEC", "1500") or 1500)
    if os.environ.get("NANI_USE_AWS_TRANSCRIBE", "false").strip().lower() in ("1", "true", "yes", "on") and duration <= max_aws_sec:
        try:
            from aws_transcribe import transcribe_audio_with_aws
            aws_mp3 = os.path.join(tmpdir, "aws_transcribe_full.mp3")
            if _extract_mp3_16k(ffmpeg, clip_path, aws_mp3):
                aws_res = transcribe_audio_with_aws(aws_mp3, language=language)
                if aws_res and aws_res.get("segments"):
                    all_segs = _split_segments_into_clauses(aws_res["segments"])
                    all_segs = _sanitize_timeline(all_segs, duration)
                    _attach_acoustic_excitement_scores(ffmpeg, clip_path, all_segs)
                    all_words = [wd for s in all_segs for wd in (s.get("words") or [])]
                    full_text = " ".join(s["text"] for s in all_segs).strip()
                    return {
                        "hasSpeech": bool(all_segs),
                        "engine": "aws_transcribe",
                        "segments": all_segs,
                        "words": all_words,
                        "fullText": full_text,
                        "s3Uri": aws_res.get("s3Uri"),
                        "jobName": aws_res.get("jobName"),
                    }
        except Exception:  # noqa: BLE001
            pass

    # Use VAD-split transcription for any video > 50s so silent pauses are skipped and EVERY spoken chapter is covered
    if duration > 50.0:
        import concurrent.futures
        has_cloud = bool(os.environ.get("GROQ_API_KEY") or os.environ.get("OPENAI_API_KEY"))
        intervals = _detect_speech_intervals(ffmpeg, clip_path, duration)
        if has_cloud:
            chunk_len = 110.0 if duration > 1200.0 else 55.0
            chunks = _pack_voiced_chunks(intervals, max_chunk_dur=chunk_len, gap_merge=2.5, max_chunks=80)
        else:
            chunks = _pack_voiced_chunks(intervals, max_chunk_dur=26.0, gap_merge=1.8, max_chunks=20)
        if not chunks:
            chunks = [(0.0, min(duration, 55.0 if has_cloud else 26.0))]

        if has_cloud:
            def _run_cloud_chunk(args_tup):
                c_i, c_st, c_en = args_tup
                c_dur = max(0.8, c_en - c_st)
                cmp3 = os.path.join(tmpdir, f"chunk_{c_i}.mp3")
                ok = _extract_mp3_16k(ffmpeg, clip_path, cmp3, start_sec=c_st, dur_sec=c_dur)
                audio_p = cmp3
                if not ok:
                    cwav = os.path.join(tmpdir, f"chunk_{c_i}.wav")
                    if not _extract_wav_16k(ffmpeg, clip_path, cwav, start_sec=c_st, dur_sec=c_dur):
                        return c_i, None
                    audio_p = cwav
                c_segs = _transcribe_with_cloud_whisper(audio_p, language=language)
                if not c_segs:
                    return c_i, None
                for cs in c_segs:
                    cs["start"] = round(c_st + cs["start"], 2)
                    cs["end"] = round(c_st + cs["end"], 2)
                    for wd in cs.get("words") or []:
                        wd["start"] = round(c_st + wd["start"], 3)
                        wd["end"] = round(c_st + wd["end"], 3)
                return c_i, _split_segments_into_clauses(c_segs)

            indexed_results = {}
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                futs = [pool.submit(_run_cloud_chunk, (ci, st, en)) for ci, (st, en) in enumerate(chunks)]
                for fut in concurrent.futures.as_completed(futs):
                    try:
                        ci, c_segs = fut.result()
                        if c_segs:
                            indexed_results[ci] = c_segs
                    except Exception:
                        pass
            if indexed_results:
                all_segs = []
                for ci in sorted(indexed_results.keys()):
                    all_segs.extend(indexed_results[ci])
                all_segs = _sanitize_timeline(all_segs, duration)
                _attach_acoustic_excitement_scores(ffmpeg, clip_path, all_segs)
                all_words = [wd for s in all_segs for wd in (s.get("words") or [])]
                full_text = " ".join(s["text"] for s in all_segs).strip()
                return {"hasSpeech": True, "engine": "cloud_whisper", "segments": all_segs, "words": all_words, "fullText": full_text}

        # Prefer fast base model only when >10 chunks exist locally so 14-min full transcription finishes in <50s
        use_fast_model = len(chunks) > 10 and not has_cloud
        all_segs = []
        used_engine = "whisper_cpp_base" if use_fast_model else "whisper_cpp_small"
        for c_i, (c_st, c_en) in enumerate(chunks):
            c_dur = max(0.8, c_en - c_st)
            cwav = os.path.join(tmpdir, f"chunk_{c_i}.wav")
            if not _extract_wav_16k(ffmpeg, clip_path, cwav, start_sec=c_st, dur_sec=c_dur):
                continue
            try:
                with open(cwav, "rb") as f:
                    raw = f.read()[44:]
                arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                if len(arr) < 1600 or float(np.sqrt(np.mean(arr ** 2))) < 0.006:
                    continue
            except Exception:
                continue
            c_segs = _transcribe_with_cloud_whisper(cwav, language=language)
            if c_segs:
                used_engine = "cloud_whisper"
                for cs in c_segs:
                    cs["start"] = round(c_st + cs["start"], 2)
                    cs["end"] = round(c_st + cs["end"], 2)
                    for wd in cs.get("words") or []:
                        wd["start"] = round(c_st + wd["start"], 3)
                        wd["end"] = round(c_st + wd["end"], 3)
                c_segs = _split_segments_into_clauses(c_segs)
            else:
                if use_fast_model and os.path.exists(r"C:\whisper_cpp\ggml-base.bin"):
                    # Direct fast base invocation for dense multi-chunk coverage
                    exe = r"C:\whisper_cpp\Release\whisper-cli.exe"
                    out_p = os.path.join(tmpdir, f"wcpp_b_{c_i}")
                    try:
                        lang_flag = (language or "en").strip().lower()
                        if lang_flag not in ("en", "hi", "mr", "auto"):
                            lang_flag = "en"
                        subprocess.run(
                            [exe, "-t", "8", "-m", r"C:\whisper_cpp\ggml-base.bin", "-f", cwav, "-l", lang_flag,
                             "--prompt", "Home cooking recipe tutorial, ingredients, funny kitchen banter, ghee, cheese, pasta, stir, cook.",
                             "-et", "2.4", "-lpt", "-1.0", "-ojf", "-of", out_p],
                            check=True, capture_output=True, timeout=35
                        )
                        jpath = out_p + ".json"
                        if os.path.exists(jpath):
                            with open(jpath, "r", encoding="utf-8", errors="ignore") as jf:
                                jdata = json.load(jf)
                            parsed_b = []
                            for it in jdata.get("transcription") or []:
                                rtxt = re.sub(r"\[[^\]]+\]|\([^)]+\)", "", str(it.get("text", "")).strip()).strip()
                                if not rtxt:
                                    continue
                                off = it.get("offsets") or {}
                                st_s = round(c_st + float(off.get("from", 0)) / 1000.0, 2)
                                en_s = round(c_st + float(off.get("to", float(off.get("from", 0)) + 1600)) / 1000.0, 2)
                                wds, cw, cs0, ce0 = [], "", None, None
                                for tk in it.get("tokens") or []:
                                    rt = str(tk.get("text", ""))
                                    if not rt or rt.startswith("[_") or re.fullmatch(r"\[[^\]]+\]", rt.strip()):
                                        continue
                                    to = tk.get("offsets") or {}
                                    t0 = round(c_st + float(to.get("from", 0)) / 1000.0, 3)
                                    t1 = round(c_st + float(to.get("to", float(to.get("from", 0)) + 80)) / 1000.0, 3)
                                    if rt.startswith(" ") and cw.strip():
                                        wds.append({"word": cw.strip(), "start": cs0, "end": max(cs0 + 0.06, ce0)})
                                        cw, cs0, ce0 = rt.lstrip(), t0, t1
                                    else:
                                        if not cw:
                                            cs0 = t0
                                        cw += rt.lstrip() if not cw else rt
                                        ce0 = t1
                                if cw.strip():
                                    wds.append({"word": cw.strip(), "start": cs0 if cs0 is not None else st_s, "end": max((cs0 or st_s) + 0.06, ce0 or en_s)})
                                parsed_b.append({"start": st_s, "end": max(st_s + 0.4, en_s), "text": rtxt, "words": wds})
                            c_segs = _split_segments_into_clauses(parsed_b) if parsed_b else None
                            used_engine = "whisper_cpp_vad_base"
                        else:
                            c_segs = None
                    except Exception:
                        c_segs = None
                else:
                    c_segs, wlabel = _transcribe_with_whisper_cpp(cwav, tmpdir, language=language, offset_sec=c_st, tag=str(c_i))
                    if c_segs:
                        used_engine = wlabel
            if c_segs:
                all_segs.extend(c_segs)
        if all_segs:
            all_segs = _sanitize_timeline(all_segs, duration)
            _attach_acoustic_excitement_scores(ffmpeg, clip_path, all_segs)
            all_words = [wd for s in all_segs for wd in (s.get("words") or [])]
            full_text = " ".join(s["text"] for s in all_segs).strip()
            return {"hasSpeech": True, "engine": used_engine, "segments": all_segs, "words": all_words, "fullText": full_text}

    # Verify non-silent energy first
    wav_full = os.path.join(tmpdir, "full_16k.wav")
    if not _extract_wav_16k(ffmpeg, clip_path, wav_full):
        return {"hasSpeech": False, "engine": "none", "segments": [], "words": [], "fullText": ""}

    # Quick RMS energy check
    try:
        with open(wav_full, "rb") as f:
            raw = f.read()[44:]
        if len(raw) < 3200:
            return {"hasSpeech": False, "engine": "none", "segments": [], "words": [], "fullText": ""}
        arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        rms = float(np.sqrt(np.mean(arr ** 2)))
        if rms < 0.008:
            return {"hasSpeech": False, "engine": "ambient_silent", "segments": [], "words": [], "fullText": ""}
    except Exception:
        pass

    segs = _transcribe_with_cloud_whisper(wav_full, language=language)
    engine = "cloud_whisper"
    if segs:
        segs = _split_segments_into_clauses(segs)
    if not segs:
        segs, wlabel = _transcribe_with_whisper_cpp(wav_full, tmpdir, language=language)
        engine = wlabel
    if not segs:
        segs = _transcribe_with_faster_whisper(wav_full)
        engine = "faster_whisper"
    if not segs:
        intervals = _detect_speech_intervals(ffmpeg, clip_path, duration)
        segs = _transcribe_with_windows_sapi(ffmpeg, clip_path, intervals, tmpdir)
        engine = "windows_sapi"

    if not segs:
        return {"hasSpeech": False, "engine": "audio_non_speech", "segments": [], "words": [], "fullText": ""}

    segs = _sanitize_timeline(segs, duration)
    _attach_acoustic_excitement_scores(ffmpeg, clip_path, segs)
    all_words = []
    for s in segs:
        for wd in s.get("words") or []:
            all_words.append(wd)
    full_text = " ".join(s["text"] for s in segs).strip()
    return {"hasSpeech": True, "engine": engine, "segments": segs, "words": all_words, "fullText": full_text}


def _describe_frames_multimodal(b64_frames: list, timestamps: list) -> dict:
    """Ask Gemini Flash or local Ollama Vision model to describe real visible cooking ingredients & actions."""
    notes = {}
    if not b64_frames:
        return notes

    # 1. Try local Ollama Vision model (if pulled)
    try:
        tags = json.loads(urllib.request.urlopen(f"{OLLAMA_URL}/api/tags", timeout=1.2).read().decode("utf-8"))
        v_model = next(
            (m["name"] for m in tags.get("models", []) if any(k in m["name"].lower() for k in ("vl", "llava", "moondream", "vision"))),
            None
        )
        if v_model:

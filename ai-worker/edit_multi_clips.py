import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import time
import urllib.request
try:  # the backend runs python without PYTHONIOENCODING; keep emoji / Devanagari output from crashing
    import sys as _sys
    _sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    _sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
import numpy as np

sys.path.insert(0, r"D:\py_deps")
sys.path.insert(0, os.path.dirname(__file__))
import imageio_ffmpeg
from bgm_gen import ensure_whoosh_sfx, ensure_sfx, build_music_bed
from external_ai_providers import interpret_edit_prompt_with_ollama, get_provider_capabilities
from studio_planner import (
    STUDIO_PRESETS,
    detect_clean_scenes,
    decide_target_duration_and_segments,
    build_studio_editing_plan,
    build_remotion_and_shotstack_specs,
    run_qa_checks,
)
from transcriber import (
    transcribe_full_video,
    inspect_visual_semantics_cv2,
    understand_transcript_and_clip_moments,
    _transcribe_with_cloud_whisper,
)
from story_director import build_and_verify_story_cut, _call_story_llm_json
from video_understanding import understand_video
from style_library import (
    FONTS,
    FONTS_DIR,
    ALL_TRANSITIONS,
    build_style_plan,
    plan_transitions,
    transition_duration,
    stage_to_section,
    is_auto,
)
from caption_sync import build_synced_captions, ingredient_chips
from final_qa import run_final_qa
from speech_focus import detect_speech_language, romanize_segments, mark_background_speech, mute_ranges_for, plan_project, proofread_segments
from reel_structure import (
    TEMPLATES as REEL_TEMPLATES,
    PLAYBOOK as REEL_PLAYBOOK,
    REQUIRED_BEATS,
    _frame_sheet,
    retitle_shots,
    find_missing_visual_steps,
    words_in_range,
    choose_template,
    find_finish_and_showcase,
    enforce_blueprint,
    find_fun_moments,
    refine_showcase,
    factcheck_and_write_hook,
    verify_reel_plan,
    verify_showcase_visual,
)

STORAGE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "local-storage"))
TRANSCRIPT_CACHE = os.path.join(STORAGE_DIR, "cache", "transcripts")
REMOTION_SCRIPT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "remotion-studio", "render_overlay.mjs"))


def _node_exe() -> str:
    import shutil
    for cand in (os.environ.get("NODE_EXE"), shutil.which("node"), r"D:\nodejs\node.exe", r"C:\Program Files\nodejs\node.exe"):
        if cand and os.path.exists(cand):
            return cand
    return "node"


DEFAULT_TITLES = {"", "nani's kitchen special", "my kitchen reel", "nani's kitchen reel"}

AUTO_EDITOR_EXE = r"D:\py_deps\bin\auto-editor.exe"


def get_ffmpeg():
    return imageio_ffmpeg.get_ffmpeg_exe()


def probe_video(ffmpeg: str, path: str):
    proc = subprocess.run([ffmpeg, "-nostdin", "-i", path], capture_output=True, text=True, encoding="utf-8", errors="ignore")
    stderr = proc.stderr
    dur_match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", stderr)
    duration = 5.0
    if dur_match:
        h, m, s = int(dur_match.group(1)), int(dur_match.group(2)), float(dur_match.group(3))
        duration = h * 3600 + m * 60 + s
    has_audio = "Audio:" in stderr
    dim_match = re.search(r"Video:.*?(\d{3,4})x(\d{3,4})", stderr)
    vw, vh = (int(dim_match.group(1)), int(dim_match.group(2))) if dim_match else (1080, 1920)
    return duration, has_audio, vw, vh


def detect_non_silent_start(ffmpeg: str, path: str, has_audio: bool, duration: float):
    if not has_audio or duration < 4.0:
        return 0.0
    proc = subprocess.run(
        [ffmpeg, "-nostdin", "-t", str(min(30.0, duration)), "-i", path, "-af", "silencedetect=noise=-35dB:d=1.0", "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="ignore"
    )
    m = re.search(r"silence_end:\s*([\d.]+)", proc.stderr)
    if m:
        end_t = float(m.group(1))
        if 0.4 < end_t < min(30.0, duration - 2.5):
            return round(end_t, 2)
    return 0.0


def maybe_auto_editor_trim(clip_path: str, has_audio: bool, duration: float, tmpdir: str, idx: int) -> tuple[str, bool]:
    """Use auto-editor CLI on medium narrated clips (7.5s-90s) to cut dead silences cleanly."""
    if not has_audio or duration < 7.5 or duration > 90.0 or not os.path.exists(AUTO_EDITOR_EXE):
        return clip_path, False
    out_trimmed = os.path.join(tmpdir, f"ae_{idx}.mp4")
    try:
        subprocess.run(
            [AUTO_EDITOR_EXE, clip_path, "--margin", "0.2sec", "--no-open", "-o", out_trimmed],
            check=True, capture_output=True, timeout=18
        )
        if os.path.exists(out_trimmed) and os.path.getsize(out_trimmed) > 50_000:
            return out_trimmed, True
    except Exception:
        pass
    return clip_path, False


def analyze_audio_sound(ffmpeg: str, path: str, start_t: float, seg_dur: float):
    cmd = [
        ffmpeg, "-nostdin", "-v", "quiet", "-ss", str(start_t), "-t", str(seg_dur), "-i", path,
        "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "pipe:1"
    ]
    proc = subprocess.run(cmd, capture_output=True)
    raw = proc.stdout
    if len(raw) < 1600:
        return None, 0.0
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    rms = float(np.sqrt(np.mean(samples ** 2)))
    if rms < 0.008:
        return None, rms

    chunk = 400
    n_chunks = len(samples) // chunk
    if n_chunks < 4:
        return None, rms
    env = np.sqrt(np.mean(samples[:n_chunks * chunk].reshape((n_chunks, chunk)) ** 2, axis=1))
    crest = float(np.max(np.abs(samples)) / (rms + 1e-6))
    dyn_range = float(np.std(env) / (np.mean(env) + 1e-6))

    if dyn_range > 0.75 and crest > 5.0:
        return "Crisp chopping & pan sizzling sounds", rms
    elif dyn_range > 0.50:
        return "Nani's kitchen narration & prep", rms
    elif rms > 0.04:
        return "Bubbling boil & simmering sounds", rms
    return "Gentle cooking & stirring sounds", rms


def extract_timeline_windows(ffmpeg: str, path: str, duration: float, min_start: float = 0.0, target_len: float = 3.0, scenes: list = None, num_buckets: int = 1):
    """
    Analyze video motion/color energy to extract `num_buckets` non-overlapping highlight windows.
    For long videos (>110s), uses fast keyframe-seek sampling around evenly spaced stage anchors
    instead of decoding an entire 1-hour video sequentially.
    """
    stage_names = ["Opening Prep", "Heating & Base", "Active Cooking", "Simmer & Aroma", "Golden Roast", "Peak Action", "Final Plating"]
    size = 96
    frame_bytes = size * size * 3

    if duration > 110.0:
        usable_start = min_start if min_start < duration - 5.0 else 0.0
        usable_dur = max(5.0, duration - usable_start)
        buckets = max(1, min(num_buckets, 7))
        results = []
        for b in range(buckets):
            frac = (b + 0.35) / float(buckets)
            anchor = round(min(duration - max(4.0, target_len), usable_start + frac * usable_dur), 2)
            sample_dur = min(10.0, max(3.0, duration - anchor))
            cmd = [
                ffmpeg, "-nostdin", "-v", "quiet", "-ss", str(max(0.0, anchor)), "-t", str(sample_dur),
                "-i", path, "-vf", f"fps=2,scale={size}:{size},format=rgb24", "-f", "rawvideo", "pipe:1"
            ]
            proc = subprocess.run(cmd, capture_output=True, timeout=12)
            raw = proc.stdout
            n_fr = len(raw) // frame_bytes
            if n_fr >= 4:
                frames = np.frombuffer(raw[:n_fr * frame_bytes], dtype=np.uint8).reshape((n_fr, size, size, 3)).astype(np.float32)
                mot = np.zeros(n_fr, dtype=np.float32)
                mot[1:] = np.mean(np.abs(frames[1:] - frames[:-1]), axis=(1, 2, 3))
                win = max(2, min(n_fr, int(round(target_len * 2))))
                best_i = max(0, min(n_fr - win, int(np.argmax([float(np.mean(mot[i:i + win])) for i in range(max(1, n_fr - win + 1))]))))
                w_st = round(anchor + best_i / 2.0, 2)
                w_en = round(min(duration, w_st + (win / 2.0)), 2)
                wf = frames[best_i:best_i + win]
                mr, mg, mb = float(np.mean(wf[:, :, :, 0])), float(np.mean(wf[:, :, :, 1])), float(np.mean(wf[:, :, :, 2]))
                avg_m = float(np.mean(mot[best_i:best_i + win]))
                cue = (
                    "High-heat sizzling & tossing" if avg_m > 13.0 and mr > mb + 18
                    else "Active mixing & bubbling pot" if avg_m > 10.5
                    else "Golden roasting & rich spices" if mr > mb + 25
                    else "Fresh herbs & vegetable prep" if mg > mr + 4
                    else "Slow-cooking Nani's dish"
                )
                norm_s = round(min(0.99, max(0.68, (avg_m + 6.0) / 22.0)), 2)
            else:
                w_st, w_en, norm_s, cue = anchor, round(min(duration, anchor + target_len), 2), 0.78, "Active cooking preparation"
            st_lbl = "Full Highlight" if buckets == 1 else stage_names[min(len(stage_names) - 1, int(b * (len(stage_names) - 1) / max(1, buckets - 1)))]
            results.append({"startSec": w_st, "endSec": w_en, "motionScore": norm_s, "visualCue": cue, "stage": st_lbl})
        return results

    fps = 2
    cmd = [
        ffmpeg, "-nostdin", "-v", "quiet", "-i", path,
        "-vf", f"fps={fps},scale={size}:{size},format=rgb24",
        "-f", "rawvideo", "pipe:1"
    ]
    proc = subprocess.run(cmd, capture_output=True)
    raw = proc.stdout
    num_frames = len(raw) // frame_bytes

    if num_frames < 4:
        start = min_start if min_start + target_len <= duration else 0.0
        return [{
            "startSec": round(start, 2),
            "endSec": round(min(duration, start + target_len), 2),
            "motionScore": 0.75,
            "visualCue": "Fresh ingredients & prep",
            "stage": "Full Clip",
        }]

    frames = np.frombuffer(raw[:num_frames * frame_bytes], dtype=np.uint8).reshape((num_frames, size, size, 3)).astype(np.float32)
    motion = np.zeros(num_frames, dtype=np.float32)
    motion[1:] = np.mean(np.abs(frames[1:] - frames[:-1]), axis=(1, 2, 3))

    brightness = np.mean(frames, axis=(1, 2, 3))
    r_ch = np.mean(frames[:, :, :, 0], axis=(1, 2))
    b_ch = np.mean(frames[:, :, :, 2], axis=(1, 2))
    warmth = np.clip(r_ch - b_ch, 0, 80) * 0.12
    score = motion * 1.4 + warmth + np.where((brightness > 45) & (brightness < 230), 6.0, 0.0)

    usable_start = min_start if min_start < duration - 2.0 else 0.0
    usable_dur = max(2.0, duration - usable_start)
    num_buckets = max(1, min(num_buckets, max(1, int(usable_dur // 2.3))))

    stage_names = ["Opening Prep", "Heating & Base", "Active Cooking", "Simmer & Aroma", "Golden Roast", "Peak Action", "Final Plating"]
    results = []
    min_frame = int(usable_start * fps)
    total_avail_frames = max(2, num_frames - min_frame)
    bucket_frames = max(2, total_avail_frames // num_buckets)

    for b in range(num_buckets):
        b_start = min_frame + b * bucket_frames
        b_end = num_frames if b == num_buckets - 1 else min(num_frames, b_start + bucket_frames)
        win = max(2, min(b_end - b_start, int(round(target_len * fps))))

        best_idx = b_start
        best_score = -1e9
        for i in range(b_start, max(b_start + 1, b_end - win + 1)):
            t_sec = i / float(fps)
            cut_penalty = 0.0
            if scenes and len(scenes) > 1:
                for _, s_end in scenes[:-1]:
                    if t_sec < s_end < t_sec + target_len:
                        cut_penalty = 6.0
                        break
            s = float(np.mean(score[i:i + win])) - cut_penalty
            if s > best_score:
                best_score = s
                best_idx = i

        w_start = round(min(best_idx / float(fps), max(0.0, duration - (win / float(fps)))), 2)
        w_end = round(min(duration, w_start + (win / float(fps))), 2)
        norm_score = round(min(0.99, max(0.65, (best_score + 2.0) / 22.0)), 2)

        win_frames = frames[best_idx:best_idx + win]
        mean_r = float(np.mean(win_frames[:, :, :, 0]))
        mean_g = float(np.mean(win_frames[:, :, :, 1]))
        mean_b = float(np.mean(win_frames[:, :, :, 2]))
        avg_motion = float(np.mean(motion[best_idx:best_idx + win]))

        if avg_motion > 13.0 and mean_r > mean_b + 18:
            cue = "High-heat sizzling & tossing"
        elif avg_motion > 10.5:
            cue = "Active mixing & bubbling pot"
        elif mean_r > mean_b + 25:
            cue = "Golden roasting & rich spices"
        elif mean_g > mean_r + 4:
            cue = "Fresh herbs & vegetable prep"
        else:
            cue = "Slow-cooking Nani's dish"

        st_label = "Full Highlight" if num_buckets == 1 else stage_names[min(len(stage_names) - 1, int(b * (len(stage_names) - 1) / max(1, num_buckets - 1)))]
        results.append({
            "startSec": w_start,
            "endSec": w_end,
            "motionScore": norm_score,
            "visualCue": cue,
            "stage": st_label,
        })

    return results


def try_whisper_caption(clip_path: str, start_t: float, seg_dur: float):
    try:
        from faster_whisper import WhisperModel
        model = WhisperModel("tiny", device="cpu", compute_type="int8")
        segments, _ = model.transcribe(clip_path, word_timestamps=True)
        words = [s.text.strip() for s in segments if s.end >= start_t and s.start <= start_t + seg_dur]
        text = " ".join(words).strip()
        return text if len(text) > 3 else None
    except Exception:
        return None


def try_vision_caption(ffmpeg: str, clip_path: str, mid_t: float):
    vision_model = None
    try:
        tags_resp = json.loads(urllib.request.urlopen("http://localhost:11434/api/tags", timeout=1.0).read().decode())
        vision_model = next((m["name"] for m in tags_resp.get("models", []) if "vl" in m["name"] or "llava" in m["name"] or "vision" in m["name"]), None)
    except Exception:
        pass
    api_key = os.environ.get("GEMINI_API_KEY")
    if not vision_model and not api_key:
        return None

    try:
        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tf:
            jpg_path = tf.name
        subprocess.run([ffmpeg, "-nostdin", "-y", "-ss", str(mid_t), "-i", clip_path, "-frames:v", "1", "-update", "1", "-q:v", "5", jpg_path],
                       check=True, capture_output=True, timeout=8)
        with open(jpg_path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("utf-8")
        os.remove(jpg_path)

        if vision_model:
            try:
                payload = {
                    "model": vision_model,
                    "prompt": "Describe this cooking action in 4-6 catchy words for a Reel caption. No quotes.",
                    "images": [b64],
                    "stream": False
                }
                req = urllib.request.Request("http://localhost:11434/api/generate", data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
                resp = json.loads(urllib.request.urlopen(req, timeout=12).read().decode())
                txt = resp.get("response", "").strip()
                if txt:
                    return txt[:55]
            except Exception:
                pass

        if api_key:
            payload = {
                "contents": [{
                    "parts": [
                        {"text": "Describe the cooking action in this frame in 4 to 6 catchy words for a Reel caption. No quotes."},
                        {"inline_data": {"mime_type": "image/jpeg", "data": b64}}
                    ]
                }]
            }
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={api_key}"
            req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
            resp = json.loads(urllib.request.urlopen(req, timeout=8).read().decode())
            return resp["candidates"][0]["content"]["parts"][0]["text"].strip()[:55]
    except Exception:
        pass
    return None


def fmt_ass_time(sec: float) -> str:
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def hex_to_ass_bgr(hex_str: str, alpha: str = "00") -> str | None:
    """Convert #RRGGBB hex string to ASS color &HAABBGGRR."""
    if not hex_str:
        return None
    s = hex_str.strip().lstrip("#")
    if len(s) != 6 or not re.fullmatch(r"[0-9a-fA-F]{6}", s):
        return None
    r, g, b = s[0:2].upper(), s[2:4].upper(), s[4:6].upper()
    return f"&H{alpha.upper()}{b}{g}{r}"




# ============================================================================================
# Transcript cache (re-editing the same video with a new style never re-transcribes it)
# ============================================================================================
def cached_transcribe(ffmpeg: str, clip_path: str, dur: float, has_audio: bool, tmpdir: str, language: str) -> dict:
    try:
        st = os.stat(clip_path)
        ver = "v5" if language in ("hi", "mr") else "v3b"  # v5: Hindi large-v3 + collapsed-line repair
        key = hashlib.sha1(f"{ver}|{os.path.abspath(clip_path)}|{st.st_size}|{int(st.st_mtime)}|{language}".encode()).hexdigest()[:20]
    except Exception:
        key = None
    path = os.path.join(TRANSCRIPT_CACHE, key + ".json") if key else None
    if path and os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                info = json.load(f)
            info["cached"] = True
            return info
        except Exception:
            pass
    info = transcribe_full_video(ffmpeg, clip_path, dur, has_audio, tmpdir, language=language)
    if path and info.get("hasSpeech"):
        try:
            os.makedirs(TRANSCRIPT_CACHE, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(info, f, ensure_ascii=False)
        except Exception:
            pass
    return info


def _cache_json(name: str, build):
    path = os.path.join(TRANSCRIPT_CACHE, name + ".json")
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    val = build()
    if val:
        try:
            os.makedirs(TRANSCRIPT_CACHE, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(val, f, ensure_ascii=False)
        except Exception:
            pass
    return val


def _file_key(clip_path: str) -> str | None:
    try:
        st = os.stat(clip_path)
        return hashlib.sha1(f"{os.path.abspath(clip_path)}|{st.st_size}|{int(st.st_mtime)}".encode()).hexdigest()[:20]
    except Exception:
        return None


def detect_clip_language(ffmpeg: str, clip_path: str, dur: float, has_audio: bool, tmpdir: str) -> dict:
    if not has_audio:
        return {"language": "none", "source": "no audio"}
    fkey = _file_key(clip_path)
    probe = lambda: detect_speech_language(ffmpeg, clip_path, dur, tmpdir)  # noqa: E731
    return (_cache_json(f"lang_{fkey}", probe) if fkey else probe()) or {"language": "en", "source": "probe failed"}


def transcribe_clip(ffmpeg: str, clip_path: str, dur: float, has_audio: bool, tmpdir: str, speech_cfg: str, caption_lang: str,
                    detected: dict | None = None) -> dict:
    """
    Transcribe in the language actually spoken. speech_cfg 'auto' (default) detects it with a Whisper probe, so a
    Hindi / Hinglish cook is no longer forced (and garbled) into English. Hindi is shown as Roman Hinglish captions
    unless Devanagari captions were asked for (caption language 'hi'). Results are cached per file.
    """
    if not has_audio:
        return {"hasSpeech": False, "engine": "none", "segments": [], "words": [], "fullText": "", "speechLanguage": {"language": "none"}}
    try:
        st = os.stat(clip_path)
        fkey = hashlib.sha1(f"{os.path.abspath(clip_path)}|{st.st_size}|{int(st.st_mtime)}".encode()).hexdigest()[:20]
    except Exception:
        fkey = None
    det = {"language": speech_cfg, "source": "config"}
    if speech_cfg in ("", "auto"):
        det = detected or detect_clip_language(ffmpeg, clip_path, dur, has_audio, tmpdir)
    lang = str(det.get("language") or "en")
    roman = lang != "en" and str(caption_lang).lower() != "hi"
    base = lambda: cached_transcribe(ffmpeg, clip_path, dur, has_audio, tmpdir, lang)  # noqa: E731
    if roman and fkey:
        def build():
            info0 = base()
            if not info0.get("hasSpeech"):
                return None
            info0 = json.loads(json.dumps(info0))
            info0["romanize"] = romanize_segments(info0["segments"], _call_story_llm_json)
            info0["words"] = [w for s in info0["segments"] for w in (s.get("words") or [])]
            info0["fullText"] = " ".join(s["text"] for s in info0["segments"]).strip()
            return info0
        info = _cache_json(f"roman3_{fkey}_{lang}", build) or base()
    else:
        info = base()
    info = dict(info)
    info["speechLanguage"] = dict(det, captions="roman" if roman else lang)
    return info


# ============================================================================================
# ASS fallback (used only if Remotion is unavailable): phrase captions with real word timings
# ============================================================================================
def _css_to_ass(color: str, default: str = "&H00FFFFFF", alpha: str = "00") -> str:
    c = (color or "").strip()
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", c)
    if m:
        h = m.group(1)
        return f"&H{alpha}{h[4:6]}{h[2:4]}{h[0:2]}".upper()
    m = re.fullmatch(r"rgba?\((\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*,\s*([\d.]+))?\)", c)
    if m:
        r, g, b = (int(m.group(i)) for i in (1, 2, 3))
        a = float(m.group(4)) if m.group(4) else 1.0
        return f"&H{int(round((1 - a) * 255)):02X}{b:02X}{g:02X}{r:02X}"
    return default


def write_ass_phrases(ass_path: str, w: int, h: int, phrases: list, steps: list, style_plan: dict, title: str,
                      total_dur: float, show_steps: bool, show_title: bool, show_outro: bool):
    th = style_plan["captionTheme"]
    vertical = h > w
    font = FONTS.get(th.get("font"), FONTS["montserrat"])["family"]
    title_font = style_plan.get("titleFontFamily", "DM Serif Display")
    size = int(style_plan.get("fontSizePx", 48) * 0.9)
    pri = _css_to_ass(th.get("text", "#FFFFFF"))
    hi = _css_to_ass(th.get("highlight", "#FBBF24"))
    boxed = th.get("bg") in ("pill", "box", "glass", "paper")
    back = _css_to_ass(th.get("bgColor", "rgba(15,23,42,0.7)"), "&H990F172A")
    border_style, outline = (3, 10) if boxed else (1, max(2, int(th.get("stroke", 3) or 3) // 2 + 2))
    pos = style_plan.get("captionPosition", "bottom")
    align, margin_v = (8, int(h * 0.17)) if pos == "top" else ((5, 0) if pos == "middle" else (2, int(h * (0.235 if vertical else 0.085))))
    header = (
        "[Script Info]\nScriptType: v4.00+\n"
        f"PlayResX: {w}\nPlayResY: {h}\nScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Cap,{font},{size},{hi},{pri},{back if boxed else '&H00000000'},{back},-1,0,0,0,100,100,0,0,{border_style},{outline},2,{align},40,40,{margin_v},1\n"
        f"Style: Title,{title_font},{int(size * 1.1)},&H00FFFFFF,&H00FFFFFF,&H00000000,&H66000000,-1,0,0,0,100,100,0,0,1,3,3,8,40,40,{int(h * 0.14)},1\n"
        f"Style: Step,{title_font},{int(size * 0.62)},&H00FFFFFF,&H00FFFFFF,&H00000000,&H88000000,-1,0,0,0,100,100,0,0,1,2,2,7,28,28,{int(h * 0.085)},1\n"
        "\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    ev = []
    if show_title and title:
        ev.append(f"Dialogue: 2,{fmt_ass_time(0.1)},{fmt_ass_time(min(2.8, total_dur))},Title,,0,0,0,,{{\\fad(250,300)}}{title}")
    if show_steps:
        for s in steps:
            ev.append(f"Dialogue: 1,{fmt_ass_time(s['start'])},{fmt_ass_time(min(s['end'], s['start'] + 2.6))},Step,,0,0,0,,{{\\fad(150,200)}}{s['title']}")
    for ph in phrases:
        parts = []
        cursor = ph["start"]
        for wd in ph["words"]:
            lead_cs = max(0, int(round((float(wd["start"]) - cursor) * 100)))
            dur_cs = max(5, int(round((float(wd["end"]) - float(wd["start"])) * 100)))
            if lead_cs:
                parts.append(f"{{\\k{lead_cs}}}")
            parts.append(f"{{\\k{dur_cs}}}{wd['word']} ")
            cursor = float(wd["end"])
        text = "".join(parts).strip()
        if th.get("upper"):
            text = text.upper().replace("\\K", "\\k")
        ev.append(f"Dialogue: 0,{fmt_ass_time(ph['start'])},{fmt_ass_time(ph['end'])},Cap,,0,0,0,,{{\\fad(80,80)}}{text}")
    if show_outro and total_dur > 6:
        ev.append(f"Dialogue: 2,{fmt_ass_time(total_dur - 2.0)},{fmt_ass_time(total_dur)},Title,,0,0,0,,{{\\fad(300,200)}}{title}")
    with open(ass_path, "w", encoding="utf-8") as f:
        f.write(header + "\n".join(ev) + "\n")


# ============================================================================================
# Final composition: overlay (Remotion or ASS) + music bed with ducking + SFX + loudness
# ============================================================================================
def compose_final(ffmpeg: str, merged_raw: str, out_path: str, tmpdir: str, w: int, h: int, total_dur: float,
                  phrases: list, steps: list, chips: list, style_plan: dict, title: str, subtitle: str,
                  music_path: str | None, sfx_cuts: list, captions_enabled: bool, show_steps: bool,
                  show_outro: bool, section_cuts: list, beats: list, tag: str = "v1", reel_gfx: dict | None = None, sfx_events: list | None = None) -> dict:
    info = {"remotion": False, "assFallback": False, "remotionError": ""}
    extra_inputs, v_filter = [], "[0:v]null[vout]"
    th_fonts = set()
    if captions_enabled or show_steps or title:
        themes = {}
        for sec, st in style_plan["sectionStyles"].items():
            themes[sec] = {
                "fontFamily": st["fontFamily"], "fontWeight": int(st.get("fontWeight", 800)),
                "text": st["text"], "highlight": st["highlight"], "bg": st["bg"], "bgColor": st.get("bgColor", ""),
                "stroke": int(st.get("stroke", 0) or 0), "strokeColor": st.get("strokeColor"), "shadow": bool(st.get("shadow", True)),
                "upper": bool(st.get("upper", False)), "glow": bool(st.get("glow", False)), "gradient": st.get("gradient"),
                "animation": st["animation"], "fontSizePx": int(st["fontSizePx"]), "position": st["position"],
            }
            th_fonts.add(st.get("font"))
        th_fonts.add(style_plan.get("titleFont"))
        fonts = [{"family": FONTS[k]["family"], "file": FONTS[k]["file"]} for k in th_fonts if k in FONTS]
        fonts += [{"family": "Poppins", "file": "Poppins-Bold.ttf", "weight": 700}, {"family": "Poppins", "file": "Poppins-SemiBold.ttf", "weight": 600}]
        vfx_level = style_plan.get("vfxLevel", "subtle")
        props = {
            "title": title, "subtitle": subtitle, "titleFontFamily": style_plan.get("titleFontFamily", "DM Serif Display"),
            "accent": "#EA580C", "themes": themes,
            "phrases": [
                {"start": p["start"], "end": p["end"], "section": p.get("section", "PROCESS"),
                 "words": [{"w": x["word"], "s": round(float(x["start"]), 3), "e": round(float(x["end"]), 3), "em": bool(x.get("emphasis"))} for x in p["words"]]}
                for p in (phrases if captions_enabled else [])
            ],
            "steps": steps if show_steps else [],
            "chips": chips,
            "sectionCuts": section_cuts if vfx_level != "none" else [],
            "beats": [b for b in beats if b <= total_dur + 0.5],
            "vfx": {"level": vfx_level, "particles": style_plan.get("particles", "none"), "lightLeaks": vfx_level != "none", "progressBar": vfx_level != "none"},
            "showStepBadges": bool(show_steps), "showTitle": bool(title), "showOutro": bool(show_outro),
            "outroText": ((reel_gfx or {}).get("cta") or "Made with Nani's Kitchen AI"), "fonts": fonts, "durationSec": round(total_dur, 3),
            "reel": reel_gfx or {},
        }
        overlay = os.path.join(tmpdir, f"overlay_{tag}.webm")
        if os.path.exists(REMOTION_SCRIPT):
            spec_path = os.path.join(tmpdir, f"remotion_spec_{tag}.json")
            with open(spec_path, "w", encoding="utf-8") as sf:
                json.dump({"width": w, "height": h, "fps": 30, "durationInFrames": max(45, int(round(total_dur * 30))), "props": props}, sf, ensure_ascii=False)
            try:
                rem_timeout = min(900, max(180, int(total_dur * 6)))
                proc = subprocess.run([_node_exe(), REMOTION_SCRIPT, spec_path, overlay], capture_output=True, timeout=rem_timeout,
                                      cwd=os.path.dirname(REMOTION_SCRIPT))
                if proc.returncode == 0 and os.path.exists(overlay) and os.path.getsize(overlay) > 4000:
                    info["remotion"] = True
                    m_rs = re.search(r"REMOTION_RENDER_SEC:([\d.]+)", (proc.stdout or b"").decode("utf-8", "ignore"))
                    info["remotionRenderSec"] = float(m_rs.group(1)) if m_rs else None
                dbg = os.environ.get("NANI_DEBUG_DIR")
                if dbg:
                    import shutil as _sh
                    os.makedirs(dbg, exist_ok=True)
                    _sh.copy(spec_path, os.path.join(dbg, os.path.basename(spec_path)))
                else:
                    info["remotionError"] = (proc.stderr or b"").decode("utf-8", "ignore")[-400:]
            except Exception as e:  # noqa: BLE001
                info["remotionError"] = str(e)[:300]
        if info["remotion"]:
            extra_inputs.extend(["-c:v", "libvpx", "-i", overlay])
            v_filter = "[0:v][1:v]overlay=0:0:eof_action=pass[vout]"
        else:
            ass_path = os.path.join(tmpdir, f"captions_{tag}.ass")
            write_ass_phrases(ass_path, w, h, phrases if captions_enabled else [], steps, style_plan, title, total_dur, show_steps, bool(title), show_outro)
            ass_esc = ass_path.replace("\\", "/").replace(":", "\\:")
            fonts_esc = FONTS_DIR.replace("\\", "/").replace(":", "\\:")
            v_filter = f"[0:v]ass='{ass_esc}':fontsdir='{fonts_esc}'[vout]"
            info["assFallback"] = True

    filter_audio = []
    next_idx = 1 + len([x for x in extra_inputs if x == "-i"])
    voice_lbl = "[0:a]"
    if music_path:
        bgm_idx = next_idx
        extra_inputs.extend(["-i", music_path])
        next_idx += 1
        filter_audio.append(
            f"[{bgm_idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume=0.30,"
            f"afade=t=out:st={max(0.5, total_dur - 1.0)}:d=1.0[bgm_base]"
        )
        filter_audio.append("[0:a]aresample=48000,aformat=channel_layouts=stereo,asplit=2[voice_a][voice_sc]")
        filter_audio.append("[bgm_base][voice_sc]sidechaincompress=threshold=0.025:ratio=6:attack=80:release=500[bgm_ducked]")
        mix = ["[voice_a]", "[bgm_ducked]"]
        events = [(float(o), "whoosh") for o in (sfx_cuts or [])] + [(float(o), k) for o, k in (sfx_events or [])]
        events = sorted(events)[:40]
        if events:
            kinds = sorted({k for _o, k in events})
            vol = {"whoosh": 0.30, "pop": 0.42, "ding": 0.40, "boom": 0.55, "tick": 0.30}
            dl = []
            for kind in kinds:
                evs = [o for o, k in events if k == kind]
                extra_inputs.extend(["-i", ensure_sfx(kind)])
                s_idx = next_idx
                next_idx += 1
                labels = "".join(f"[{kind}{j}]" for j in range(len(evs)))
                if len(evs) == 1:
                    filter_audio.append(f"[{s_idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume={vol.get(kind, 0.3)},asplit=1{labels}")
                else:
                    filter_audio.append(f"[{s_idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume={vol.get(kind, 0.3)},asplit={len(evs)}{labels}")
                for j, off in enumerate(evs):
                    ms = max(0, int((off - (0.12 if kind == "whoosh" else 0.0)) * 1000))
                    filter_audio.append(f"[{kind}{j}]adelay={ms}|{ms}[{kind}d{j}]")
                    dl.append(f"[{kind}d{j}]")
            filter_audio.append(f"{''.join(dl)}amix=inputs={len(dl)}:normalize=0[sfx_all]")
            mix.append("[sfx_all]")
        filter_audio.append(f"{''.join(mix)}amix=inputs={len(mix)}:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[aout]")
    else:
        filter_audio.append("[0:a]aresample=48000,aformat=channel_layouts=stereo,loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[aout]")

    cmd = [
        ffmpeg, "-nostdin", "-y", "-i", merged_raw, *extra_inputs,
        "-filter_complex", f"{v_filter};{';'.join(filter_audio)}",
        "-map", "[vout]", "-map", "[aout]",
        "-t", f"{total_dur:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-profile:v", "high", "-pix_fmt", "yuv420p", "-r", "30",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart",
        out_path,
    ]
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0:
        raise RuntimeError("Final composition failed: " + (proc.stderr or b"").decode("utf-8", "ignore")[-800:])
    return info


def split_dead_air(c: dict, speed: float, min_gap: float = 1.0, keep: float = 0.3, max_cuts: int = 3) -> list:
    """Jump-cut long pauses inside a spoken clip (reel pacing). Never touches hook/showcase/silent shots."""
    ws = c.get("words") or []
    if c.get("beat") in ("HOOK", "SHOWCASE", "TASTE") or c.get("isSilentVisual") or len(ws) < 4:
        return [c]
    gaps = []
    for i in range(1, len(ws)):
        g0, g1 = float(ws[i - 1]["end"]) + keep, float(ws[i]["start"]) - keep
        if g1 - g0 >= min_gap - 2 * keep and g0 > c["startSec"] + 0.8 and g1 < c["endSec"] - 0.8:
            gaps.append((g0, g1))
    if not gaps:
        return [c]
    gaps = sorted(sorted(gaps, key=lambda g: g[1] - g[0], reverse=True)[:max_cuts])
    bounds, cur = [], float(c["startSec"])
    for g0, g1 in gaps:
        bounds.append((cur, g0))
        cur = g1
    bounds.append((cur, float(c["endSec"])))
    pieces = []
    for k, (a, b) in enumerate(bounds):
        if b - a < 0.9 and pieces:
            continue
        p = dict(c)
        p["startSec"], p["endSec"] = round(a, 2), round(b, 2)
        p["actualRawDur"] = round(b - a, 2)
        p["outSegDur"] = round((b - a) / speed, 2)
        p["words"] = [w for w in ws if a - 0.02 <= float(w["start"]) < b]
        p["jumpCut"] = k > 0
        if k > 0:
            p["brollStartSec"] = p["brollDurSec"] = None
        pieces.append(p)
    return pieces or [c]


def condense_long_shot(c: dict, speed: float, max_shot: float = 9.0) -> list:
    """Smart cuts inside a long shot: trim long silent lead-in / tail, cut silent stretches between spoken parts
    (keeping ~1 s of the action on each side), and cap long silent visual shots. Spoken words are never cut."""
    dur = float(c["endSec"]) - float(c["startSec"])
    if dur / max(0.5, speed) <= max_shot or c.get("beat") in ("SHOWCASE", "TASTE", "HOOK"):
        return [c]
    ws = c.get("words") or []
    a0, b0 = float(c["startSec"]), float(c["endSec"])
    if not ws:
        p = dict(c)
        p["endSec"] = round(a0 + max_shot * speed, 2)
        p["actualRawDur"] = round(p["endSec"] - a0, 2)
        p["outSegDur"] = round(p["actualRawDur"] / speed, 2)
        p["condensed"] = True
        return [p]
    w_first, w_last = float(ws[0]["start"]), float(ws[-1]["end"])
    a = max(a0, w_first - 1.2) if w_first - a0 > 3.0 else a0
    b = min(b0, w_last + 1.6) if b0 - w_last > 3.5 else b0
    q = dict(c)
    q["startSec"], q["endSec"] = round(a, 2), round(b, 2)
    q["actualRawDur"] = round(b - a, 2)
    q["outSegDur"] = round((b - a) / speed, 2)
    q["words"] = [w for w in ws if a - 0.02 <= float(w["start"]) < b]
    if q["outSegDur"] <= max_shot:
        q["condensed"] = True
        return [q]
    pieces = split_dead_air(q, speed, min_gap=2.6, keep=1.0, max_cuts=8)
    for pc in pieces:
        pc["condensed"] = True
    return pieces


def draft_recipe_from_video(dish: str, background: str, transcripts: list, shot_titles: list, language: str,
                            output_path: str, extra_dishes: list | None = None) -> dict:
    """If the recipe book (local-storage/recipes.json) has no recipe for this dish yet, write one from what the cook said
    (main voice only, Hinglish converted to English, home measures like 'thoda sa' / 'ek katori' converted to standard
    units) and what was seen on camera. The book itself is only READ here: the backend adds the draft to the book after
    the edit (it owns recipes.json), and a copy is written next to the output video for review."""
    from video_recipes import build_recipes, find_existing_recipe
    book_path = os.path.join(STORAGE_DIR, "recipes.json")
    try:
        with open(book_path, "r", encoding="utf-8") as f:
            book = json.load(f)
    except Exception:  # noqa: BLE001
        book = []
    if dish:
        hit = find_existing_recipe(dish, book)
        if hit:
            return {"status": "exists", "recipeId": hit.get("recipeId"), "title": hit.get("title"), "dish": dish}
    text = "\n".join(str(t.get("fullText") or "") for t in transcripts or []).strip()
    if len(text) < 80:
        return {"status": "no_speech", "dish": dish}
    seen, visual = set(), []
    for t in shot_titles:
        k = str(t or "").strip()
        if k and k.lower() not in seen:
            seen.add(k.lower())
            visual.append(k)
    seg_rows = []
    for ci, t in enumerate(transcripts or []):
        for sg in (t.get("segments") or []):
            if isinstance(sg, dict) and str(sg.get("text") or "").strip():
                seg_rows.append({"clip": ci + 1, "start": sg.get("start"), "end": sg.get("end"), "text": str(sg["text"]).strip()})
    recipes = build_recipes({"transcript": text, "dishes": [d for d in (extra_dishes or []) if d], "dish": dish,
                             "background": background, "visualSteps": visual, "language": language, "segments": seg_rows})
    recipes = [r for r in recipes if not find_existing_recipe(r.get("title", ""), book)]
    if not recipes:
        return {"status": "none", "dish": dish}
    for r in recipes:
        r["source"] = "video"
        r["sourceVideo"] = os.path.basename(output_path)
    file_path = os.path.splitext(output_path)[0] + ".recipe.json"
    try:
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump({"recipes": recipes}, f, ensure_ascii=False, indent=1)
    except Exception:  # noqa: BLE001
        file_path = None
    return {"status": "draft", "dish": dish, "recipes": recipes, "file": file_path}


def _is_default_title(t: str) -> bool:
    return (t or "").strip().lower() in DEFAULT_TITLES


# ============================================================================================
# Main pipeline
# ============================================================================================
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--clips", nargs="+", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--format", default="VERTICAL_9_16")
    parser.add_argument("--captions", default="true")
    parser.add_argument("--title", default="Nani's Kitchen Special")
    parser.add_argument("--prompt", default="")
    parser.add_argument("--custom-captions-b64", default="")
    parser.add_argument("--config-b64", default="")
    parser.add_argument("--no-deep-qa", action="store_true", help="skip AI visual/transcript review (faster)")
    args = parser.parse_args()
    t_start = time.time()
    timings = {}

    cfg = {}
    if args.config_b64:
        try:
            cfg = json.loads(base64.b64decode(args.config_b64).decode("utf-8"))
        except Exception:
            cfg = {}
    preset_key = cfg.get("stylePreset")
    if preset_key in STUDIO_PRESETS:
        for k, v in STUDIO_PRESETS[preset_key].items():
            if k != "label" and is_auto(cfg.get(k)):
                cfg[k] = v

    style = interpret_edit_prompt_with_ollama(args.prompt)
    capabilities = get_provider_capabilities()
    language = str(cfg.get("language") or "en").lower()
    speech_lang_cfg = str(cfg.get("speechLanguage") or "auto").strip().lower()
    # Content instructions from Nani's chat director (what to trim / include / remove), used by every AI stage
    editor_notes = re.sub(r"\s+", " ", str(cfg.get("editorNotes") or "")).strip()[:600]
    _mi = cfg.get("mustInclude")
    must_include = [str(x).strip()[:80] for x in (_mi if isinstance(_mi, list) else ([_mi] if _mi else [])) if str(x).strip()][:6]
    main_voice_only = str(cfg.get("onlyMainVoice", True)).lower() not in ("false", "0", "off", "no")
    try:
        max_shot = max(5.0, min(15.0, float(cfg.get("maxShotSec") or 9.0)))
    except Exception:
        max_shot = 9.0
    notes_all = (editor_notes + (" Must include: " + "; ".join(must_include) + "." if must_include else "")).strip()
    edit_mode = str(cfg.get("editMode") or "full_story").strip().lower()
    if edit_mode not in ("quick_reel", "full_story", "chaptered_long"):
        edit_mode = "full_story"
    clip_dur_pref = float(cfg.get("clipDuration") or style.get("clipDuration") or 3.0)
    speed_pref = max(0.80, min(1.30, float(cfg.get("speed") or 1.0)))
    show_step_badges = bool(cfg.get("showStepBadges", True))
    show_outro = bool(cfg.get("showOutro", True))
    smart_sequence = bool(cfg.get("smartSequence", True))
    captions_enabled = args.captions.lower() == "true"
    try:
        raw_caps = base64.b64decode(args.custom_captions_b64).decode("utf-8") if args.custom_captions_b64 else "[]"
        custom_caps = json.loads(raw_caps)
    except Exception:
        custom_caps = []

    ffmpeg = get_ffmpeg()
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    fmt = args.format.upper()
    if fmt == "HORIZONTAL_16_9":
        w, h, is_vertical = 1280, 720, False
    elif fmt == "SQUARE_1_1":
        w, h, is_vertical = 1080, 1080, False
    else:
        w, h, is_vertical = 720, 1280, True

    beat_sec0 = 60.0 / 100.0
    beat_clip_dur = max(2.0, min(4.5, round(clip_dur_pref / beat_sec0) * beat_sec0))

    import shutil
    try:
        d_free = shutil.disk_usage("D:\\").free
    except Exception:
        d_free = 0

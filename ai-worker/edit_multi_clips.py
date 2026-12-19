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
    tmp_root = r"D:\nani_tmp" if d_free > 1_000_000_000 else tempfile.gettempdir()
    os.makedirs(tmp_root, exist_ok=True)

    understanding = None
    with tempfile.TemporaryDirectory(dir=tmp_root) as tmpdir:
        candidates = []
        reel_meta = {"finish": None, "template": None, "blueprintActions": [], "copy": {}}
        used_auto_editor = used_scenedetect = False
        transcripts_collected = []
        story_verif = None
        all_must_cover = []
        valid_clips = [p for p in args.clips if os.path.exists(p)]
        single_clip_mode = len(valid_clips) == 1
        total_raw_input_dur = 0.0
        target_dur_override = cfg.get("targetDurationSec")
        try:
            target_dur_override = float(target_dur_override) if target_dur_override else None
        except Exception:
            target_dur_override = None

        # STEP 0A: transcribe EVERY clip first, in the language actually spoken (cached)
        pre = {}
        for idx, orig_clip_path in enumerate(valid_clips):
            dur, has_audio, vw, vh = probe_video(ffmpeg, orig_clip_path)
            clip_path, trimmed_by_ae = maybe_auto_editor_trim(orig_clip_path, has_audio, dur, tmpdir, idx)
            if trimmed_by_ae:
                used_auto_editor = True
                dur, has_audio, vw, vh = probe_video(ffmpeg, clip_path)
            clip_tmp = os.path.join(tmpdir, f"tr_{idx}")
            os.makedirs(clip_tmp, exist_ok=True)
            det = detect_clip_language(ffmpeg, clip_path, dur, has_audio, clip_tmp) if speech_lang_cfg in ("", "auto") else None
            pre[idx] = {"clip_path": clip_path, "dur": dur, "has_audio": has_audio, "vw": vw, "vh": vh, "clip_tmp": clip_tmp, "det": det}
        # one cook, one language: a clip whose probe says something unsupported (Whisper sometimes hears Hindi as
        # Chinese / Welsh on noisy audio) takes the language most clips were detected in
        votes = [p["det"]["language"] for p in pre.values() if p.get("det") and p["det"].get("language") in ("en", "hi", "mr")]
        majority = max(set(votes), key=lambda v: votes.count(v) + (0.5 if v != "en" else 0)) if votes else "en"
        for idx, p in pre.items():
            det = p.get("det")
            if det and det.get("language") not in ("en", "hi", "mr", "none"):
                det = dict(det, language=majority, corrected=f"probe heard '{det.get('detected') or det.get('language')}', using project language")
            t0 = time.time()
            p["info"] = transcribe_clip(ffmpeg, p["clip_path"], p["dur"], p["has_audio"], p["clip_tmp"], speech_lang_cfg, language, detected=det)
            timings[f"transcribe_{idx}"] = round(time.time() - t0, 1)

        # STEP 0B: the project as a whole - ONE dish for all clips; mic-test / setup takes are skipped
        project = {"dish": "", "background": "", "skip": {}, "source": "single clip"}
        if len(valid_clips) > 1:
            t0 = time.time()
            pc = []
            for idx, p in pre.items():
                sheet = None
                try:
                    sheet = _frame_sheet(p["clip_path"], [round(p["dur"] * (k + 0.5) / 4, 2) for k in range(4)], cols=4, tile_w=200)
                except Exception:  # noqa: BLE001
                    sheet = None
                txt = " ".join(f"[{float(s['start']):.0f}s] {s['text']}" for s in (p["info"].get("segments") or []))
                pc.append({"i": idx, "name": os.path.basename(valid_clips[idx]), "dur": p["dur"], "text": txt,
                           "hasSpeech": bool(p["info"].get("hasSpeech")), "sheet": sheet})
            try:
                project = plan_project(pc, "" if _is_default_title(args.title) else args.title, _call_story_llm_json, notes=notes_all)
            except Exception as _pe:  # noqa: BLE001
                project = {"dish": "", "background": "", "skip": {}, "source": f"error: {str(_pe)[:80]}"}
            timings["project_plan"] = round(time.time() - t0, 1)
        if project.get("dish") and _is_default_title(args.title):
            args.title = project["dish"]
        dish_hint = project.get("dish") or ("" if _is_default_title(args.title) else args.title)

        # STEP 0C: speech focus - lines that are not the main cook (camera person, background voices, mic tests,
        # transcription noise) are taken out of the transcript, so they are never chosen or captioned, and muted in the cut.
        bg_ranges, speech_focus, caption_hidden = {}, [], {}
        project_pitch = None  # the cook's pitch from the longest take, reused for short clips
        for idx, p in sorted(pre.items(), key=lambda kv: -kv[1]["dur"]):
            if idx in project["skip"] or not p["info"].get("hasSpeech") or not p["info"].get("segments"):
                continue
            if str(cfg.get("keepAllVoices", False)).lower() in ("true", "1", "on"):
                continue
            t0 = time.time()
            try:
                bg = mark_background_speech(ffmpeg, p["clip_path"], p["info"]["segments"], dish_hint, _call_story_llm_json,
                                            main_voice_only=main_voice_only, notes=notes_all,
                                            ref_pitch=project_pitch if p["dur"] < 60.0 else None)
                if project_pitch is None and p["dur"] >= 60.0 and bg.get("mainPitchHz"):
                    project_pitch = float(bg["mainPitchHz"])
            except Exception as _be:  # noqa: BLE001
                speech_focus.append({"clipName": os.path.basename(valid_clips[idx]), "error": str(_be)[:120]})
                continue
            kept = [dict(sg, words=[dict(w) for w in (sg.get("words") or [])]) for sg in bg["keep"]]
            try:  # fix clearly misheard caption words with the cooking context (word for word: timings stay exact)
                pf = proofread_segments(kept, dish_hint, _call_story_llm_json, notes_all)
            except Exception as _pfe:  # noqa: BLE001
                pf = {"error": str(_pfe)[:100]}
            caption_hidden[p["clip_path"]] = [(a, b) for a, b, _t in (pf.get("unclearRanges") or [])]
            p["info"] = dict(p["info"], segments=kept, words=[w for s in kept for w in (s.get("words") or [])],
                             fullText=" ".join(s["text"] for s in kept).strip(), hasSpeech=bool(kept))
            bg_ranges[p["clip_path"]] = bg["muteRanges"]
            speech_focus.append({"clipName": os.path.basename(valid_clips[idx]), "keptLines": len(kept), "droppedLines": len(bg["dropped"]),
                                 "refDb": bg["refDb"], "mainPitchHz": bg.get("mainPitchHz"), "pitchFrom": bg.get("pitchFrom"), "llmUsed": bg["llmUsed"],
                                 "proofread": pf, "dropped": bg["dropped"][:40]})
            timings[f"speech_focus_{idx}"] = round(time.time() - t0, 1)

        kept_idx = [i for i in range(len(valid_clips)) if i not in project["skip"]] or list(range(len(valid_clips)))
        if project.get("order"):  # the order things happened in the kitchen, not the file-name order
            pos_of = {k: n for n, k in enumerate(project["order"])}
            kept_idx.sort(key=lambda i: pos_of.get(i, 999 + i))
        # the closing talk is a SHORT clip (taste, winter / wedding talk); a long take that ends with that talk is a
        # cooking take: its ending is found by the showcase / finish finder, its cooking keeps its step titles
        closing_set = {i for i in (set(project.get("closing") or []) & set(kept_idx)) if pre[i]["dur"] < 90.0}
        import story_director as _sd
        _sd.EDITOR_NOTES = notes_all
        missing_steps_log = []
        single_clip_mode = len(kept_idx) == 1
        langs = [pre[i]["info"].get("speechLanguage", {}).get("language") for i in kept_idx if pre[i]["info"].get("hasSpeech")]
        speech_lang_used = max(set(langs), key=langs.count) if langs else "en"
        # Multi-clip: the finished dish / showcase lives in the LAST substantial take, so the blueprint runs there.
        long_spoken = [i for i in kept_idx if pre[i]["dur"] >= 60.0 and pre[i]["info"].get("hasSpeech") and i not in closing_set]
        blueprint_idx = long_spoken[-1] if (long_spoken and not single_clip_mode) else None

        for idx in kept_idx:
            orig_clip_path = valid_clips[idx]
            p = pre[idx]
            clip_path, dur, has_audio, vw, vh, clip_tmp = p["clip_path"], p["dur"], p["has_audio"], p["vw"], p["vh"], p["clip_tmp"]
            transcript_info = p["info"]
            total_raw_input_dur += dur
            if transcript_info.get("hasSpeech"):
                transcripts_collected.append({
                    "clipName": os.path.basename(orig_clip_path),
                    "engine": transcript_info.get("engine", "") + (" (cached)" if transcript_info.get("cached") else ""),
                    "speechLanguage": transcript_info.get("speechLanguage"),
                    "fullText": transcript_info["fullText"][:6000],
                    "segments": transcript_info["segments"][:400],
                })

            # STEP 1B: whole-video understanding -> recipes, chosen recipe window, reference, vibe
            und = None
            if transcript_info.get("hasSpeech") and transcript_info.get("segments") and (single_clip_mode or dur >= 60.0):
                t0 = time.time()
                und = understand_video(transcript_info["segments"], dur, cfg, args.title, fmt, args.prompt)
                timings[f"understand_{idx}"] = round(time.time() - t0, 1)
                if understanding is None:
                    understanding = und
            profile = (und or {}).get("profile") or {}
            win_st = float(profile.get("windowStart", 0.0) or 0.0)
            win_en = float(profile.get("windowEnd", dur) or dur)

            # STEP 1B+: the dish's story often continues past the talk-based window (silent finishing,
            # plating, tasting). Find the finishing steps and the best finished-dish shot.
            finish = None
            if profile and und:
                t0 = time.time()
                nxt = None
                sel = (und.get("selectedRecipe") or {})
                for r in und.get("recipesFound") or []:
                    if sel and r.get("index") == (sel.get("index", -1) + 1):
                        nxt = float(r.get("startSec") or dur)
                try:
                    finish = find_finish_and_showcase(clip_path, dur, transcript_info["segments"], profile, _call_story_llm_json, search_end=nxt)
                except Exception as _fe:  # noqa: BLE001
                    finish = {"error": str(_fe)[:160]}
                if finish and finish.get("showcase"):
                    try:
                        for _try in range(2):  # Gemini can time out under load: one retry
                            ref_sc = refine_showcase(clip_path, finish["showcase"], profile.get("dishName") or args.title, dur, _call_story_llm_json)
                            if ref_sc.get("refined"):
                                break
                        finish["showcase"] = ref_sc
                    except Exception:
                        pass
                timings[f"finish_finder_{idx}"] = round(time.time() - t0, 1)
                if finish and finish.get("recipeEndSec"):
                    win_en = max(win_en, float(finish["recipeEndSec"]))
                if reel_meta.get("finish") is None:
                    reel_meta["finish"] = finish

            scenes = detect_clean_scenes(clip_path, dur) if (win_en - win_st) <= 180.0 else []
            if len(scenes) > 1 or dur >= 5.5:
                used_scenedetect = True
            min_start = max(win_st, detect_non_silent_start(ffmpeg, clip_path, has_audio, dur) if win_st <= 0.0 else win_st)
            span = win_en - win_st
            if single_clip_mode:
                n_buckets = 1 if span <= 5.5 else 3 if span <= 12 else 5 if span <= 28 else 7 if span <= 75 else (7 if edit_mode == "quick_reel" else (14 if edit_mode == "chaptered_long" else 11))
            else:
                n_buckets = 2 if (dur >= 15.0 and len(valid_clips) <= 3) else 1
            raw_take_len = min(dur, beat_clip_dur * speed_pref)
            windows = extract_timeline_windows(ffmpeg, clip_path, win_en, min_start, raw_take_len, scenes=scenes or None, num_buckets=n_buckets)
            mid_times = [(w_i["startSec"] + w_i["endSec"]) / 2.0 for w_i in windows]
            visual_telemetry = inspect_visual_semantics_cv2(ffmpeg, clip_path, mid_times)

            # STEP 1C: story director restricted to the chosen recipe + critic loop
            ai_clips = []
            if transcript_info.get("hasSpeech") and transcript_info.get("segments"):
                t0 = time.time()
                story_res = build_and_verify_story_cut(
                    ffmpeg=ffmpeg, clip_path=clip_path, clip_name=os.path.basename(orig_clip_path), duration=dur,
                    raw_segments=transcript_info["segments"], candidate_windows=windows, visual_telemetry=visual_telemetry,
                    title=args.title, tmpdir=clip_tmp, edit_mode=edit_mode,
                    recipe_context=profile or None, focus_paragraphs=(und or {}).get("_focusParagraphs") or None,
                )
                timings[f"story_{idx}"] = round(time.time() - t0, 1)
                if story_res and story_res.get("clips"):
                    ai_clips = story_res["clips"]
                    story_verif = story_res.get("storyVerification")
                    for _st in (story_verif or {}).get("mustCoverSteps") or []:
                        if str(_st).strip().lower() not in {x.lower() for x in all_must_cover}:
                            all_must_cover.append(str(_st).strip())
            if not ai_clips:
                ai_clips = understand_transcript_and_clip_moments(
                    clip_name=os.path.basename(orig_clip_path), duration=dur, transcript_info=transcript_info,
                    candidate_windows=windows, visual_telemetry=visual_telemetry, title=args.title, ffmpeg=ffmpeg,
                    clip_path=clip_path, edit_mode=edit_mode,
                )
            if ai_clips and profile and und and reel_meta["template"] is None and (blueprint_idx is None or idx == blueprint_idx):
                vibe0 = und.get("vibe") or {}
                tpl_key = choose_template(vibe0, f"{os.path.basename(orig_clip_path)}|{round(dur)}", cfg)
                # (the "fun moment" finder of the retired catchy style is no longer used: no inserted jokes)
                ai_clips, bp_actions = enforce_blueprint(ai_clips, finish if (finish and not finish.get("error")) else None,
                                                         tpl_key, transcript_info["segments"], dur)
                copy_res = factcheck_and_write_hook(ai_clips, dish_hint or profile.get("dishName") or args.title, tpl_key, vibe0,
                                                    _call_story_llm_json, language)
                if not REEL_TEMPLATES[tpl_key]["headline"]:
                    copy_res["headline"] = ""
                reel_meta.update({"template": tpl_key, "blueprintActions": bp_actions, "copy": copy_res})
            chosen_windows = ai_clips if (transcript_info.get("hasSpeech") and ai_clips) else [
                {
                    "startSec": windows[w_i]["startSec"], "endSec": windows[w_i]["endSec"],
                    "caption": ai_clips[w_i]["caption"] if (ai_clips and w_i < len(ai_clips)) else windows[w_i]["visualCue"],
                    "fromTranscript": False, "stage": windows[w_i]["stage"], "motionScore": windows[w_i]["motionScore"],
                }
                for w_i in range(len(windows))
            ]

            # The closing talk (taste, winter, weddings...) is kept whole: every line the cook says in it, nothing chosen out
            kept_segs = transcript_info.get("segments") or []
            if idx in closing_set and kept_segs:
                c_a = max(0.0, float(kept_segs[0]["start"]) - 0.3)
                c_b = min(dur, float(kept_segs[-1]["end"]) + 0.8)
                if c_b - c_a >= 2.0:
                    ws_c = words_in_range(kept_segs, c_a, c_b)
                    chosen_windows = [{
                        "startSec": round(c_a, 2), "endSec": round(c_b, 2), "stepTitle": "", "caption": "",
                        "fromTranscript": True, "wordTimings": ws_c, "spokenText": " ".join(w["word"] for w in ws_c),
                        "stage": "REACTION_REVEAL", "beat": "OUTRO", "motionScore": 0.6, "excitementScore": 0.9,
                        "roiX": 0.5, "addedBy": "closing_talk"}]

            # Steps that are clearly visible but were never picked (e.g. grinding in the mixer): look at the unused footage
            if dur >= 20.0 and idx not in closing_set and str(cfg.get("findMissingSteps", True)).lower() not in ("false", "0", "off"):
                t0 = time.time()
                try:
                    miss = find_missing_visual_steps(
                        clip_path, dur, [(float(w["startSec"]), float(w["endSec"])) for w in chosen_windows],
                        [str(w.get("stepTitle") or w.get("caption") or "") for w in chosen_windows], dish_hint or args.title,
                        _call_story_llm_json, 0.0, dur, notes_all, must_include)
                except Exception as _me:  # noqa: BLE001
                    miss = []
                for m in miss:
                    ws_m = words_in_range(transcript_info.get("segments") or [], m["startSec"], m["endSec"])
                    chosen_windows.append({
                        "startSec": m["startSec"], "endSec": m["endSec"], "stepTitle": m["title"], "caption": m["title"],
                        "fromTranscript": bool(ws_m), "wordTimings": ws_m, "spokenText": " ".join(w["word"] for w in ws_m),
                        "stage": "RECIPE_STEP", "beat": "STEP", "isSilentVisual": not ws_m, "motionScore": 0.8,
                        "excitementScore": 0.6, "roiX": 0.5, "addedBy": "visual_step_finder"})
                if miss:
                    head = [w for w in chosen_windows if w.get("beat") == "HOOK"]
                    tail = [w for w in chosen_windows if w.get("beat") in ("SHOWCASE",)]
                    mid = sorted([w for w in chosen_windows if w.get("beat") not in ("HOOK", "SHOWCASE")], key=lambda w: float(w["startSec"]))
                    chosen_windows = head + mid + tail
                missing_steps_log.append({"clipName": os.path.basename(orig_clip_path), "added": miss, "sec": round(time.time() - t0, 1)})

            for w_idx, win in enumerate(chosen_windows):
                start_t = float(win["startSec"])
                end_t = float(win["endSec"])
                floor_len = 2.8 if (dur - start_t) >= 2.8 else 1.8  # every shot stays long enough to be understood
                actual_raw_dur = round(max(floor_len, min(dur - start_t, end_t - start_t)), 2)
                out_seg_dur = round(max(1.8, actual_raw_dur * float(win.get("slowFactor", 1.0) or 1.0) / speed_pref), 2)
                custom_override = custom_caps[idx].strip() if (idx < len(custom_caps) and str(custom_caps[idx]).strip() and len(chosen_windows) == 1) else None
                sound_cue, sound_rms = analyze_audio_sound(ffmpeg, clip_path, start_t, actual_raw_dur) if has_audio else (None, 0.0)
                step_title = custom_override or win.get("stepTitle") or win.get("caption")
                if win.get("beat") == "HOOK":
                    step_title = ""
                else:
                    if not step_title and not win.get("fromTranscript"):
                        step_title = try_vision_caption(ffmpeg, clip_path, start_t + actual_raw_dur / 2.0)
                    step_title = step_title or sound_cue or f"Step {len(candidates) + 1}"
                words = []
                for wt in (win.get("wordTimings") or []):
                    ws = wt.get("start", start_t + float(wt.get("relStart", 0.0)))
                    we = wt.get("end", start_t + float(wt.get("relEnd", 0.2)))
                    words.append({"word": wt["word"], "start": float(ws), "end": float(we)})
                candidates.append({
                    "origIndex": idx, "clipPath": clip_path, "clipName": os.path.basename(orig_clip_path), "clipTotalDur": dur,
                    "stage": win.get("stage") or ("RECIPE_STEP" if win.get("fromTranscript") else f"Stage {w_idx + 1}"),
                    "hasAudio": has_audio, "soundRms": sound_rms, "vw": vw, "vh": vh,
                    "startSec": start_t, "endSec": round(start_t + actual_raw_dur, 2), "actualRawDur": actual_raw_dur, "outSegDur": out_seg_dur,
                    "motionScore": float(win.get("motionScore", 0.90)),
                    "soundDetected": sound_cue or ("Spoken narration" if win.get("fromTranscript") else ("Silent clip" if not has_audio else "Ambient audio")),
                    "scenes": scenes, "beatAligned": True, "caption": step_title, "stepTitle": step_title,
                    "spokenText": win.get("spokenText", ""), "words": words,
                    "excitementScore": float(win.get("excitementScore", 0.55)), "fromTranscript": bool(win.get("fromTranscript")),
                    "isSilentVisual": bool(win.get("isSilentVisual", False)), "roiX": float(win.get("roiX", 0.50)),
                    "brollStartSec": win.get("brollStartSec"), "brollDurSec": win.get("brollDurSec"),
                    "narrativeRole": win.get("narrativeRole", ""),
                    "beat": win.get("beat", ""), "muteVoice": bool(win.get("muteVoice", False)),
                    "slowFactor": float(win.get("slowFactor", 1.0) or 1.0),
                    "addedBy": win.get("addedBy", ""),
                })

        if not candidates:
            raise RuntimeError("No valid input clips found")

        # Plain single-flow story (default): no hook beats. The first clip introduces the dish, the rest are steps in
        # recording order, the finished dish closes the video.
        tpl_used = reel_meta.get("template") or "recipe_story"
        if not REEL_TEMPLATES.get(tpl_used, {}).get("teaser"):
            for k_c, c in enumerate(candidates):
                if c.get("beat") in ("SHOWCASE", "TASTE"):
                    continue
                if "HOOK" in str(c.get("stage", "")).upper() or c.get("beat") == "HOOK":
                    c["stage"] = "INTRO" if k_c == 0 else "RECIPE_STEP"
                    c["beat"] = "INTRO" if k_c == 0 else "STEP"
                elif c.get("beat") == "INTRO" and k_c > 0:
                    c["beat"] = "STEP"
                elif "FUNNY" in str(c.get("stage", "")).upper() or "JOKE" in str(c.get("stage", "")).upper():
                    c["stage"], c["beat"] = "RECIPE_STEP", "STEP"
            if candidates[0].get("beat") not in ("SHOWCASE", "TASTE"):
                candidates[0]["beat"] = "INTRO"
            # the cook's closing talk about the finished dish (taste, weddings, winter) plays after the showcase
            for c in candidates:
                if c.get("origIndex") in closing_set and c.get("beat") not in ("SHOWCASE",):
                    c["beat"], c["stepTitle"] = "OUTRO", ""
            # the finished dish closes the cooking story; the closing talk (if any) follows it
            candidates = ([c for c in candidates if c.get("beat") not in ("SHOWCASE", "OUTRO")]
                          + [c for c in candidates if c.get("beat") == "SHOWCASE"] + [c for c in candidates if c.get("beat") == "OUTRO"])

        # Pacing: jump-cut dead air (>1 s pauses) inside spoken clips
        if bool(cfg.get("jumpCuts", True)):
            _before = len(candidates)
            candidates = [p for c in candidates for p in split_dead_air(c, speed_pref, min_gap=1.6, keep=0.4)]
            timings["jumpCutsAdded"] = len(candidates) - _before
        # Long shots of one repeated action are condensed: silent stretches are cut, every spoken word and the start of
        # each technique stay (no shot runs much longer than max_shot unless the cook is talking all through it)
        _before = len(candidates)
        candidates = [p for c in candidates for p in condense_long_shot(c, speed_pref, max_shot)]
        timings["condensedPieces"] = len(candidates) - _before
        # the same moment must not play twice (a finder window over a shot that is already in the cut)
        deduped = []
        for c in candidates:
            a, b = float(c["startSec"]), float(c["endSec"])
            dup = None
            for d in deduped:
                if d["clipPath"] == c["clipPath"]:
                    ov = min(b, float(d["endSec"])) - max(a, float(d["startSec"]))
                    if ov > 0.6 * min(b - a, float(d["endSec"]) - float(d["startSec"])):
                        dup = d
                        break
            if dup is None:
                deduped.append(c)
            elif c.get("beat") in ("SHOWCASE", "OUTRO") and dup.get("beat") not in ("SHOWCASE", "OUTRO"):
                deduped[deduped.index(dup)] = c  # keep the showcase / closing copy, it carries the ending
        timings["duplicatesRemoved"] = len(candidates) - len(deduped)
        candidates = deduped

        # STAGE 1D: style plan from vibe + explicit user choices
        vibe = (understanding or {}).get("vibe")
        style_plan = build_style_plan(vibe, cfg, fmt, language)
        look = style_plan["colorLookParams"]
        dish = project.get("dish") or ((understanding or {}).get("profile") or {}).get("dishName") or ""
        display_title = dish if (_is_default_title(args.title) and dish and dish.lower() != "recipe") else args.title

        # STAGE 2: duration plan (story-verified clips are kept whole; drop rather than truncate when too long)
        xfade_nominal = 0.30
        if story_verif:
            est_total = round(max(10.0, sum(c["outSegDur"] for c in candidates)), 1)
            dur_decision = {"selectedIndices": list(range(len(candidates))), "recommendedTotalSec": est_total,
                            "durationReason": f"Story critic kept all {len(candidates)} complete step clips (~{est_total}s)."}
        else:
            dur_decision = decide_target_duration_and_segments(
                candidates=candidates, num_input_clips=len(kept_idx), total_input_dur=total_raw_input_dur, fmt=fmt,
                speed_pref=speed_pref, title=args.title, target_dur_override=target_dur_override, edit_mode=edit_mode,
            )
        analyzed = [candidates[i] for i in dur_decision["selectedIndices"]]
        if story_verif and not target_dur_override:
            is_wide = fmt == "HORIZONTAL_16_9"
            max_cap = (80.0 if is_wide else 70.0) if edit_mode == "quick_reel" else ((260.0 if is_wide else 200.0) if edit_mode == "chaptered_long" else (165.0 if is_wide else 140.0))
            # Too long: drop the least essential clips (never the hook / reveal), never cut words off.
            while sum(c["outSegDur"] for c in analyzed) > max_cap * 1.1 and len(analyzed) > 4:
                droppable = [i for i, c in enumerate(analyzed) if i != 0 and c.get("beat") not in ("HOOK", "INTRO", "SHOWCASE", "TASTE")
                             and c.get("addedBy") not in ("finish_finder", "visual_step_finder", "closing_talk") and c.get("beat") != "OUTRO" and "HOOK" not in c["stage"]]
                if not droppable:
                    break
                worst = min(droppable, key=lambda i: (analyzed[i]["excitementScore"] + (0.3 if analyzed[i]["stage"] == "RECIPE_STEP" else 0.0)))
                analyzed.pop(worst)
        else:
            target_total_sec = dur_decision["recommendedTotalSec"]
            desired_per_seg = (target_total_sec + max(0, len(analyzed) - 1) * xfade_nominal) / float(max(1, len(analyzed)))
            for idx_a, item in enumerate(analyzed):
                if item.get("fromTranscript"):
                    continue  # spoken clips keep their natural length
                next_cap = item["clipTotalDur"]
                if idx_a + 1 < len(analyzed) and analyzed[idx_a + 1]["clipPath"] == item["clipPath"]:
                    next_cap = max(item["startSec"] + 1.8, analyzed[idx_a + 1]["startSec"] - 0.05)
                raw_avail = max(1.8, next_cap - item["startSec"])
                target_raw = min(raw_avail, max(3.0, min(6.0, desired_per_seg)) * speed_pref)
                item["outSegDur"] = round(max(1.8, target_raw / speed_pref), 2)
                item["actualRawDur"] = round(min(raw_avail, item["outSegDur"] * speed_pref), 2)
                item["endSec"] = round(item["startSec"] + item["actualRawDur"], 2)

        allow_reorder = smart_sequence and not single_clip_mode and tpl_used != "recipe_story"
        editing_plan = build_studio_editing_plan(analyzed, {"colorLook": style_plan["colorLook"], "transition": "auto_mix"}, display_title, smart_sequence=allow_reorder)
        editing_plan["recommendedTotalSec"] = dur_decision["recommendedTotalSec"]
        editing_plan["durationReason"] = dur_decision["durationReason"]
        editing_plan["totalRawInputSec"] = round(total_raw_input_dur, 2)
        ordered_items = [analyzed[i] for i in editing_plan["orderedIndices"]]
        # Final step titles from one frame per shot + what is said, true to THIS dish (silent shots used to get
        # generic vision guesses like "Frying meat in pan")
        t0 = time.time()
        try:
            retitle_report = retitle_shots(ordered_items, dish or display_title, _call_story_llm_json)
        except Exception as _rt:  # noqa: BLE001
            retitle_report = {"error": str(_rt)[:120]}
        timings["retitle"] = round(time.time() - t0, 1)
        # captions: a line nobody can understand (garbled recognition) and script the reader cannot read (a Devanagari
        # line left in Roman captions) are not shown - the cook's audio stays
        roman_caps = str(language).lower() != "hi"
        hidden_words = 0
        for it in ordered_items:
            rng = caption_hidden.get(it.get("clipPath")) or []
            keep_w = []
            for cw in it.get("words") or []:  # (not "w": w / h are the frame size further down)
                ws_, we_ = float(cw.get("start", 0.0)), float(cw.get("end", 0.0))
                mid = (ws_ + we_) / 2.0
                if any(ra - 0.05 <= mid <= rb + 0.05 for ra, rb in rng) or (roman_caps and re.search(r"[\u0900-\u097F]", str(cw.get("word", "")))):
                    hidden_words += 1
                    continue
                keep_w.append(cw)
            it["words"] = keep_w
        timings["captionWordsHidden"] = hidden_words
        sections = []
        for pos, it in enumerate(ordered_items):
            sec = stage_to_section(it["stage"])
            if pos == 0 and sec == "PROCESS" and it.get("beat") == "HOOK":
                sec = "HOOK"
            sections.append(sec)
        planned_transitions = plan_transitions(sections, style_plan)
        for i_t in range(1, len(ordered_items)):
            if ordered_items[i_t].get("jumpCut"):
                planned_transitions[i_t - 1] = "cut"
        editing_plan["transitions"] = planned_transitions
        editing_plan["sections"] = sections

        # STAGE 3: render each segment (ROI-tracked motion crop, colour grade, subtle VFX)
        t0 = time.time()
        prepared, ai_segments = [], []
        sw, sh = (int(w * 1.08) // 2) * 2, (int(h * 1.08) // 2) * 2
        vfx_chain = ""
        if style_plan["vfxLevel"] != "none":
            vfx_chain += ",vignette=angle=0.42"
        if style_plan["colorLook"] in ("vintage_film", "cinematic", "moody_dark") and style_plan["vfxLevel"] != "none":
            vfx_chain += ",noise=alls=5:allf=t"
        for pos, item in enumerate(ordered_items):
            clip_path = item["clipPath"]
            start_t, actual_raw_dur, out_seg_dur = item["startSec"], item["actualRawDur"], item["outSegDur"]
            has_audio, vw, vh = item["hasAudio"], item["vw"], item["vh"]
            ai_segments.append({
                "clipName": item["clipName"], "role": editing_plan["sequence"][pos]["role"] if pos < len(editing_plan["sequence"]) else f"Step {pos+1}",
                "startSec": start_t, "endSec": item["endSec"], "motionScore": item["motionScore"], "soundDetected": item["soundDetected"],
                "beatAligned": True, "caption": item["stepTitle"], "section": sections[pos],
                "transitionIn": planned_transitions[pos - 1] if pos > 0 else None,
            })
            out_seg = os.path.join(tmpdir, f"seg_{pos}.mp4")
            clip_is_portrait = vh > vw
            pts_factor = round(float(item.get("slowFactor", 1.0) or 1.0) / speed_pref, 4)
            eq_filter = (f"eq=contrast={look['contrast']}:saturation={look['saturation']}:brightness={look['brightness']}{look['extra']}"
                         f"{vfx_chain},setpts={pts_factor}*(PTS-STARTPTS)")
            roi_x = max(0.18, min(0.82, float(item.get("roiX", 0.50))))
            if pos == 0:
                motion_crop = f"crop={w}:{h}:x='(iw-ow)*({roi_x:.3f}+0.05*sin(t*0.9))':y='(ih-oh)/2*(1-0.45*cos(t*0.8))'"
            elif pos % 2 == 1:
                motion_crop = f"crop={w}:{h}:x='(iw-ow)*({roi_x:.3f}-0.05*sin(t*0.8))':y='(ih-oh)/2*(1+0.40*sin(t*0.7))'"
            else:
                motion_crop = f"crop={w}:{h}:x='(iw-ow)*({roi_x:.3f}+0.05*cos(t*0.75))':y='(ih-oh)/2*(1-0.40*sin(t*0.65))'"
            beat = item.get("beat", "")
            same_orient = fmt == "SQUARE_1_1" or (is_vertical == clip_is_portrait)
            if same_orient and beat in ("HOOK", "SHOWCASE"):
                # Slow cinematic push-in on the hero shot (zoompan on a 2x canvas = no jitter)
                n_fr = max(30, int(out_seg_dur * 30))
                z_end = 1.10 if beat == "HOOK" else 1.07
                vf_base = (f"[0:v]fps=30,scale={2 * w}:{2 * h}:force_original_aspect_ratio=increase:flags=bicubic,crop={2 * w}:{2 * h},"
                           f"zoompan=z='1+{z_end - 1:.3f}*on/{n_fr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={w}x{h}:fps=30,"
                           f"setsar=1,{eq_filter},fps=30,settb=1/30")
            elif same_orient:
                # Punch-in 'second angle' on alternate step clips (pattern interrupt without a transition)
                punch = beat == "STEP" and pos % 2 == 0 and style_plan["vfxLevel"] != "none"
                psw, psh = ((int(w * 1.20) // 2) * 2, (int(h * 1.20) // 2) * 2) if punch else (sw, sh)
                vf_base = f"[0:v]scale={psw}:{psh}:force_original_aspect_ratio=increase:flags=lanczos,{motion_crop},setsar=1,{eq_filter},fps=30,settb=1/30"
            else:
                vf_base = (
                    f"[0:v]split=2[bg][fg];"
                    f"[bg]scale={w}:{h}:force_original_aspect_ratio=increase:flags=fast_bilinear,crop={w}:{h},boxblur=20:4[bgb];"
                    f"[fg]scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos[fgs];"
                    f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2,setsar=1,{eq_filter},fps=30,settb=1/30"
                )
            atempo = f"atempo={speed_pref:.3f}," if abs(speed_pref - 1.0) > 0.02 else ""
            # background voices inside this shot are muted; a light denoise keeps hiss / fan hum down
            mutes = mute_ranges_for(bg_ranges.get(clip_path), float(start_t), float(start_t) + float(actual_raw_dur))
            mute_f = "".join(f"volume=enable='between(t,{a:.2f},{b:.2f})':volume=0," for a, b in mutes[:16])
            item["mutedBackgroundSec"] = round(sum(b - a for a, b in mutes), 2)
            af = f"aresample=44100,{mute_f}highpass=f=70,afftdn=nf=-25,{atempo}dynaudnorm=f=150:g=15,afade=t=in:st=0:d=0.05,afade=t=out:st={max(0.08, out_seg_dur - 0.06)}:d=0.06,apad=whole_dur={out_seg_dur}"
            broll_st, broll_dur = item.get("brollStartSec"), item.get("brollDurSec")
            use_broll = (not item.get("muteVoice") and beat not in ("HOOK", "SHOWCASE") and broll_st is not None and broll_dur is not None and has_audio and out_seg_dur >= 2.8
                         and float(broll_dur) >= 1.5 and float(broll_st) + float(broll_dur) <= float(item["clipTotalDur"]) - 0.2)
            if use_broll:
                br_d = min(float(broll_dur), max(1.5, out_seg_dur - 1.3))
                br_t0 = 0.85
                br_t1 = round(min(out_seg_dur - 0.35, br_t0 + br_d), 2)
                if fmt == "SQUARE_1_1" or (is_vertical == clip_is_portrait):
                    br_chain = f"[1:v]scale={sw}:{sh}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h},setsar=1,{eq_filter},fps=30,setpts=PTS-STARTPTS+{br_t0}/TB[brv];"
                else:
                    br_chain = (f"[1:v]split=2[bbg][bfg];[bbg]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},boxblur=20:4[bbgb];"
                                f"[bfg]scale={w}:{h}:force_original_aspect_ratio=decrease[bfgs];[bbgb][bfgs]overlay=(W-w)/2:(H-h)/2,setsar=1,{eq_filter},fps=30,setpts=PTS-STARTPTS+{br_t0}/TB[brv];")
                vf = f"{vf_base}[basev];{br_chain}[basev][brv]overlay=0:0:enable='between(t,{br_t0},{br_t1})':eof_action=pass[vout]"
                cmd = [ffmpeg, "-nostdin", "-y", "-ss", str(start_t), "-t", str(actual_raw_dur), "-i", clip_path,
                       "-ss", str(round(float(broll_st), 2)), "-t", str(round(br_d, 2)), "-i", clip_path,
                       "-filter_complex", vf, "-map", "[vout]", "-map", "0:a:0", "-af", af]
            elif has_audio and not item.get("muteVoice"):
                cmd = [ffmpeg, "-nostdin", "-y", "-ss", str(start_t), "-t", str(actual_raw_dur), "-i", clip_path,
                       "-filter_complex", f"{vf_base}[vout]", "-map", "[vout]", "-map", "0:a:0", "-af", af]
            else:
                cmd = [ffmpeg, "-nostdin", "-y", "-ss", str(start_t), "-t", str(actual_raw_dur), "-i", clip_path,
                       "-f", "lavfi", "-t", str(out_seg_dur), "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
                       "-filter_complex", f"{vf_base}[vout]", "-map", "[vout]", "-map", "1:a:0"]
            cmd += ["-ac", "2", "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p",
                    "-c:a", "pcm_s16le", "-t", str(out_seg_dur), out_seg.replace(".mp4", ".mov")]
            out_seg = out_seg.replace(".mp4", ".mov")
            subprocess.run(cmd, check=True, capture_output=True)
            dec = subprocess.run([ffmpeg, "-nostdin", "-i", out_seg, "-map", "0:v:0", "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="ignore")
            f_matches = re.findall(r"frame=\s*(\d+)", dec.stderr or "")
            seg_dur = round(int(f_matches[-1]) / 30.0, 4) if f_matches and int(f_matches[-1]) >= 15 else out_seg_dur
            prepared.append({"path": out_seg, "dur": seg_dur, "item": item})
        timings["render_segments"] = round(time.time() - t0, 1)

        # STAGE 4: merge with per-cut transitions. Audio & video are trimmed to IDENTICAL lengths and
        # every transition overlaps both streams by exactly the same amount -> zero A/V drift.
        t0 = time.time()
        merged_raw = os.path.join(tmpdir, "merged_raw.mov")
        timeline_items = []
        sfx_cuts, section_cuts = [], []
        n = len(prepared)
        if n == 1:
            p0 = prepared[0]
            subprocess.run([ffmpeg, "-nostdin", "-y", "-i", p0["path"], "-filter_complex",
                            f"[0:v]trim=duration={p0['dur']},setpts=PTS-STARTPTS[v];[0:a]apad=whole_dur={p0['dur']},atrim=duration={p0['dur']},asetpts=PTS-STARTPTS[a]",
                            "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-c:a", "pcm_s16le", merged_raw],
                           check=True, capture_output=True)
            total_dur = p0["dur"]
            timeline_items.append({"tStart": 0.0, "tEnd": total_dur, "rawStart": p0["item"]["startSec"], "rawDur": p0["item"]["actualRawDur"], "speed": speed_pref, "words": p0["item"]["words"]})
        else:
            inputs, norm, vf_parts, af_parts = [], [], [], []
            for i, p in enumerate(prepared):
                inputs.extend(["-i", p["path"]])
                d = p["dur"]
                norm.append(f"[{i}:v]trim=duration={d},setpts=PTS-STARTPTS,fps=30,settb=1/30[nv{i}]")
                norm.append(f"[{i}:a]aresample=44100,apad=whole_dur={d},atrim=duration={d},asetpts=PTS-STARTPTS[na{i}]")
            min_dur = min(p["dur"] for p in prepared)
            cur_v, cur_a = "[nv0]", "[na0]"
            cum = prepared[0]["dur"]
            timeline_items.append({"tStart": 0.0, "tEnd": cum, "rawStart": prepared[0]["item"]["startSec"], "rawDur": prepared[0]["item"]["actualRawDur"], "speed": speed_pref, "words": prepared[0]["item"]["words"]})
            for i in range(1, n):
                tname = planned_transitions[i - 1] if i - 1 < len(planned_transitions) else "fade"
                if tname not in ALL_TRANSITIONS:
                    tname = "fade"
                d = transition_duration(tname)
                xf_name = "fade" if tname == "cut" else tname
                d = round(max(1.0 / 30.0 if tname == "cut" else 0.12, min(d if tname != "cut" else 1.0 / 30.0, min_dur * 0.35)), 4)
                offset = round(cum - d, 4)
                nv, na = (f"[v{i}]", f"[a{i}]") if i < n - 1 else ("[vfinal]", "[afinal]")
                vf_parts.append(f"{cur_v}[nv{i}]xfade=transition={xf_name}:duration={d}:offset={offset}{nv}")
                af_parts.append(f"{cur_a}[na{i}]acrossfade=d={d}:c1=tri:c2=tri{na}")
                if sections[i] != sections[i - 1]:
                    section_cuts.append(round(offset + d / 2, 3))
                    if tname != "cut" and len(sfx_cuts) < 4:
                        sfx_cuts.append(round(offset + d / 2, 3))
                timeline_items.append({"tStart": offset, "tEnd": offset + prepared[i]["dur"], "rawStart": prepared[i]["item"]["startSec"],
                                       "rawDur": prepared[i]["item"]["actualRawDur"], "speed": speed_pref, "words": prepared[i]["item"]["words"]})
                cur_v, cur_a = nv, na
                cum = round(offset + prepared[i]["dur"], 4)
            total_dur = cum
            proc = subprocess.run([ffmpeg, "-nostdin", "-y", *inputs, "-filter_complex", ";".join(norm + vf_parts + af_parts),
                                   "-map", "[vfinal]", "-map", "[afinal]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "17",
                                   "-pix_fmt", "yuv420p", "-c:a", "pcm_s16le", merged_raw], capture_output=True)
            if proc.returncode != 0:
                raise RuntimeError("Timeline merge failed: " + (proc.stderr or b"").decode("utf-8", "ignore")[-600:])
        timings["merge"] = round(time.time() - t0, 1)

        # STAGE 5: verbatim captions synced to the edited timeline's real speech
        t0 = time.time()
        phrases, caption_report, chips = [], {}, []
        profile = (understanding or {}).get("profile") or {}
        ref = profile.get("reference") or {}
        vocab_list = list(ref.get("ingredients") or [])
        emph = set()
        for v in vocab_list + list(profile.get("signatureElements") or []):
            emph |= {tok for tok in re.findall(r"[\w']+", str(v).lower()) if len(tok) > 3}
        if captions_enabled and any(it["words"] for it in timeline_items):
            # Non-English speech: an English re-transcription of the cut would garble it, so captions use the cleaned
            # (romanized) source words mapped through the edit; onset anchoring still corrects their timing.
            cs = build_synced_captions(ffmpeg, merged_raw, timeline_items, total_dur, tmpdir, language=language,
                                       vertical=is_vertical, emphasis_vocab=emph,
                                       transcribe_fn=_transcribe_with_cloud_whisper if speech_lang_used == "en" else None)
            phrases = cs["phrases"]
            caption_report = cs["report"]
            dbg = os.environ.get("NANI_DEBUG_DIR")
            if dbg:
                import shutil as _sh
                os.makedirs(dbg, exist_ok=True)
                if os.path.exists(os.path.join(tmpdir, "timeline_voice.wav")):
                    _sh.copy(os.path.join(tmpdir, "timeline_voice.wav"), os.path.join(dbg, "timeline_voice.wav"))
                with open(os.path.join(dbg, "timeline_items.json"), "w", encoding="utf-8") as _f:
                    json.dump({"items": timeline_items, "totalDur": total_dur, "emph": sorted(emph)}, _f, ensure_ascii=False)
            for ph in phrases:
                ph["section"] = sections[min(len(sections) - 1, int(ph.get("item", 0)))]
            if style_plan["vfxLevel"] != "none":
                chips = ingredient_chips(phrases, vocab_list)
        timings["captions"] = round(time.time() - t0, 1)

        # Step lower-thirds: labels come from VERIFIED beats only (no invented "taste test")
        steps_ov, last_title, step_no = [], None, 0
        beat_of = lambda it: it.get("beat") or ("STEP" if stage_to_section(it["stage"]) == "PROCESS" else "MOMENT")
        total_steps = len({str(it.get("stepTitle")) for it in ordered_items if beat_of(it) == "STEP"}) or 1
        label_for = {"TIP": "CHEF'S TIP", "TASTE": "TASTE TEST"}
        for i, it in enumerate(ordered_items):
            title_i = str(it.get("stepTitle") or "").strip()
            bt = beat_of(it)
            if not title_i or title_i == last_title or bt in ("HOOK", "SHOWCASE", "MOMENT", "INTRO", "OUTRO"):
                continue
            if len(title_i.split()) > 6 or re.search(r"[.?!,]", title_i):
                continue
            last_title = title_i
            if bt == "STEP":
                step_no += 1
            steps_ov.append({"start": round(timeline_items[i]["tStart"] + 0.15, 3), "end": round(timeline_items[i]["tEnd"], 3), "title": title_i[:42],
                             "stage": it["stage"], "index": step_no or 1, "total": total_steps, "section": sections[i],
                             "label": label_for.get(bt, f"STEP {step_no or 1}")})
        for st_ov in steps_ov:  # the total is the number of numbered steps actually shown (a step can repeat)
            st_ov["total"] = max(1, step_no)

        # Reel graphics plan. Default (recipe_story): dish title with one line of background, step lower-thirds,
        # a result card on the finished dish and a plain end card. Hook headline, CTA, emoji stickers and the old
        # "catchy pack" only appear when explicitly switched on in the config.
        copy_res = reel_meta.get("copy") or {}
        tpl = REEL_TEMPLATES.get(tpl_used, REEL_TEMPLATES["recipe_story"])
        hook_end = timeline_items[0]["tEnd"] if ordered_items and ordered_items[0].get("beat") == "HOOK" else 0.0
        sc_pos = [i for i, it in enumerate(ordered_items) if it.get("beat") == "SHOWCASE"]
        intro_line = (str(cfg.get("introText") or "").strip()[:110] or copy_res.get("intro") or project.get("background") or "").strip()
        stickers_on = str(cfg.get("stickers", False)).lower() in ("true", "on", "1", "yes")
        STICKERS = {"cheese": "🧀", "pepper": "🌶️", "chili": "🌶️", "butter": "🧈", "garlic": "🧄", "egg": "🥚",
                    "lemon": "🍋", "tomato": "🍅", "onion": "🧅", "chocolate": "🍫", "bread": "🍞", "carrot": "🥕", "milk": "🥛"}
        stickers, last_st = [], -99.0
        if stickers_on and style_plan["vfxLevel"] != "none":
            for ph in phrases:
                for wd in ph["words"]:
                    key = re.sub(r"[^a-z]", "", str(wd["word"]).lower())
                    t_w = float(wd["start"])
                    if key in STICKERS and t_w > max(3.0, hook_end + 2.0) and t_w - last_st >= 7.0 and len(stickers) < 4:
                        stickers.append({"t": round(t_w, 2), "emoji": STICKERS[key]})
                        last_st = t_w
        reel_gfx = {
            "headline": copy_res.get("headline", "") if tpl.get("headline") else "",
            "introLine": intro_line,
            "hookEnd": round(hook_end, 3),
            "showcaseStart": round(timeline_items[sc_pos[-1]]["tStart"], 3) if sc_pos else None,
            "cta": (copy_res.get("cta") or tpl.get("cta", "")) if tpl.get("cta") else "",
            "stickers": stickers,
            "flashes": [round(hook_end, 3)] if hook_end > 0 else [],
            "template": tpl_used,
            "catchLevel": "off",
        }
        # Optional livelier pack (only when asked for): ingredient rundown and step numerals - no emojis, no reaction bursts.
        sfx_events = []
        catch_level = str(cfg.get("catchLevel") or "off").strip().lower()
        if catch_level != "off" and total_dur > 8:
            ing_items, seen_i = [], set()
            names = [str(x) for x in (ref.get("ingredients") or [])]
            core = [n for n in names if not re.search(r"\b(water|salt)\b", n.lower())] or names
            for n in core:
                short = " ".join(re.sub(r"\(.*?\)", "", n).replace(",", " ").split()[:2]).strip()
                if not short or short.lower() in seen_i:
                    continue
                seen_i.add(short.lower())
                ing_items.append({"emoji": "", "text": short.title()})
                if len(ing_items) >= 5:
                    break
            title_dur_py = 4.2 if intro_line else 2.6
            ing_at = round(title_dur_py + 0.1, 2)
            ing_end = ing_at + 1.0 + len(ing_items) * 0.2 + 1.2
            show_ing = len(ing_items) >= 3 and ing_at + 3.0 < total_dur * 0.6
            step_nums, marks, n_st = [], [], 0
            for i_it, it_ in enumerate(ordered_items):
                t0_ = timeline_items[i_it]["tStart"]
                if beat_of(it_) == "STEP":
                    n_st += 1
                    marks.append(round(t0_, 2))
                    if t0_ > 1.0 and not (show_ing and ing_at - 0.4 <= t0_ <= ing_end):
                        step_nums.append({"t": round(t0_, 2), "n": n_st})
            if n_st < 3:
                step_nums = []
            reel_gfx.update({"ingredients": ing_items if show_ing else [], "ingredientsAt": ing_at, "stepNums": step_nums,
                             "moments": [], "stepMarks": marks, "catchLevel": catch_level, "tagline": "", "cta2": ""})
        # Nani's chat-director overrides (explicit wording / switches win over the auto-written copy)
        if str(cfg.get("hookHeadline") or "").strip():
            reel_gfx["headline"] = str(cfg["hookHeadline"]).strip()[:60]
        if str(cfg.get("ctaText") or "").strip():
            reel_gfx["cta"] = str(cfg["ctaText"]).strip()[:48]

        # Plan-level verification checklist (non-negotiable beats + must-cover steps)
        try:
            reel_check = verify_reel_plan(ordered_items, timeline_items, total_dur, dish or display_title,
                                          (all_must_cover[:10] if not single_clip_mode else []) or (story_verif or {}).get("mustCoverSteps") or profile.get("mustCoverSteps") or [],
                                          reel_gfx["headline"] or reel_gfx.get("introLine", ""), bool(display_title), llm_fn=_call_story_llm_json)
        except Exception as _rv:  # noqa: BLE001
            reel_check = {"passed": False, "error": str(_rv)[:160], "checks": []}

        # Music bed: per-section moods (at most one change), crossfaded
        t0 = time.time()
        music_sections = [{"mood": style_plan["musicBySection"].get(sections[i], "warm_acoustic"),
                           "start": timeline_items[i]["tStart"], "end": timeline_items[i]["tEnd"]} for i in range(len(timeline_items))]
        music = build_music_bed(music_sections, total_dur, os.path.join(tmpdir, "music_bed.wav"), ffmpeg=ffmpeg)
        timings["music"] = round(time.time() - t0, 1)

        # STAGE 6: compose final (overlay + music + loudness)
        t0 = time.time()
        subtitle = "Nani's Kitchen"
        comp_args = dict(ffmpeg=ffmpeg, merged_raw=merged_raw, out_path=args.output, tmpdir=tmpdir, w=w, h=h, total_dur=total_dur,
                         steps=steps_ov, chips=chips, style_plan=style_plan, title=display_title, subtitle=subtitle,
                         music_path=music.get("path"), sfx_cuts=sfx_cuts, sfx_events=sfx_events, captions_enabled=captions_enabled,
                         show_steps=show_step_badges, show_outro=show_outro, section_cuts=section_cuts, beats=music.get("beats") or [],
                         reel_gfx=reel_gfx)
        comp_info = compose_final(phrases=phrases, tag="v1", **comp_args)
        timings["compose"] = round(time.time() - t0, 1)

        # STAGE 7: final deliverable QA + one automatic fix pass
        t0 = time.time()
        must_cover = (all_must_cover[:10] if not single_clip_mode else []) or (story_verif or {}).get("mustCoverSteps") or profile.get("mustCoverSteps") or []
        qa = run_final_qa(ffmpeg, args.output, total_dur, phrases, tmpdir, transcribe_fn=_transcribe_with_cloud_whisper,
                          llm_fn=_call_story_llm_json, dish=dish or display_title, must_cover=must_cover, fmt=fmt,
                          language=language, deep=not args.no_deep_qa, on_screen=[st["title"] for st in steps_ov],
                          voice_path=merged_raw)
        qa_attempts = [{"attempt": 1, "qaPassed": qa["qaPassed"], "captionSync": qa.get("captionSync", {})}]
        shift = (qa.get("fixes") or {}).get("captionShiftSec")
        if shift and phrases:
            for ph in phrases:
                ph["start"] = round(max(0.0, ph["start"] + shift), 3)
                ph["end"] = round(min(total_dur - 0.05, ph["end"] + shift), 3)
                for wd in ph["words"]:
                    wd["start"] = round(float(wd["start"]) + shift, 3)
                    wd["end"] = round(float(wd["end"]) + shift, 3)
            comp_info = compose_final(phrases=phrases, tag="v2", **comp_args)
            qa2 = run_final_qa(ffmpeg, args.output, total_dur, phrases, tmpdir, transcribe_fn=_transcribe_with_cloud_whisper,
                               llm_fn=_call_story_llm_json, dish=dish or display_title, must_cover=must_cover, fmt=fmt,
                               language=language, deep=False, voice_path=merged_raw)
            for k in ("transcriptReview", "visualReview"):
                if k in qa and k not in qa2:
                    qa2[k] = qa[k]
            qa2["appliedFixes"] = {"captionShiftSec": shift}
            qa = qa2
            qa_attempts.append({"attempt": 2, "qaPassed": qa["qaPassed"], "captionSync": qa.get("captionSync", {})})
        qa["attempts"] = qa_attempts
        # Final structure verification: plan checklist + is the finished dish visible at the end of the render?
        try:
            sv = verify_showcase_visual(args.output, total_dur, dish or display_title, _call_story_llm_json) if not args.no_deep_qa else None
        except Exception:
            sv = None
        if sv is not None:
            reel_check.setdefault("checks", []).append({"name": "Finished dish visible in final frames (vision check)",
                                                         "passed": bool(sv["finishedDishVisible"]), "detail": sv.get("note", "")})
            reel_check["showcaseVision"] = sv
            reel_check["passed"] = all(c["passed"] for c in reel_check["checks"])
        for c in reel_check.get("checks", []):
            qa["checks"].append({"name": "Structure: " + c["name"], "passed": bool(c["passed"])})
        qa["reelStructure"] = reel_check
        cs_final = qa.get("captionSync") or {}
        qa["captionSyncStatus"] = ("verified" if cs_final.get("passed") else "failed") if cs_final.get("checked") else "not verified"
        timings["final_qa"] = round(time.time() - t0, 1)

    legacy_caps = [{"start": p["start"], "end": p["end"], "text": p["text"]} for p in phrases]
    base_qa = run_qa_checks(legacy_caps, total_dur, args.output)
    qa["checks"] = base_qa["checks"][:1] + qa["checks"]
    specs = build_remotion_and_shotstack_specs(legacy_caps, {"captionStyle": style_plan["captionStyle"], "musicTrack": style_plan["musicBySection"].get("PROCESS"), "colorLook": style_plan["colorLook"]}, w, h, total_dur, display_title)
    timings["total"] = round(time.time() - t_start, 1)

    und_summary = None
    if understanding:
        und_summary = {k: v for k, v in understanding.items() if not k.startswith("_")}
    music_summary = sorted({m["mood"] for m in music_sections})
    summary = {
        "projectPlan": {"dish": project.get("dish"), "background": project.get("background"), "source": project.get("source"),
                        "order": [os.path.basename(valid_clips[k]) for k in project.get("order", []) if k < len(valid_clips)],
                        "closing": [os.path.basename(valid_clips[k]) for k in project.get("closing", []) if k < len(valid_clips)],
                        "skippedClips": [{"clip": os.path.basename(valid_clips[k]), "why": v} for k, v in project.get("skip", {}).items()]},
        "editorInstructions": {"editorNotes": editor_notes, "mustInclude": must_include, "onlyMainVoice": main_voice_only, "maxShotSec": max_shot},
        "missingVisualSteps": missing_steps_log,
        "speechFocus": {"speechLanguage": speech_lang_used, "clips": speech_focus,
                        "mutedBackgroundSecInCut": round(sum(float(it.get("mutedBackgroundSec") or 0) for it in ordered_items), 2)},
        "segments": ai_segments,
        "transcripts": transcripts_collected,
        "storyVerification": story_verif,
        "videoUnderstanding": und_summary,
        "stylePlan": {k: v for k, v in style_plan.items() if k not in ("sectionStyles", "colorLookParams")},
        "captionSync": caption_report,
        "reelStructure": {
            "template": reel_meta.get("template"),
            "templateLabel": REEL_TEMPLATES.get(reel_meta.get("template") or "", {}).get("label"),
            "requiredBeats": list(REQUIRED_BEATS),
            "beats": [it.get("beat") for it in ordered_items],
            "headline": reel_gfx.get("headline"), "introLine": reel_gfx.get("introLine"), "cta": reel_gfx.get("cta"),
            "hookFormula": (reel_meta.get("copy") or {}).get("hookFormula"),
            "changedTitles": (reel_meta.get("copy") or {}).get("changedTitles"),
            "shotTitles": retitle_report,
            "blueprintActions": reel_meta.get("blueprintActions"),
            "finishFinder": reel_meta.get("finish"),
            "verification": reel_check,
            "playbook": REEL_PLAYBOOK,
        },
        "captionPhrases": [{"start": p["start"], "end": p["end"], "text": p["text"], "section": p.get("section")} for p in phrases][:300],
        "styleApplied": f"{style_plan['colorLookParams']['label']} | {style_plan['captionTheme'].get('label', style_plan['captionStyle'])} | {', '.join(music_summary)}",
        "editingPlan": editing_plan,
        "qaReport": qa,
        "remotionSpec": specs["remotionSpec"],
        "shotstackTimeline": specs["shotstackTimeline"],
        "activeTools": {
            "pySceneDetect": used_scenedetect,
            "autoEditorSilenceTrim": used_auto_editor,
            "speechTranscription": transcripts_collected[0]["engine"] if transcripts_collected else "cv2_multimodal_visual",
            "llmStudioPlanner": (story_verif or {}).get("plannerSource") or editing_plan["plannerSource"],
            "recipeSegmentation": (understanding or {}).get("segmentationSource"),
            "captionSyncEngine": caption_report.get("source") if caption_report else None,
            "ffmpegMotionAndDucking": True,
            "remotionMotionGraphics": comp_info.get("remotion", False),
            "assCaptionFallback": comp_info.get("assFallback", False),
            "musicEngine": ", ".join(music.get("sources") or []) or "none",
            "whooshTransitionSfx": bool(sfx_cuts and music.get("path")),
        },
        "appliedConfig": {
            "captionStyle": style_plan["captionStyle"],
            "captionAnimation": style_plan["captionAnimation"],
            "captionFont": style_plan["captionTheme"].get("font"),
            "captionColor": cfg.get("captionColor", ""),
            "captionHighlightColor": cfg.get("captionHighlightColor", ""),
            "captionBgColor": cfg.get("captionBgColor", ""),
            "captionFontSize": str(cfg.get("captionFontSize") or "medium"),
            "captionPosition": style_plan["captionPosition"],
            "musicTrack": style_plan["musicBySection"].get("PROCESS"),
            "musicBySection": style_plan["musicBySection"],
            "colorLook": style_plan["colorLook"],
            "transition": style_plan.get("fixedTransition") or "auto",
            "transitionFamily": style_plan["transitionFamily"],
            "vfxLevel": style_plan["vfxLevel"],
            "particles": style_plan["particles"],
            "clipDuration": round(beat_clip_dur, 2),
            "speed": speed_pref,
            "showStepBadges": show_step_badges,
            "showOutro": show_outro,
            "smartSequence": smart_sequence,
            "editMode": edit_mode,
            "format": fmt,
            "addCaptions": captions_enabled,
            "title": display_title,
            "recipeIndex": ((understanding or {}).get("selectedRecipe") or {}).get("index", 0),
        },
        "timings": timings,
        "providers": capabilities,
    }
    # Recipe book: a new dish gets a recipe card written from this video (the backend saves it to the book)
    recipe_out = {"status": "off"}
    if str(cfg.get("autoRecipe", True)).lower() not in ("false", "0", "off"):
        t0 = time.time()
        try:
            rec_dish = project.get("dish") or ((understanding or {}).get("profile") or {}).get("dishName") or (
                "" if _is_default_title(display_title) else display_title)
            found = [str(r.get("dishName")) for r in ((understanding or {}).get("recipesFound") or []) if isinstance(r, dict) and r.get("dishName")]
            recipe_out = draft_recipe_from_video(rec_dish, project.get("background") or "", transcripts_collected,
                                                 [it.get("stepTitle") for it in ordered_items if it.get("beat") not in ("INTRO", "OUTRO")],
                                                 speech_lang_used, args.output, found)
        except Exception as _re:  # noqa: BLE001
            recipe_out = {"status": "error", "error": str(_re)[:160]}
        timings["recipe"] = round(time.time() - t0, 1)
    summary["recipeFromVideo"] = recipe_out
    summary["activeTools"]["remotionRenderSec"] = comp_info.get("remotionRenderSec")
    if comp_info.get("remotionError"):
        summary["activeTools"]["remotionError"] = comp_info["remotionError"][-300:]
    print("AI_SUMMARY:" + json.dumps(summary, ensure_ascii=False, default=str))
    print(f"SUCCESS:{args.output}")


if __name__ == "__main__":
    main()

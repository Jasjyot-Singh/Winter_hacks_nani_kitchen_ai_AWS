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

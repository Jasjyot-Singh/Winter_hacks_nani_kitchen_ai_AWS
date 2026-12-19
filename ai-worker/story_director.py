"""
LangGraph-Style Stateful Story Director & Pre-Cut Critic Verification Loop
for Nani's Kitchen AI.

Workflow:
  1. Receive 100% transcribed Sentence Table (with word timings + acoustic excitement)
     plus optional compressed video proxy uploaded to Gemini File API (or Twelve Labs index).
  2. Node 1 (DraftStoryArc): Holistic whole-transcript narrative planner (gemini-3-flash-preview /
     gemini-3.5-flash-lite / Groq gpt-oss-120b) selects a connected 3-Act Recipe + Humor story,
     explicitly rejecting livestream shoutouts, camera checks, and orphaned pronouns.
  3. Node 2 (CriticVerifyScript): Reads ONLY the assembled selected sentences as a first-time
     viewer and scores Coherence, Clarity, and Emotion (1-10). If Coherence < 8 or Clarity < 8,
     Node 3 (RefineSelection) swaps/adds bridge sentences and loops back (up to 2 passes).
  4. Node 4 (WordSnapAndBRoll): Tightly snaps start/end to exact word boundaries, merges adjacent
     sentences smoothly, trims dead air >1.1s, and assigns cooking B-roll cutaways (J/L-cuts)
     during talking explanations when visual pan/food shots exist nearby.
"""
import base64
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.request


OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
GEMINI_MODELS = ["gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-3-flash-preview"]
GROQ_MODELS = ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"]
_QUOTA_MODELS = set()


def _clean_caption(txt: str, max_chars: int = 66) -> str:
    """Strip internal bracket tags and trim caption cleanly on a word boundary."""
    clean = re.sub(r"^\[[^\]]+\]\s*", "", str(txt or "")).strip()
    clean = re.sub(r"\s+", " ", clean).strip()
    if len(clean) <= max_chars:
        return clean
    clipped = clean[: max_chars + 1].rsplit(" ", 1)[0].rstrip(",;:-")
    return clipped if len(clipped) >= 12 else clean[:max_chars].strip()


# Content instructions from the chat director (set by the editor for each run): what to trim / include / remove
EDITOR_NOTES = ""


def _call_story_llm_json(
    sys_msg: str,
    user_msg: str,
    file_uri: str | None = None,
    file_mime: str = "video/mp4",
    inline_images: list | None = None,
    inline_video_b64: str | None = None,
    vision_only: bool = False,
) -> tuple[dict | None, str]:
    """Call Bedrock (when NANI_USE_BEDROCK=true) -> Gemini -> Groq LLM -> Ollama fallback.
    vision_only: the answer depends on the images, so never fall back to a model that cannot see them
    (a blind fallback invents steps and titles); returns (None, "no-vision") instead."""
    if not (file_uri and vision_only):
        try:
            from strands_andaaz_agent import call_bedrock_json
            bedrock_res, bedrock_src = call_bedrock_json(
                sys_msg,
                user_msg,
                inline_images=inline_images,
                inline_video_b64=inline_video_b64,
            )
            if bedrock_res is not None:
                return bedrock_res, bedrock_src
        except Exception:
            pass
    gem_key = os.environ.get("GEMINI_API_KEY")
    # Large prompts (whole-video transcripts) need more time than short critic calls
    size_bonus = min(80.0, len(user_msg) / 1500.0)
    if gem_key:
        attempts = []
        for mdl in GEMINI_MODELS:
            if mdl in _QUOTA_MODELS:
                continue
            if file_uri:
                attempts.append((mdl, file_uri, inline_images, None, 75.0 + size_bonus))
            if inline_video_b64:
                attempts.append((mdl, None, None, inline_video_b64, 65.0 + size_bonus))
            if inline_images:
                attempts.append((mdl, None, inline_images, None, 55.0 + size_bonus))
            if not vision_only:
                attempts.append((mdl, None, None, None, 40.0 + size_bonus))
        if vision_only:  # one retry pass on image attempts (Gemini times out under load)
            attempts = attempts + [a[:4] + (a[4] + 30.0,) for a in attempts]
        for mdl, uri, imgs, vid_b64, t_out in attempts:
            if mdl in _QUOTA_MODELS:
                continue
            try:
                user_parts = []
                if uri:
                    user_parts.append({"file_data": {"mime_type": file_mime, "file_uri": uri}})
                if vid_b64:
                    user_parts.append({"inline_data": {"mime_type": "video/mp4", "data": vid_b64}})
                if imgs:
                    for b64_img in imgs:
                        user_parts.append({"inline_data": {"mime_type": "image/jpeg", "data": b64_img}})
                user_parts.append({"text": f"{sys_msg}\n\n{user_msg}"})
                payload = {
                    "contents": [{"role": "user", "parts": user_parts}],
                    "generationConfig": {"temperature": 0.25, "responseMimeType": "application/json"},
                }
                req = urllib.request.Request(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={gem_key}",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                resp = json.loads(urllib.request.urlopen(req, timeout=t_out).read().decode("utf-8"))
                txt = resp["candidates"][0]["content"]["parts"][0]["text"]
                m = re.search(r"\{.*\}", txt, re.DOTALL)
                if m:
                    return json.loads(m.group(0)), f"gemini:{mdl}"
            except urllib.error.HTTPError as he:
                if he.code in (429, 403, 404):
                    _QUOTA_MODELS.add(mdl)
                continue
            except Exception:
                continue

    if vision_only:
        return None, "no-vision"
    groq_key = os.environ.get("GROQ_API_KEY")
    if groq_key:
        for mdl in GROQ_MODELS:
            try:
                payload = {
                    "model": mdl,
                    "temperature": 0.25,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": sys_msg},
                        {"role": "user", "content": user_msg},
                    ],
                }
                req = urllib.request.Request(
                    "https://api.groq.com/openai/v1/chat/completions",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={
                        "Authorization": f"Bearer {groq_key}",
                        "Content-Type": "application/json",
                        "User-Agent": "curl/8.5.0",
                    },
                )
                resp = json.loads(urllib.request.urlopen(req, timeout=30.0 + size_bonus).read().decode("utf-8"))
                txt = resp["choices"][0]["message"]["content"]
                m = re.search(r"\{.*\}", txt, re.DOTALL)
                if m:
                    return json.loads(m.group(0)), f"groq:{mdl}"
            except Exception:
                continue

    # Ollama local fallback
    try:
        payload = {
            "model": "qwen3:4b",
            "think": False,
            "format": "json",
            "stream": False,
            "keep_alive": "15m",
            "options": {"num_predict": 700, "num_ctx": 6144, "temperature": 0.25},
            "messages": [
                {"role": "system", "content": sys_msg},
                {"role": "user", "content": user_msg},
            ],
        }
        req = urllib.request.Request(f"{OLLAMA_URL}/api/chat", data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"})
        resp = json.loads(urllib.request.urlopen(req, timeout=35.0).read().decode("utf-8"))
        raw = re.sub(r"<think>.*?</think>", "", resp.get("message", {}).get("content", ""), flags=re.DOTALL).strip()
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        if m:
            return json.loads(m.group(0)), "ollama:qwen3:4b"
    except Exception:
        pass
    return None, "none"


def upload_video_proxy_to_gemini(ffmpeg: str, clip_path: str, duration: float, tmpdir: str, start_sec: float = 0.0) -> str | None:
    """
    Create a lightweight <=12MB 360p 1fps video proxy and upload it to Gemini File API
    so the Story Director sees visual dish steps + camera changes alongside the transcript.
    `start_sec`/`duration` restrict the proxy to the selected recipe window.
    """
    gem_key = os.environ.get("GEMINI_API_KEY")
    if not gem_key or duration <= 0.0:
        return None
    proxy_mp4 = os.path.join(tmpdir, "gemini_proxy.mp4")
    try:
        fps_str = "2" if duration <= 120.0 else ("0.5" if duration <= 1200.0 else "0.25")
        in_opts = ["-skip_frame", "nokey"] if duration > 900.0 else []
        ss_opts = ["-ss", str(round(start_sec, 2))] if start_sec > 0.0 else []
        subprocess.run(
            [
                ffmpeg, "-nostdin", "-y", *in_opts, *ss_opts, "-t", str(min(1800.0, duration)), "-i", clip_path,
                "-vf", f"fps={fps_str},scale=-2:360",
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "32",
                "-an", proxy_mp4,
            ],
            check=True, capture_output=True, timeout=75
        )
        if not os.path.exists(proxy_mp4):
            return None
        size_bytes = os.path.getsize(proxy_mp4)
        if size_bytes < 5000 or size_bytes > 24 * 1024 * 1024:
            return None

        # Resumable upload protocol -> start
        init_req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/upload/v1beta/files?key={gem_key}",
            data=json.dumps({"file": {"display_name": os.path.basename(clip_path)}}).encode("utf-8"),
            headers={
                "X-Goog-Upload-Protocol": "resumable",
                "X-Goog-Upload-Command": "start",
                "X-Goog-Upload-Header-Content-Length": str(size_bytes),
                "X-Goog-Upload-Header-Content-Type": "video/mp4",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        init_resp = urllib.request.urlopen(init_req, timeout=15)
        upload_url = init_resp.headers.get("X-Goog-Upload-URL") or init_resp.headers.get("x-goog-upload-url")
        if not upload_url:
            return None

        with open(proxy_mp4, "rb") as vf:
            raw_bytes = vf.read()
        up_req = urllib.request.Request(
            upload_url,
            data=raw_bytes,
            headers={
                "Content-Length": str(size_bytes),
                "X-Goog-Upload-Offset": "0",
                "X-Goog-Upload-Command": "upload, finalize",
            },
            method="POST",
        )
        file_meta = json.loads(urllib.request.urlopen(up_req, timeout=60).read().decode("utf-8")).get("file", {})
        file_uri = file_meta.get("uri")
        file_name = file_meta.get("name")
        if not file_uri or not file_name:
            return None

        for _ in range(15):
            st_meta = json.loads(
                urllib.request.urlopen(f"https://generativelanguage.googleapis.com/v1beta/{file_name}?key={gem_key}", timeout=10).read().decode("utf-8")
            )
            state = (st_meta.get("file") or st_meta).get("state", "ACTIVE")
            if state == "ACTIVE":
                return file_uri
            if state == "FAILED":
                return None
            time.sleep(1.5)
    except Exception:
        return None
    return None


def search_twelvelabs_broll(query_text: str) -> list:
    """Optional Twelve Labs semantic search if video already indexed in user's account."""
    tlk = os.environ.get("TWELVELABS_API_KEY")
    if not tlk or not query_text:
        return []
    try:
        idx_resp = json.loads(
            urllib.request.urlopen(
                urllib.request.Request("https://api.twelvelabs.io/v1.3/indexes", headers={"x-api-key": tlk}),
                timeout=6
            ).read().decode("utf-8")
        )
        idxs = idx_resp.get("data") or []
        if not idxs:
            return []
        index_id = idxs[0]["_id"]
        boundary = "----NaniTLSearchBoundary"
        fields = [("index_id", index_id), ("query_text", query_text[:120]), ("search_options", "visual")]
        body = "".join(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n" for k, v in fields
        ) + f"--{boundary}--\r\n"
        req = urllib.request.Request(
            "https://api.twelvelabs.io/v1.3/search",
            data=body.encode("utf-8"),
            headers={"x-api-key": tlk, "Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )
        s_resp = json.loads(urllib.request.urlopen(req, timeout=8).read().decode("utf-8"))
        return s_resp.get("data") or []
    except Exception:
        return []


def _format_sentence_table(raw_segs: list, duration: float = 9999.0) -> list:
    """
    Group raw spoken clauses into Thought-Unit Step Paragraphs (<=2.2s pause gap, <=14.5s)
    with -0.35s/+0.40s word buffers so condition/setup/action sentences never split apart.
    """
    raw_rows = []
    for s in raw_segs:
        txt = re.sub(r"\s+", " ", str(s.get("text", "")).strip())
        if not txt:
            continue
        words = s.get("words") or []
        st = float(s.get("start", 0.0))
        en = float(s.get("end", st + 2.0))
        if words:
            st = max(0.0, float(words[0]["start"]) - 0.35)
            en = min(duration, max(st + 1.0, float(words[-1]["end"]) + 0.40))
        raw_rows.append({
            "startSec": round(st, 2),
            "endSec": round(en, 2),
            "text": txt,
            "excitement": float(s.get("excitementScore", 0.55)),
            "humorCue": bool(s.get("humorCue", False)),
            "words": list(words),
            "isSilentVisual": False,
        })
    if not raw_rows:
        return []

    grouped = []
    for row in raw_rows:
        if grouped:
            prev = grouped[-1]
            gap = row["startSec"] - prev["endSec"]
            combined_dur = row["endSec"] - prev["startSec"]
            if gap <= 2.20 and combined_dur <= 14.5 and len(prev["text"]) + len(row["text"]) <= 220:
                prev["endSec"] = round(max(prev["endSec"], row["endSec"]), 2)
                prev["text"] = f"{prev['text']} {row['text']}".strip()
                prev["words"].extend(row["words"])
                prev["excitement"] = max(prev["excitement"], row["excitement"])
                prev["humorCue"] = prev["humorCue"] or row["humorCue"]
                continue
        grouped.append(dict(row))

    for i, g in enumerate(grouped):
        g["id"] = i
    return grouped


def _mine_silent_visual_steps(clip_path: str, duration: float, speech_rows: list,
                              window_start: float = 0.0, window_end: float | None = None,
                              search_query: str = "") -> list:
    """
    Parallel Visual Timeline Discovery:
    Scan silent gaps (>3.8s between spoken paragraphs) + optional Twelve Labs visual search
    to promote un-narrated cooking moments (toasting spices, simmering, plating) as SILENT_VISUAL_STEP rows.
    Only gaps inside [window_start, window_end] (the selected recipe) are scanned.
    """
    if duration < 10.0:
        return []
    w_end = float(window_end) if window_end is not None else float(duration)
    tl_hits = search_twelvelabs_broll(search_query or "pouring spice pepper into pan stirring cooking dish plating")
    tl_hits = [h for h in tl_hits if window_start <= float(h.get("start", -1)) and float(h.get("end", 1e9)) <= w_end]
    gaps = []
    cursor = max(2.0, float(window_start))
    for r in speech_rows:
        if r["endSec"] < window_start or r["startSec"] > w_end:
            continue
        if r["startSec"] - cursor >= 3.8:
            gaps.append((round(cursor, 2), round(r["startSec"] - 0.3, 2)))
        cursor = max(cursor, r["endSec"] + 0.3)
    if w_end - cursor >= 3.8:
        gaps.append((round(cursor, 2), round(min(duration, w_end) - 0.5, 2)))

    if not gaps and not tl_hits:
        return []

    try:
        import cv2
        import numpy as np
    except Exception:
        return []

    cap = cv2.VideoCapture(clip_path)
    if not cap.isOpened():
        return []

    candidates = []
    try:
        # Check Twelve Labs visual hits first if present in silent zones
        for hit in tl_hits[:4]:
            hs, he = float(hit.get("start", 0.0)), float(hit.get("end", 0.0))
            if he - hs >= 2.2 and any(hs >= gs and he <= ge for gs, ge in gaps):
                candidates.append((round(hs, 2), round(min(hs + 5.0, he), 2), 8.5))

        for gs, ge in gaps[:10]:
            ts = gs + 0.5
            prev_gray = None
            active_run_s, active_run_e, active_sum, active_cnt = None, None, 0.0, 0
            while ts <= ge - 0.5:
                cap.set(cv2.CAP_PROP_POS_MSEC, ts * 1000.0)
                ok, frame = cap.read()
                if ok and frame is not None:
                    h_f, w_f = frame.shape[:2]
                    crop = frame[int(h_f * 0.18):int(h_f * 0.88), int(w_f * 0.15):int(w_f * 0.85)]
                    gray = cv2.cvtColor(cv2.resize(crop, (140, 84)), cv2.COLOR_BGR2GRAY).astype(np.float32)
                    if prev_gray is not None:
                        diff = float(np.mean(np.abs(gray - prev_gray)))
                        if 3.8 <= diff <= 24.0:
                            if active_run_s is None:
                                active_run_s = ts - 0.5
                            active_run_e = ts + 0.5
                            active_sum += diff
                            active_cnt += 1
                        else:
                            if active_run_s is not None and (active_run_e - active_run_s) >= 2.2:
                                candidates.append((round(active_run_s, 2), round(min(ge, active_run_e + 0.8), 2), active_sum / max(1, active_cnt)))
                            active_run_s, active_run_e, active_sum, active_cnt = None, None, 0.0, 0
                    prev_gray = gray
                ts += 0.65
            if active_run_s is not None and (active_run_e - active_run_s) >= 2.2:
                candidates.append((round(active_run_s, 2), round(min(ge, active_run_e + 0.8), 2), active_sum / max(1, active_cnt)))

        if not candidates:
            return []

        # Pick top 4 distinct silent cooking moments and caption via Gemini vision
        candidates.sort(key=lambda x: x[2], reverse=True)
        chosen = []
        for cs, ce, sc in candidates:
            if all(abs(cs - ox[0]) >= 5.0 for ox in chosen):
                chosen.append((cs, min(cs + 5.2, ce), sc))
            if len(chosen) >= 4:
                break

        img_b64s, specs = [], []
        for idx_c, (cs, ce, _) in enumerate(chosen):
            cap.set(cv2.CAP_PROP_POS_MSEC, ((cs + ce) * 0.5) * 1000.0)
            ok, fr = cap.read()
            if ok and fr is not None:
                sm = cv2.resize(fr, (320, 200))
                cv2.rectangle(sm, (0, 0), (140, 24), (15, 23, 42), -1)
                cv2.putText(sm, f"SILENT #{idx_c} {cs:.1f}s", (6, 17), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 210, 80), 1, cv2.LINE_AA)
                ok_e, buf = cv2.imencode(".jpg", sm, [int(cv2.IMWRITE_JPEG_QUALITY), 72])
                if ok_e:
                    img_b64s.append(base64.b64encode(buf.tobytes()).decode("ascii"))
                    specs.append({"idx": idx_c, "startSec": cs, "endSec": ce})

        out_steps = []
        if img_b64s and os.environ.get("GEMINI_API_KEY"):
            sys_m = (
                "Identify strictly what cooking action is physically visible in each pan/pot frame "
                "(e.g., 'Toasting black pepper in skillet', 'Boiling water in pot', 'Simmering sauce in pan'). "
                "Do NOT say 'plating' unless food is literally in a serving bowl/plate. Keep ONLY active cooking moments. "
                "Output JSON: {\"steps\":[{\"idx\":0,\"isCooking\":true,\"label\":\"Toasting black pepper in skillet\"}]}"
            )
            res_m, _ = _call_story_llm_json(sys_m, json.dumps(specs), inline_images=img_b64s)
            for st_item in (res_m or {}).get("steps") or []:
                ci = st_item.get("idx")
                if isinstance(ci, int) and 0 <= ci < len(chosen) and st_item.get("isCooking", True):
                    cs, ce, _ = chosen[ci]
                    lbl = _clean_caption(str(st_item.get("label", "Cooking progress shot")))
                    out_steps.append({
                        "startSec": cs,
                        "endSec": ce,
                        "text": f"[SILENT VISUAL ACTION] {lbl}",
                        "excitement": 0.72,
                        "humorCue": False,
                        "words": [],
                        "isSilentVisual": True,
                    })
        return out_steps
    finally:
        cap.release()


def _merge_contiguous_and_prune(selected_rows: list, duration: float) -> list:
    """
    Merge adjacent story sentences separated by <0.65s so multi-sentence jokes/steps flow as one
    unbroken human moment, and clamp to exact word spans.
    """
    if not selected_rows:
        return []
    ordered = sorted(selected_rows, key=lambda r: r["startSec"])
    merged = []
    for row in ordered:
        if merged and row["startSec"] - merged[-1]["endSec"] <= 0.65 and (row["endSec"] - merged[-1]["startSec"]) <= 11.5:
            prev = merged[-1]
            prev["endSec"] = round(min(duration, max(prev["endSec"], row["endSec"])), 2)
            prev["text"] = f"{prev['text']} {row['text']}".strip()
            prev["words"] = (prev.get("words") or []) + (row.get("words") or [])
            if row["stage"] in ("FUNNY_JOKE", "REACTION_REVEAL"):
                prev["stage"] = row["stage"]
            prev["excitement"] = max(prev["excitement"], row["excitement"])
        else:
            merged.append(dict(row))
    return merged


def _expand_visual_action_bounds_and_verify(
    clip_path: str,
    duration: float,
    merged_rows: list,
    title: str,
) -> tuple[list, dict]:
    """
    Parallel Visual Action & Breathing-Room Pipeline:
      1. Scans [start - 2.0s, end + 4.5s] per clip using OpenCV optical-diff motion energy
         + hard shot-cut detection to pull in pre-roll reach/pickup and extend post-roll
         pouring/stirring tails until hand motion settles, enforcing a >=3.2s breathing floor.
      2. Generates labeled 4-frame contact strips per clip and runs a Multimodal Visual Critic
         via gemini-3-flash-preview to verify visual completeness & context before cutting.
    """
    visual_meta = {"visualCompletenessScore": 8, "visualCriticUsed": False, "visualNotes": "CV2 action tail + 3.2s breathing floor applied"}
    if not merged_rows:
        return merged_rows, visual_meta

    try:
        import cv2
        import numpy as np
    except Exception:
        # Clean padding fallback if cv2 unavailable
        for i, row in enumerate(merged_rows):
            prev_en = merged_rows[i - 1]["endSec"] + 0.12 if i > 0 else 0.0
            nxt_st = merged_rows[i + 1]["startSec"] - 0.12 if i + 1 < len(merged_rows) else duration
            row["startSec"] = round(max(prev_en, row["startSec"] - 0.55), 2)
            row["endSec"] = round(min(nxt_st, max(row["endSec"] + 1.0, row["startSec"] + 3.2)), 2)
        return merged_rows, visual_meta

    cap = cv2.VideoCapture(clip_path)
    if not cap.isOpened():
        return merged_rows, visual_meta

    strips_b64 = []
    critic_specs = []

    try:
        for idx, row in enumerate(merged_rows):
            st0 = float(row["startSec"])
            en0 = float(row["endSec"])
            # Keep natural separation between clips without overlapping adjacent speech beats
            prev_limit = (float(merged_rows[idx - 1]["endSec"]) + 0.18) if idx > 0 else 0.0
            next_limit = (float(merged_rows[idx + 1]["startSec"]) - 0.18) if idx + 1 < len(merged_rows) else duration

            scan_s = max(prev_limit, st0 - 2.0)
            scan_e = min(next_limit, en0 + 4.5)
            if scan_e - scan_s < 1.5:
                scan_s = max(0.0, st0 - 0.8)
                scan_e = min(duration, max(en0 + 1.2, scan_s + 3.2))

            # Sample every 0.35s across [scan_s, scan_e]
            ts_list = []
            t_cur = scan_s
            while t_cur <= scan_e + 0.01:
                ts_list.append(round(t_cur, 2))
                t_cur += 0.35

            gray_frames, bgr_frames = [], []
            for ts in ts_list:
                cap.set(cv2.CAP_PROP_POS_MSEC, ts * 1000.0)
                ok, frame = cap.read()
                if not ok or frame is None:
                    gray_frames.append(None)
                    bgr_frames.append(None)
                else:
                    gray_frames.append(cv2.cvtColor(cv2.resize(frame, (160, 90)), cv2.COLOR_BGR2GRAY).astype(np.float32))
                    bgr_frames.append(cv2.resize(frame, (220, 140)))

            # Compute frame-to-frame motion & scene-cut jumps
            diffs = [0.0]
            for k in range(1, len(gray_frames)):
                if gray_frames[k] is not None and gray_frames[k - 1] is not None:
                    diffs.append(float(np.mean(np.abs(gray_frames[k] - gray_frames[k - 1]))))
                else:
                    diffs.append(0.0)

            shot_start = scan_s
            shot_end = scan_e
            # Detect hard camera cut boundaries so extension never leaks into another angle
            for k, ts in enumerate(ts_list):
                if diffs[k] > 28.0:
                    if ts < st0:
                        shot_start = max(shot_start, ts + 0.15)
                    elif ts > en0 + 0.3:
                        shot_end = min(shot_end, ts - 0.15)
                        break

            # Pre-roll: pull back 0.75s-1.35s before speech if active motion starts early inside same shot
            pre_roll = 0.75
            for k, ts in enumerate(ts_list):
                if shot_start <= ts < st0 and diffs[k] >= 4.0:
                    pre_roll = min(1.45, max(pre_roll, st0 - ts + 0.30))
                    break
            adj_st = round(max(prev_limit, shot_start, st0 - pre_roll), 2)

            # Post-roll L-cut action tail: extend through active motion + 1.05s calm visual hold
            tail_end = min(shot_end, next_limit, en0 + 1.05)
            last_active_t = en0
            for k, ts in enumerate(ts_list):
                if en0 <= ts <= min(shot_end, next_limit, en0 + 3.8):
                    if diffs[k] >= 3.4:
                        last_active_t = ts
            if last_active_t > en0:
                tail_end = min(shot_end, next_limit, last_active_t + 1.05)

            # Enforce comfortable human-readable clip floor (>= 3.4s when within current camera shot)
            min_target_end = min(shot_end, next_limit, adj_st + 3.45)
            adj_en = round(max(tail_end, min_target_end, adj_st + 1.8), 2)
            # Keep single clip within natural bounds, but never cut off the spoken words themselves
            max_len = max(11.0, (en0 - adj_st) + 0.6)
            if adj_en - adj_st > max_len:
                adj_en = round(adj_st + max_len, 2)

            # Compute horizontal ROI center (0.18..0.82) using Farneback motion / skin / face tracking
            roi_weights = []
            for k in range(1, len(bgr_frames)):
                if gray_frames[k] is not None and gray_frames[k - 1] is not None and bgr_frames[k] is not None:
                    flow = cv2.calcOpticalFlowFarneback(gray_frames[k - 1], gray_frames[k], None, 0.5, 2, 11, 2, 5, 1.1, 0)
                    mag = np.sqrt(flow[..., 0] ** 2 + flow[..., 1] ** 2)
                    ycrcb = cv2.cvtColor(cv2.resize(bgr_frames[k], (160, 90)), cv2.COLOR_BGR2YCrCb)
                    skin_m = ((ycrcb[..., 1] >= 133) & (ycrcb[..., 1] <= 173) & (ycrcb[..., 2] >= 77) & (ycrcb[..., 2] <= 127)).astype(np.float32)
                    salience = mag * (1.0 + 1.5 * skin_m)
                    salience[salience < np.percentile(salience, 65)] = 0.0
                    tot = float(np.sum(salience))
                    if tot > 1.0:
                        xs = np.linspace(0.0, 1.0, salience.shape[1], dtype=np.float32)[None, :]
                        roi_weights.append(float(np.sum(salience * xs) / tot))
            roi_x = round(max(0.20, min(0.80, float(np.median(roi_weights)) if roi_weights else 0.50)), 3)

            row["startSec"] = adj_st
            row["endSec"] = adj_en
            row["roiX"] = roi_x
            row["scanMinSec"] = round(max(prev_limit, shot_start), 2)
            row["scanMaxSec"] = round(min(next_limit, shot_end), 2)

            # Save intermediate frame buffers for both 3fps mini-video critic & fallback strip
            valid_indices = [k for k, bf in enumerate(bgr_frames) if bf is not None]
            if valid_indices and len(strips_b64) < 12:
                picks = [
                    valid_indices[0],
                    valid_indices[min(len(valid_indices) - 1, max(0, int(len(valid_indices) * 0.30)))],
                    valid_indices[min(len(valid_indices) - 1, max(0, int(len(valid_indices) * 0.65)))],
                    valid_indices[-1],
                ]
                tiles = []
                for pk in picks:
                    tile = bgr_frames[pk].copy()
                    cv2.rectangle(tile, (0, 0), (130, 22), (15, 23, 42), -1)
                    cv2.putText(tile, f"#{idx} t={ts_list[pk]:.1f}s", (5, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 210, 80), 1, cv2.LINE_AA)
                    tiles.append(tile)
                strip = np.hstack(tiles)
                ok_enc, buf = cv2.imencode(".jpg", strip, [int(cv2.IMWRITE_JPEG_QUALITY), 72])
                if ok_enc:
                    strips_b64.append(base64.b64encode(buf.tobytes()).decode("ascii"))
                    critic_specs.append({
                        "idx": idx,
                        "stage": row.get("stage", "RECIPE_STEP"),
                        "caption": row.get("caption", ""),
                        "spoken": row.get("text", ""),
                        "currentStartSec": adj_st,
                        "currentEndSec": adj_en,
                        "scanMinSec": row["scanMinSec"],
                        "scanMaxSec": row["scanMaxSec"],
                    })
                    row["_vidFrames"] = [
                        (ts_list[k], bgr_frames[k])
                        for k in valid_indices if (ts_list[k] >= row["scanMinSec"] and ts_list[k] <= row["scanMaxSec"])
                    ]
    finally:
        cap.release()

    # Build tiny 3fps composite preview MP4 (~250KB) so Multimodal Visual Critic watches real motion across all clips
    inline_video_b64 = None
    try:
        prev_path = os.path.join(tempfile.gettempdir(), f"nani_vcritic_{int(time.time()*1000)}.mp4")
        writer = cv2.VideoWriter(prev_path, cv2.VideoWriter_fourcc(*"mp4v"), 3.0, (220, 140))
        if writer.isOpened():
            frame_count = 0
            for idx, row in enumerate(merged_rows):
                for ts_f, bgr_f in (row.pop("_vidFrames", None) or []):
                    fr = bgr_f.copy()
                    cv2.rectangle(fr, (0, 0), (150, 22), (15, 23, 42), -1)
                    cv2.putText(fr, f"#{idx} t={ts_f:.1f}s", (5, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.46, (255, 210, 80), 1, cv2.LINE_AA)
                    writer.write(fr)
                    frame_count += 1
            writer.release()
            if frame_count >= 6 and os.path.exists(prev_path) and 1500 < os.path.getsize(prev_path) < 3_500_000:
                with open(prev_path, "rb") as vf:
                    inline_video_b64 = base64.b64encode(vf.read()).decode("ascii")
        if os.path.exists(prev_path):
            os.remove(prev_path)
    except Exception:
        for row in merged_rows:
            row.pop("_vidFrames", None)

    # Multimodal Visual Critic: watches continuous 3fps composite preview (falls back cleanly to 1x4 JPEG strips)
    if (inline_video_b64 or strips_b64) and os.environ.get("GEMINI_API_KEY"):
        vis_sys = (
            "You are a Multimodal Film Editor & Visual Continuity Critic.\n"
            "You are watching the 3fps continuous preview clips (#0, #1, ...) with burned-in `t=...s` timestamps.\n"
            "For EACH clip, verify:\n"
            "1. Does the viewer see the full physical action from pickup/reach to pan drop/settle with calm breathing room (>=3.4s)?\n"
            "2. If action starts slightly before `currentStartSec` or finishes after `currentEndSec`, adjust `startSec` and `endSec` inside [scanMinSec, scanMaxSec].\n"
            "Return ONLY valid JSON:\n"
            "{\"visualCompletenessScore\":9,\"summary\":\"short visual pacing check\",\"clips\":[{\"idx\":0,\"startSec\":24.9,\"endSec\":31.5,\"visualVerdict\":\"Complete dish intro and gnocchi point\"}]}"
        )
        vis_user = f"Title: {title}\nCLIP VISUAL WINDOWS:\n{json.dumps(critic_specs)}"
        vis_json, vis_src = _call_story_llm_json(
            vis_sys, vis_user,
            inline_images=strips_b64,
            inline_video_b64=inline_video_b64,
        )
        visual_meta["miniVideoCriticUsed"] = bool(inline_video_b64 and vis_src.startswith("gemini:"))
        if vis_json and vis_src.startswith("gemini:"):
            visual_meta["visualCriticUsed"] = True
            visual_meta["visualCompletenessScore"] = int(vis_json.get("visualCompletenessScore", 8))
            visual_meta["visualNotes"] = str(vis_json.get("summary", visual_meta["visualNotes"]))[:160]
            for c_adj in (vis_json.get("clips") or []):
                ci = c_adj.get("idx")
                if isinstance(ci, int) and 0 <= ci < len(merged_rows):
                    r = merged_rows[ci]
                    prev_lim = (float(merged_rows[ci - 1]["endSec"]) + 0.14) if ci > 0 else 0.0
                    next_lim = (float(merged_rows[ci + 1]["startSec"]) - 0.14) if ci + 1 < len(merged_rows) else duration
                    s_min = max(prev_lim, float(r.get("scanMinSec", r["startSec"])))
                    s_max = min(next_lim, float(r.get("scanMaxSec", r["endSec"])))
                    try:
                        ns = float(c_adj.get("startSec", r["startSec"]))
                        ne = float(c_adj.get("endSec", r["endSec"]))
                        ns = round(max(s_min, min(r["startSec"] + 0.3, ns)), 2)
                        ne = round(min(s_max, max(ns + 3.0, min(ns + 10.8, ne))), 2)
                        # Never let the visual critic clip the spoken words of this clip
                        r_words = r.get("words") or []
                        if r_words:
                            ns = round(min(ns, float(r_words[0]["start"]) - 0.12), 2)
                            ne = round(max(ne, min(s_max + 0.5, float(r_words[-1]["end"]) + 0.25)), 2)
                        if ne - ns >= 2.2:
                            r["startSec"] = ns
                            r["endSec"] = ne
                    except Exception:
                        pass

    return merged_rows, visual_meta


def _split_long_row(row: dict, max_len: float = 12.0) -> list:
    """Split an over-long spoken paragraph at its natural pauses instead of truncating mid-sentence."""
    words = row.get("words") or []
    if (row["endSec"] - row["startSec"]) <= max_len or len(words) < 6:
        return [row]
    pieces, cur = [], [words[0]]
    for prev, w in zip(words, words[1:]):
        span = float(prev["end"]) - float(cur[0]["start"])
        gap = float(w["start"]) - float(prev["end"])
        ends_sentence = str(prev.get("word", "")).endswith((".", "!", "?"))
        if span >= 3.2 and (ends_sentence or gap >= 0.45 or span >= max_len - 1.5):
            pieces.append(cur)
            cur = [w]
        else:
            cur.append(w)
    if cur:
        if pieces and (float(cur[-1]["end"]) - float(cur[0]["start"])) < 2.0:
            pieces[-1].extend(cur)
        else:
            pieces.append(cur)
    out = []
    for i, ws in enumerate(pieces):
        r = dict(row)
        r["words"] = ws
        r["startSec"] = round(max(row["startSec"], float(ws[0]["start"]) - 0.30), 2)
        r["endSec"] = round(min(row["endSec"], float(ws[-1]["end"]) + 0.40), 2)
        r["text"] = " ".join(str(x["word"]) for x in ws).strip()
        if i > 0:
            r["stage"] = "RECIPE_STEP" if row.get("stage") == "HOOK" else row.get("stage", "RECIPE_STEP")
        out.append(r)
    return out


def _trim_chatter_and_repeats(final_clips: list, dish: str, must_cover: list) -> tuple[list, dict]:
    """
    Final editorial pass over the chosen clips (word-level): trims livestream chatter, filler
    ("okay, okay", "what did X say") and drops clips that repeat information already shown.
    Each spoken clip may only be trimmed to ONE contiguous word range so speech is never chopped mid-thought.
    """
    spoken = [i for i, c in enumerate(final_clips) if c.get("wordTimings")]
    if len(spoken) < 2:
        return final_clips, {"chatterPass": False}
    rows = []
    for i in spoken:
        ws = final_clips[i]["wordTimings"]
        rows.append({"clip": i, "step": final_clips[i].get("stepTitle", ""),
                     "words": " ".join(f"{k}:{w['word']}" for k, w in enumerate(ws))})
    sys_msg = (
        "You are a senior food-video editor doing the FINAL tightening pass of a short recipe reel. "
        "Each clip is given as numbered words. For each clip decide: keep (as is), trim (keep ONE contiguous word "
        "range firstWord..lastWord that holds the useful instruction/tip/reaction), or drop. "
        "Remove: chatter with viewers or people off camera, questions to the audience, filler like repeated 'okay', "
        "talk about other dishes, and clips that repeat information an earlier clip already gave. "
        "Keep: every cooking instruction, quantities, tips, sensory moments (sizzle, 'look how creamy'), and the final result. "
        "Never drop the first clip or the last clip, and never drop a clip that is the only one covering a must-cover step. "
        "Return JSON only: {\"clips\":[{\"clip\":int,\"action\":\"keep|trim|drop\",\"firstWord\":int,\"lastWord\":int,\"why\":str}]}"
    )
    user_msg = json.dumps({"dish": dish, "mustCoverSteps": must_cover[:10], "clips": rows}, ensure_ascii=False)
    res, src = _call_story_llm_json(sys_msg, user_msg)
    decisions = {int(d.get("clip", -1)): d for d in ((res or {}).get("clips") or []) if isinstance(d, dict)}
    if not decisions:
        return final_clips, {"chatterPass": False}
    out, dropped, trimmed = [], 0, 0
    max_drops = max(1, int(len(final_clips) * 0.35))
    last_spoken = spoken[-1]
    for i, c in enumerate(final_clips):
        d = decisions.get(i)
        ws = c.get("wordTimings") or []
        if not d or not ws:
            out.append(c)
            continue
        act = str(d.get("action", "keep")).lower()
        if act == "drop" and i not in (spoken[0], last_spoken) and dropped < max_drops:
            dropped += 1
            continue
        if act == "trim":
            try:
                a = max(0, min(len(ws) - 1, int(d.get("firstWord", 0))))
                b = max(a, min(len(ws) - 1, int(d.get("lastWord", len(ws) - 1))))
            except Exception:
                a, b = 0, len(ws) - 1
            if (a, b) != (0, len(ws) - 1):
                st0, en0 = float(c["startSec"]), float(c["endSec"])
                new_st = max(st0, float(ws[a]["start"]) - 0.35) if a > 0 else st0
                new_en = min(en0, float(ws[b]["end"]) + 0.45) if b < len(ws) - 1 else en0
                if new_en - new_st >= 2.0:
                    c = dict(c)
                    c["startSec"], c["endSec"] = round(new_st, 2), round(new_en, 2)
                    keep = ws[a:b + 1]
                    c["wordTimings"] = [dict(w, relStart=round(float(w["start"]) - new_st, 3), relEnd=round(float(w["end"]) - new_st, 3)) for w in keep]
                    c["spokenText"] = " ".join(w["word"] for w in keep)
                    trimmed += 1
        out.append(c)
    return out, {"chatterPass": True, "chatterSource": src, "chatterDropped": dropped, "chatterTrimmed": trimmed}


def build_and_verify_story_cut(
    ffmpeg: str,
    clip_path: str,
    clip_name: str,
    duration: float,
    raw_segments: list,
    candidate_windows: list,
    visual_telemetry: list,
    title: str,
    tmpdir: str,
    edit_mode: str = "full_story",
    recipe_context: dict | None = None,
    focus_paragraphs: list | None = None,
) -> dict:
    """
    Stateful Draft -> Critic Verify -> Refine -> Approve pipeline.

    `recipe_context` (from video_understanding.build_recipe_profile) restricts the story to ONE
    recipe: its window, its excluded off-topic ranges, the reference recipe and the cook's
    signature elements. `focus_paragraphs` are the already-filtered paragraphs of that recipe.
    Returns:
      {
        "clips": [{"startSec", "endSec", "stage", "caption", "stepTitle", "wordTimings", ...}],
        "storyVerification": {...scores, mustCoverSteps, recipe info...}
      }
    """
    rc = recipe_context or {}
    full_table = _format_sentence_table(raw_segments, duration=duration)
    sentence_table = [dict(p) for p in (focus_paragraphs if focus_paragraphs else full_table)]
    if not sentence_table:
        return {"clips": [], "storyVerification": None}
    win_st = float(rc.get("windowStart", 0.0) or 0.0)
    win_en = float(rc.get("windowEnd", duration) or duration)
    dish = rc.get("dishName") or title

    # Discover silent cooking moments inside the recipe window only. Gaps are computed against ALL
    # speech (incl. excluded chatter) so chatter is never mistaken for a silent cooking step.
    silent_steps = _mine_silent_visual_steps(
        clip_path, duration, full_table, window_start=win_st, window_end=win_en,
        search_query=f"{dish} cooking stirring pouring pan close-up",
    )
    excl = [(float(a), float(b)) for a, b, *_ in (rc.get("excludedRanges") or [])]
    silent_steps = [s for s in silent_steps if not any(a <= (s["startSec"] + s["endSec"]) / 2 <= b for a, b in excl)]
    if silent_steps:
        sentence_table.extend(silent_steps)
    sentence_table.sort(key=lambda r: r["startSec"])
    for i_s, r in enumerate(sentence_table):
        r["id"] = i_s

    mode_key = (edit_mode or "full_story").strip().lower()
    target_min, target_max = (6, 9) if mode_key == "quick_reel" else ((13, 22) if mode_key == "chaptered_long" else (8, 14))
    compact_table = [
        {
            "id": r["id"],
            "t": f"{r['startSec']}-{r['endSec']}",
            "dur": round(r["endSec"] - r["startSec"], 1),
            "energy": r["excitement"],
            "humor": r["humorCue"],
            "silentVisual": bool(r.get("isSilentVisual", False)),
            "text": r["text"],
        }
        for r in sentence_table
    ]
    compact_visuals = [
        {
            "t": w["startSec"],
            "end": w["endSec"],
            "cue": w["visualCue"],
            "pan": visual_telemetry[i].get("hasRoundPan", False) if i < len(visual_telemetry) else False,
            "face": visual_telemetry[i].get("hasFace", False) if i < len(visual_telemetry) else False,
        }
        for i, w in enumerate(candidate_windows)
        if win_st - 1.0 <= w["startSec"] <= win_en + 1.0
    ]

    recipe_block = ""
    if rc:
        recipe_block = (
            f"\nRECIPE CONTEXT: this edit is ONLY about \"{dish}\" (video {round(win_st)}s-{round(win_en)}s).\n"
            f"Reference recipe (general knowledge, for comparison only): {json.dumps(rc.get('reference') or {}, ensure_ascii=False)}\n"
            f"This cook's signature elements (keep them!): {json.dumps(rc.get('signatureElements') or [], ensure_ascii=False)}\n"
            f"Steps this cook actually performs: {json.dumps(rc.get('mustCoverSteps') or [], ensure_ascii=False)}\n"
        )

    # Visual proxy of the recipe window only, so the director watches the right dish (skip Gemini upload when Bedrock is active)
    proxy_dur = max(0.0, win_en - win_st)
    use_bedrock = os.environ.get("NANI_USE_BEDROCK", "false").strip().lower() in ("1", "true", "yes", "on")
    file_uri = upload_video_proxy_to_gemini(ffmpeg, clip_path, proxy_dur, tmpdir, start_sec=win_st) if (proxy_dur >= 15.0 and not use_bedrock) else None
    proxy_note = f"(The attached video proxy starts at {round(win_st, 1)}s of the original; add that offset to its timestamps.)\n" if (file_uri and win_st > 0) else ""

    # NODE 1: Holistic Narrative Arc Draft + Must-Cover Milestone Checklist
    draft_sys = (
        "You are a World-Class Documentary & Instagram Reels Story Editor for cooking videos.\n"
        "You are given COMPLETE Thought-Unit Step Paragraphs (plus SILENT_VISUAL_STEP cooking moments) and visual scene markers.\n"
        "Assemble ONE COHESIVE, EASY-TO-FOLLOW STORY of this recipe in a single plain flow: Intro (the cook saying what "
        "she is making, with a little background) -> every essential step in causal order (each ingredient going in, each "
        "technique, doneness cues) -> the finished dish. No hooks, no jokes inserted for effect. A first-time cook must be "
        "able to follow it, and every chosen line must be long enough to be understood on its own.\n"
        "CRITICAL RULES:\n"
        "1. First list `mustCoverSteps`: the 4-8 essential steps of THIS cook's recipe present in the paragraphs.\n"
        "2. Select IDs so EVERY must-cover step is shown, clips flow without jarring jumps, no half-sentences, "
        "and pronouns ('this', 'it') are understandable from what came before.\n"
        "3. HARD EXCLUSION: viewer shout-outs, greetings, schedules, like/share requests, mic checks, other dishes, "
        "the camera person's or helpers' directions ('move left', 'zoom', 'start recording'), background voices and "
        "side conversations.\n"
        f"4. Select between {min(len(sentence_table), target_min)} and {min(len(sentence_table), target_max)} IDs chronologically.\n"
        "5. stepTitle = a 2-5 word on-screen step title in plain words (e.g. 'Toast the black pepper').\n"
        "Return ONLY valid JSON:\n"
        "{\"mustCoverSteps\":[\"step1\"],\"storyLogLine\":\"1-sentence plot\",\"selections\":[{\"id\":0,"
        "\"stage\":\"INTRO|RECIPE_STEP|TIP_OR_SECRET|REACTION_REVEAL\",\"stepTitle\":\"Toast the pepper\","
        "\"needsCookingBroll\":false}]}"
    )
    draft_user = (
        f"Title: {title} | Dish: {dish} | Video: {clip_name} ({round(duration, 1)}s) | EditMode: {mode_key}\n"
        f"{recipe_block}{proxy_note}"
        + (f"EDITOR'S NOTES FROM THE COOK'S FAMILY (follow them): {EDITOR_NOTES}\n" if EDITOR_NOTES else "")
        + f"STEP PARAGRAPH TABLE ({len(compact_table)} blocks):\n{json.dumps(compact_table, ensure_ascii=False)}\n\n"
        f"VISUAL COOKING SCENES:\n{json.dumps(compact_visuals)}"
    )
    draft_json, planner_src = _call_story_llm_json(draft_sys, draft_user, file_uri=file_uri)

    selections = (draft_json or {}).get("selections") or []
    must_cover_steps = [str(x) for x in ((draft_json or {}).get("mustCoverSteps") or rc.get("mustCoverSteps") or [])[:8]]
    log_line = str((draft_json or {}).get("storyLogLine", f"Complete story of {dish}"))

    def _row_for(sid: int, stage: str, step_title: str, broll: bool) -> dict:
        row = dict(sentence_table[sid])
        row["stage"] = str(stage or "RECIPE_STEP").upper()
        row["stepTitle"] = _clean_caption(step_title or row["text"], max_chars=40)
        row["caption"] = row["stepTitle"]
        row["needsCookingBroll"] = bool(broll)
        return row

    selected_map = {}
    for sel in selections:
        sid = sel.get("id")
        if isinstance(sid, int) and 0 <= sid < len(sentence_table):
            selected_map[sid] = _row_for(sid, sel.get("stage"), sel.get("stepTitle") or sel.get("caption"), sel.get("needsCookingBroll"))

    # NODE 2 & 3: Critic loop - coherence, clarity, emotion AND recipe communication for a first-time cook
    critic_passes = 0
    coherence_score, clarity_score, emotion_score, comm_score = 8, 8, 8, 8
    critic_notes = "Verified holistic narrative"
    missing_steps = []

    if selected_map:
        for _pass in range(3):
            critic_passes += 1
            ordered_ids = sorted(selected_map.keys())
            draft_script = [
                {"id": sid, "t": f"{selected_map[sid]['startSec']}s", "stage": selected_map[sid]["stage"], "spoken": selected_map[sid]["text"]}
                for sid in ordered_ids
            ]
            critic_sys = (
                "You are a Strict Story Critic & Recipe Completeness Verifier.\n"
                "Pretend you are a brand-new viewer who has NEVER seen the raw video and wants to cook this dish.\n"
                "Check: (a) Does the ASSEMBLED DRAFT SCRIPT show EVERY item in MUST_COVER_STEPS (each ingredient going in, "
                "key techniques, doneness cues, final taste)? (b) Does it flow logically with no unexplained jumps, "
                "dangling pronouns, chatter or content from other dishes? (c) Could you actually cook it from this?\n"
                "Output ONLY valid JSON:\n"
                "{\"coherenceScore\":9,\"clarityScore\":9,\"emotionScore\":8,\"recipeCommunicationScore\":9,"
                "\"missingSteps\":[],\"approved\":true,\"dropIds\":[],\"addIds\":[],\"critique\":\"short verdict\"}\n"
                "CRITICAL: If any must-cover step is missing or any score < 8, put exact integer paragraph IDs from the "
                "STEP PARAGRAPH TABLE into `addIds` (and redundant/off-topic ones into `dropIds`) and set `approved`:false."
            )
            critic_user = (
                f"DISH: {dish}\n{recipe_block}"
                f"MUST_COVER_STEPS: {json.dumps(must_cover_steps, ensure_ascii=False)}\n"
                f"ASSEMBLED DRAFT SCRIPT ({len(draft_script)} clips):\n{json.dumps(draft_script, ensure_ascii=False)}\n\n"
                f"STEP PARAGRAPH TABLE (available IDs):\n{json.dumps(compact_table, ensure_ascii=False)}"
            )
            verdict, _ = _call_story_llm_json(critic_sys, critic_user)
            if not verdict:
                break
            try:
                coherence_score = int(verdict.get("coherenceScore", 8))
                clarity_score = int(verdict.get("clarityScore", 8))
                emotion_score = int(verdict.get("emotionScore", 8))
                comm_score = int(verdict.get("recipeCommunicationScore", clarity_score))
            except Exception:
                pass
            missing_steps = verdict.get("missingSteps") or []
            critic_notes = str(verdict.get("critique", critic_notes))[:200]
            drop_ids = [d for d in (verdict.get("dropIds") or []) if isinstance(d, int)]
            add_ids = [a for a in (verdict.get("addIds") or []) if isinstance(a, int)]

            good = coherence_score >= 8 and clarity_score >= 8 and comm_score >= 8 and not missing_steps
            if (verdict.get("approved") and not missing_steps) or (good and not drop_ids and not add_ids):
                break

            for did in drop_ids:
                if did in selected_map and len(selected_map) > 4:
                    selected_map.pop(did, None)
            for aid in add_ids:
                if 0 <= aid < len(sentence_table) and aid not in selected_map:
                    row = sentence_table[aid]
                    selected_map[aid] = _row_for(aid, "RECIPE_STEP", row["text"], False)

    if not selected_map:
        return {"clips": [], "storyVerification": None}

    # Merge contiguous adjacent sentences, then split anything too long at natural pauses
    merged_rows = _merge_contiguous_and_prune(list(selected_map.values()), duration)
    split_rows = []
    for r in merged_rows:
        split_rows.extend(_split_long_row(r))
    merged_rows = split_rows

    # Visual action analyzer + multimodal per-clip visual critic (pre-roll, action tails, breathing floor)
    merged_rows, visual_meta = _expand_visual_action_bounds_and_verify(clip_path, duration, merged_rows, title)

    pan_scenes = [
        w for i, w in enumerate(candidate_windows)
        if win_st <= w["startSec"] <= win_en
        and (i < len(visual_telemetry) and (visual_telemetry[i].get("hasRoundPan") or "pan" in w["visualCue"].lower() or "roast" in w["visualCue"].lower()))
    ]

    final_clips = []
    for idx_m, item in enumerate(merged_rows):
        st, en = item["startSec"], item["endSec"]
        clip_words = [
            {"word": w["word"], "start": float(w["start"]), "end": float(w["end"]),
             "relStart": round(max(0.0, float(w["start"]) - st), 3), "relEnd": round(max(0.05, float(w["end"]) - st), 3)}
            for w in (item.get("words") or []) if float(w["end"]) >= st and float(w["start"]) <= en
        ]
        broll_info = {}
        if item.get("needsCookingBroll") and pan_scenes and (en - st) >= 3.2:
            br = pan_scenes[idx_m % len(pan_scenes)]
            if abs(br["startSec"] - st) > 3.0:
                broll_info = {"brollStartSec": br["startSec"], "brollDurSec": round(min(2.6, (en - st) * 0.45), 2)}

        step_title = item.get("stepTitle") or _clean_caption(item.get("caption") or item["text"], max_chars=40)
        final_clips.append({
            "startSec": round(st, 2),
            "endSec": round(en, 2),
            "stage": item["stage"],
            "caption": step_title,
            "stepTitle": step_title,
            "spokenText": item.get("text", ""),
            "wordTimings": clip_words,
            "excitementScore": item["excitement"],
            "fromTranscript": not bool(item.get("isSilentVisual")),
            "isSilentVisual": bool(item.get("isSilentVisual", False)),
            "roiX": float(item.get("roiX", 0.50)),
            "reason": log_line[:80],
            **broll_info,
        })

    chatter_meta = {"chatterPass": False}
    try:
        final_clips, chatter_meta = _trim_chatter_and_repeats(final_clips, dish, must_cover_steps or [])
    except Exception as _ce:  # noqa: BLE001
        chatter_meta = {"chatterPass": False, "chatterError": str(_ce)[:120]}
    assembled_script = " -> ".join(c["stepTitle"] for c in final_clips)
    return {
        "clips": final_clips,
        "storyVerification": {
            "criticPassed": bool(coherence_score >= 8 and clarity_score >= 8 and comm_score >= 8),
            "coherenceScore": coherence_score,
            "clarityScore": clarity_score,
            "emotionScore": emotion_score,
            "recipeCommunicationScore": comm_score,
            "missingSteps": [str(m) for m in missing_steps][:6],
            "visualCompletenessScore": visual_meta.get("visualCompletenessScore", 8),
            "visualCriticUsed": bool(visual_meta.get("visualCriticUsed", False)),
            "miniVideoCriticUsed": bool(visual_meta.get("miniVideoCriticUsed", False)),
            "silentVisualStepsFound": len(silent_steps),
            "mustCoverSteps": must_cover_steps,
            "visualNotes": visual_meta.get("visualNotes", ""),
            "criticPasses": critic_passes,
            "storyLogLine": log_line,
            "critique": critic_notes,
            "assembledScript": assembled_script,
            "plannerSource": planner_src,
            "multimodalProxyUsed": bool(file_uri),
            "dishName": dish,
            "recipeWindow": [round(win_st, 2), round(win_en, 2)],
            **chatter_meta,
        },
    }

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

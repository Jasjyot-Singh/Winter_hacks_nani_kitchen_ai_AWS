"""
External & Local AI Video Editing Integrations for Nani's Kitchen AI.
- Free / Local (Active by default): Ollama (qwen3:4b) prompt-to-style + FFmpeg + Auto-Editor + PySceneDetect
- Optional Cloud APIs (Require API keys in environment variables):
  * GEMINI_API_KEY   -> Google Gemini Vision frame captioning (Free tier available)
  * RUNWAY_API_KEY   -> Runway API prompt-based video restyling (Paid API credits required)
  * SHOTSTACK_API_KEY -> Shotstack cloud template/B-roll rendering (Free sandbox / Paid prod)
"""
import argparse
import base64
import json
import os
import re
import urllib.request


def interpret_edit_prompt_with_ollama(prompt: str) -> dict:
    """Use free local Ollama (qwen3:4b) to convert a natural-language edit prompt into FFmpeg parameters."""
    default_style = {
        "contrast": 1.07,
        "saturation": 1.14,
        "brightness": 0.02,
        "vignette": False,
        "clipDuration": 3.0,
        "transition": "zoomin",
        "styleLabel": "Crisp Reels Pop"
    }
    if not prompt or not prompt.strip():
        return default_style

    p = prompt.lower()
    # Deterministic instant fallback rules
    if "warm" in p or "gold" in p or "festive" in p or "cozy" in p:
        default_style.update({"contrast": 1.09, "saturation": 1.25, "brightness": 0.04, "vignette": False, "transition": "dissolve", "styleLabel": "Warm Golden Festive"})
    elif "vintage" in p or "retro" in p or "classic" in p or "nani" in p:
        default_style.update({"contrast": 1.04, "saturation": 0.88, "brightness": 0.01, "vignette": False, "transition": "fade", "styleLabel": "Classic Nani Film"})
    elif "fast" in p or "energetic" in p or "viral" in p or "reel" in p:
        default_style.update({"contrast": 1.12, "saturation": 1.22, "brightness": 0.03, "clipDuration": 2.5, "transition": "smoothleft", "styleLabel": "Fast Viral Reel"})

    try:
        tags_resp = json.loads(urllib.request.urlopen("http://localhost:11434/api/tags", timeout=1.0).read().decode())
        models = [m["name"] for m in tags_resp.get("models", [])]
        model = next((m for m in models if "qwen" in m), models[0] if models else None)
        if model:
            sys_msg = (
                "Convert the user's video editing prompt into strict JSON with keys: "
                "contrast (0.95-1.20), saturation (0.80-1.35), brightness (-0.05 to 0.08), "
                "vignette (true/false), clipDuration (2.0 or 2.5 or 3.0), "
                "transition (one of: zoomin, smoothleft, dissolve, fade, slideup), styleLabel (2-3 words). Return ONLY JSON."
            )
            payload = {
                "model": model,
                "messages": [
                    {"role": "system", "content": sys_msg},
                    {"role": "user", "content": prompt}
                ],
                "stream": False,
                "think": False
            }
            req = urllib.request.Request(
                "http://localhost:11434/api/chat",
                data=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json"}
            )
            resp = json.loads(urllib.request.urlopen(req, timeout=8).read().decode())
            raw = resp.get("message", {}).get("content", "").strip()
            start, end = raw.find("{"), raw.rfind("}")
            if start != -1 and end != -1:
                parsed = json.loads(raw[start:end + 1])
                valid_trans = {"zoomin", "smoothleft", "dissolve", "fade", "slideup"}
                tr = str(parsed.get("transition", default_style["transition"]))
                default_style.update({
                    "contrast": max(0.9, min(1.25, float(parsed.get("contrast", default_style["contrast"])))),
                    "saturation": max(0.7, min(1.4, float(parsed.get("saturation", default_style["saturation"])))),
                    "brightness": max(-0.08, min(0.08, float(parsed.get("brightness", default_style["brightness"])))),
                    "vignette": False,
                    "clipDuration": max(2.0, min(3.5, float(parsed.get("clipDuration", default_style["clipDuration"])))),
                    "transition": tr if tr in valid_trans else default_style["transition"],
                    "styleLabel": str(parsed.get("styleLabel", default_style["styleLabel"]))
                })
    except Exception:
        pass
    return default_style


def get_provider_capabilities() -> dict:
    """Report which free vs API-key-gated video AI integrations are active."""
    return {
        "freeLocal": {
            "ffmpegBeatSync": True,
            "pySceneDetect": True,
            "autoEditor": True,
            "ollamaPromptStyler": True,
            "remotionTemplate": True
        },
        "apiKeyIntegrations": {
            "GEMINI_API_KEY": bool(os.environ.get("GEMINI_API_KEY")),
            "RUNWAY_API_KEY": bool(os.environ.get("RUNWAY_API_KEY")),
            "SHOTSTACK_API_KEY": bool(os.environ.get("SHOTSTACK_API_KEY"))
        }
    }


def _deterministic_command_parse(command: str, available_clips: list, current_config: dict) -> dict:
    txt = (command or "").lower()
    cfg = {
        "captionStyle": current_config.get("captionStyle") or "karaoke_gold",
        "captionAnimation": current_config.get("captionAnimation") or "karaoke_pop",
        "captionColor": current_config.get("captionColor") or "",
        "captionHighlightColor": current_config.get("captionHighlightColor") or "",
        "captionBgColor": current_config.get("captionBgColor") or "",
        "captionFontSize": current_config.get("captionFontSize") or "medium",
        "captionPosition": current_config.get("captionPosition") or "bottom",
        "musicTrack": current_config.get("musicTrack") or "warm_acoustic",
        "colorLook": current_config.get("colorLook") or "warm_golden",
        "transition": current_config.get("transition") or "auto_mix",
        "clipDuration": float(current_config.get("clipDuration") or 3.0),
        "speed": float(current_config.get("speed") or 1.0),
        "showStepBadges": bool(current_config.get("showStepBadges", True)),
        "showOutro": bool(current_config.get("showOutro", True)),
        "smartSequence": bool(current_config.get("smartSequence", True)),
        "editMode": current_config.get("editMode") or "full_story",
        "addCaptions": bool(current_config.get("addCaptions", True)),
        "format": current_config.get("format") or "VERTICAL_9_16",
        "title": current_config.get("title") or "Nani's Kitchen Special",
    }

    changes = []

    # Caption animations
    anim_map = [
        ("word_flash", ["word_flash", "word flash", "flash word", "rapid flash"]),
        ("bounce_up", ["bounce_up", "bounce up", "bounce", "bouncy"]),
        ("typewriter", ["typewriter", "typing", "type write"]),
        ("slide_in", ["slide_in", "slide in", "slide caption"]),
        ("zoom_punch", ["zoom_punch", "zoom punch", "punch"]),
        ("glow_pulse", ["glow_pulse", "glow pulse", "pulsing glow"]),
        ("karaoke_pop", ["karaoke_pop", "karaoke pop"]),
    ]
    for anim_key, kws in anim_map:
        if any(k in txt for k in kws):
            cfg["captionAnimation"] = anim_key
            cfg["addCaptions"] = True
            changes.append(f"{anim_key} caption animation")
            break

    # Hex & named caption colors
    hexes = re.findall(r"#[0-9a-fA-F]{6}", command or "")
    color_names = {
        "sky blue": "#38BDF8", "blue": "#38BDF8", "cyan": "#22D3EE",
        "yellow": "#FDE047", "gold": "#FBBF24", "white": "#FFFFFF",
        "pink": "#FB7185", "rose": "#F43F5E", "red": "#EF4444",
        "green": "#4ADE80", "emerald": "#34D399", "orange": "#FB923C",
        "purple": "#A855F7", "dark": "#0F172A", "black": "#0F172A",
    }
    if hexes:
        if len(hexes) >= 2:
            cfg["captionColor"] = hexes[0].upper()
            cfg["captionHighlightColor"] = hexes[1].upper()
            changes.append(f"text {hexes[0].upper()}, highlight {hexes[1].upper()}")
        elif "highlight" in txt:
            cfg["captionHighlightColor"] = hexes[0].upper()
            changes.append(f"highlight {hexes[0].upper()}")
        elif "background" in txt or "backdrop" in txt or "pill" in txt:
            cfg["captionBgColor"] = hexes[0].upper()
            changes.append(f"backdrop {hexes[0].upper()}")
        else:
            cfg["captionColor"] = hexes[0].upper()
            changes.append(f"text {hexes[0].upper()}")
    else:
        for cname, chex in color_names.items():
            if f"{cname} text" in txt or f"in {cname}" in txt:
                cfg["captionColor"] = chex
                changes.append(f"{cname} caption text")
            if f"{cname} highlight" in txt:
                cfg["captionHighlightColor"] = chex
                changes.append(f"{cname} highlight")

    if "no background" in txt or "no backdrop" in txt or "transparent caption" in txt:
        cfg["captionBgColor"] = "none"
        changes.append("transparent caption backdrop")
    if any(k in txt for k in ["large caption", "big caption", "big text", "large text"]):
        cfg["captionFontSize"] = "large"
        changes.append("large caption font")
    elif any(k in txt for k in ["small caption", "tiny caption", "small text"]):
        cfg["captionFontSize"] = "small"
        changes.append("small caption font")
    if any(k in txt for k in ["top caption", "at top", "on top"]):
        cfg["captionPosition"] = "top"
        changes.append("top caption position")
    elif any(k in txt for k in ["middle caption", "center caption", "in middle", "in center"]):
        cfg["captionPosition"] = "middle"
        changes.append("middle caption position")
    elif any(k in txt for k in ["bottom caption", "at bottom"]):
        cfg["captionPosition"] = "bottom"
        changes.append("bottom caption position")

    # Music tracks
    if any(k in txt for k in ["no music", "mute music", "voice only", "without music", "silent bgm", "remove music"]):
        cfg["musicTrack"] = "none"; changes.append("removed background music")
    elif any(k in txt for k in ["festive", "upbeat", "energetic", "party", "fast music", "celebration", "happy"]):
        cfg["musicTrack"] = "upbeat_festive"; changes.append("Upbeat Festive music")
    elif any(k in txt for k in ["lofi", "lo-fi", "calm", "soft", "chill", "relaxing", "peaceful", "gentle"]):
        cfg["musicTrack"] = "calm_lofi"; changes.append("Calm Lo-Fi music")
    elif any(k in txt for k in ["sitar", "traditional", "indian", "desi", "classical", "tabla"]):
        cfg["musicTrack"] = "traditional_sitar"; changes.append("Traditional Kitchen music")
    elif any(k in txt for k in ["acoustic", "warm guitar", "warm music"]):
        cfg["musicTrack"] = "warm_acoustic"; changes.append("Warm Acoustic music")

    # Caption styles
    if any(k in txt for k in ["no caption", "hide caption", "remove caption", "without caption"]):
        cfg["addCaptions"] = False; changes.append("captions turned off")
    elif any(k in txt for k in ["add caption", "show caption", "with caption", "enable caption", "turn on caption"]):
        cfg["addCaptions"] = True; changes.append("captions enabled")

    if any(k in txt for k in ["neon", "green caption", "glow", "cyber"]):
        cfg["captionStyle"] = "neon_pop"; cfg["addCaptions"] = True; changes.append("Neon Pop captions")
    elif any(k in txt for k in ["clean pill", "dark pill", "black box", "pill caption"]):
        cfg["captionStyle"] = "clean_pill"; cfg["addCaptions"] = True; changes.append("Clean Pill captions")
    elif any(k in txt for k in ["classic white", "white caption", "minimal caption", "simple white", "elegant text"]):
        cfg["captionStyle"] = "classic_white"; cfg["addCaptions"] = True; changes.append("Classic White captions")
    elif any(k in txt for k in ["terracotta", "orange caption", "orange pill"]):
        cfg["captionStyle"] = "terracotta_bold"; cfg["addCaptions"] = True; changes.append("Terracotta Bold captions")
    elif any(k in txt for k in ["gold", "karaoke", "yellow"]):
        cfg["captionStyle"] = "karaoke_gold"; cfg["addCaptions"] = True; changes.append("Karaoke Gold captions")

    # Color looks
    if any(k in txt for k in ["vintage", "retro", "old", "purana", "nostalgic", "film"]):
        cfg["colorLook"] = "vintage_film"; changes.append("Vintage Film look")
    elif any(k in txt for k in ["vibrant", "punchy", "colorful", "bright colors", "pop"]):
        cfg["colorLook"] = "vibrant_pop"; changes.append("Vibrant Pop colors")
    elif any(k in txt for k in ["cinematic", "moody", "dramatic", "dark look"]):
        cfg["colorLook"] = "cinematic"; changes.append("Cinematic Moody look")
    elif any(k in txt for k in ["crisp", "bright", "clean look", "fresh"]):
        cfg["colorLook"] = "crisp_bright"; changes.append("Crisp Bright look")
    elif any(k in txt for k in ["golden", "warm look", "cozy"]):
        cfg["colorLook"] = "warm_golden"; changes.append("Warm Golden look")

    # Transitions
    if "zoom" in txt:
        cfg["transition"] = "zoomin"; changes.append("Zoom-In transitions")
    elif any(k in txt for k in ["slide up", "slideup"]):
        cfg["transition"] = "slideup"; changes.append("Slide-Up transitions")
    elif any(k in txt for k in ["smooth", "slide left"]):
        cfg["transition"] = "smoothleft"; changes.append("Smooth-Left transitions")
    elif "wipe" in txt:
        cfg["transition"] = "wipeleft"; changes.append("Wipe transitions")
    elif "circle" in txt:
        cfg["transition"] = "circleopen"; changes.append("Circle-Open transitions")
    elif "dissolve" in txt:
        cfg["transition"] = "dissolve"; changes.append("Dissolve transitions")
    elif "fade" in txt:
        cfg["transition"] = "fade"; changes.append("Fade transitions")
    elif any(k in txt for k in ["mix transition", "auto transition", "variety"]):
        cfg["transition"] = "auto_mix"; changes.append("Auto-Mix transitions")

    # Pacing & speed
    if any(k in txt for k in ["fast", "quick", "snappy", "speed up", "tezi", "jaldi"]):
        cfg["clipDuration"] = 2.0
        cfg["speed"] = 1.15
        changes.append("fast 1.15x snappy pacing (2.0s clips)")
    elif any(k in txt for k in ["slow", "relaxed", "aaram", "longer clips"]):
        cfg["clipDuration"] = 4.0
        cfg["speed"] = 0.90
        changes.append("relaxed 0.9x slow pacing (4.0s clips)")
    elif any(k in txt for k in ["normal speed", "medium pace"]):
        cfg["clipDuration"] = 3.0
        cfg["speed"] = 1.0
        changes.append("normal 1.0x pacing (3.0s clips)")

    # Format
    if any(k in txt for k in ["horizontal", "youtube", "landscape", "16:9", "wide"]):
        cfg["format"] = "HORIZONTAL_16_9"; changes.append("16:9 YouTube Horizontal")
    elif any(k in txt for k in ["vertical", "reel", "reels", "shorts", "instagram", "9:16"]):
        cfg["format"] = "VERTICAL_9_16"; changes.append("9:16 Vertical Reel")

    # Step badges / Outro
    if any(k in txt for k in ["hide step", "no step", "remove step"]):
        cfg["showStepBadges"] = False; changes.append("step badges hidden")
    elif any(k in txt for k in ["show step", "with step"]):
        cfg["showStepBadges"] = True; changes.append("step badges shown")

    if any(k in txt for k in ["no outro", "hide outro", "remove outro"]):
        cfg["showOutro"] = False; changes.append("outro hidden")

    # Optional title extraction: e.g. title "Gajar Ka Halwa" or titled Gajar Halwa
    m_title = re.search(r'(?:title|named|call it)\s+["\']([^"\']{2,45})["\']', command or "", re.IGNORECASE)
    if m_title:
        cfg["title"] = m_title.group(1).strip()
        changes.append(f"title '{cfg['title']}'")

    # Clip selection by numbers ("clips 1 and 3", "first 3 clips", "all clips")
    selected_ids = None
    if available_clips:
        nums = [int(n) for n in re.findall(r'\b(\d+)\b', txt) if 1 <= int(n) <= len(available_clips)]
        if "all clip" in txt:
            selected_ids = [c.get("id") for c in available_clips[:6] if c.get("id")]
            changes.append(f"selected {len(selected_ids)} clips")
        elif "first" in txt and nums:
            n_first = max(1, min(len(available_clips), nums[0]))
            selected_ids = [c.get("id") for c in available_clips[:n_first] if c.get("id")]
            changes.append(f"selected first {n_first} clips")
        elif any(w in txt for w in ["clip", "clips", "video", "videos"]) and nums:
            picked = []
            for n in nums:
                cid = available_clips[n - 1].get("id")
                if cid and cid not in picked:
                    picked.append(cid)
            if picked:
                selected_ids = picked
                changes.append(f"selected clips {', '.join(str(x) for x in nums)}")

    should_edit = not any(q in txt for q in ["what options", "what styles", "help", "list options"])
    if not changes:
        reply = "Namaste Nani! I am updating and rendering your cooking video with your current clips and AI polish right away."
    else:
        reply = "Done, Nani! I applied " + ", ".join(changes) + " and started creating your video."

    return {
        "appliedConfig": cfg,
        "selectedClipIds": selected_ids,
        "shouldExecuteEdit": should_edit,
        "assistantReply": reply,
    }


def parse_video_chat_command(command: str, available_clips: list, current_config: dict) -> dict:
    """Parse Nani's natural voice/text video-editing command using deterministic rules + local Ollama refinement."""
    result = _deterministic_command_parse(command, available_clips, current_config)

    # Optionally refine style/title/reply via local Ollama (qwen3:4b) with fast 4s timeout
    try:
        clip_summary = [{"index": i + 1, "id": c.get("id"), "title": c.get("title")} for i, c in enumerate(available_clips[:12])]
        sys_msg = (
            "You are Nani's friendly AI Video Editor assistant. Update video editor settings from the user's request.\n"
            "Valid captionStyle: karaoke_gold, clean_pill, neon_pop, classic_white, terracotta_bold.\n"
            "Valid musicTrack: warm_acoustic, upbeat_festive, calm_lofi, traditional_sitar, none.\n"
            "Valid colorLook: warm_golden, vibrant_pop, vintage_film, crisp_bright, cinematic.\n"
            "Valid transition: auto_mix, zoomin, smoothleft, slideup, dissolve, fade, wipeleft, circleopen.\n"
            "Valid format: VERTICAL_9_16, HORIZONTAL_16_9.\n"
            "Respond ONLY with JSON keys you want to change plus 'assistantReply' (warm, clear, <= 25 words for an elderly cook) and boolean 'shouldExecuteEdit'."
        )
        user_msg = f"Command: {command}\nCurrent config: {json.dumps(result['appliedConfig'])}\nClips: {json.dumps(clip_summary)}"
        payload = {
            "model": "qwen3:4b",
            "think": False,
            "messages": [
                {"role": "system", "content": sys_msg},
                {"role": "user", "content": user_msg},
            ],
            "stream": False,
            "options": {"temperature": 0.2},
        }
        req = urllib.request.Request(
            "http://localhost:11434/api/chat",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        resp = json.loads(urllib.request.urlopen(req, timeout=4.5).read().decode("utf-8"))
        txt = resp.get("message", {}).get("content", "")
        txt = re.sub(r"<think>.*?</think>", "", txt, flags=re.DOTALL).strip()
        m = re.search(r"\{.*\}", txt, re.DOTALL)
        if m:
            parsed = json.loads(m.group(0))
            cfg = result["appliedConfig"]
            if parsed.get("captionStyle") in {"karaoke_gold", "clean_pill", "neon_pop", "classic_white", "terracotta_bold"}:
                cfg["captionStyle"] = parsed["captionStyle"]
            if parsed.get("musicTrack") in {"warm_acoustic", "upbeat_festive", "calm_lofi", "traditional_sitar", "none"}:
                cfg["musicTrack"] = parsed["musicTrack"]
            if parsed.get("colorLook") in {"warm_golden", "vibrant_pop", "vintage_film", "crisp_bright", "cinematic"}:
                cfg["colorLook"] = parsed["colorLook"]
            if parsed.get("transition") in {"auto_mix", "zoomin", "smoothleft", "slideup", "dissolve", "fade", "wipeleft", "circleopen"}:
                cfg["transition"] = parsed["transition"]
            if parsed.get("format") in {"VERTICAL_9_16", "HORIZONTAL_16_9"}:
                cfg["format"] = parsed["format"]
            if isinstance(parsed.get("title"), str) and 2 <= len(parsed["title"].strip()) <= 50:
                cfg["title"] = parsed["title"].strip()
            if isinstance(parsed.get("assistantReply"), str) and parsed["assistantReply"].strip():
                result["assistantReply"] = parsed["assistantReply"].strip()
            if isinstance(parsed.get("shouldExecuteEdit"), bool):
                result["shouldExecuteEdit"] = parsed["shouldExecuteEdit"]
    except Exception:
        pass

    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--parse-command-b64", default="")
    args = parser.parse_args()
    if args.parse_command_b64:
        inp = json.loads(base64.b64decode(args.parse_command_b64).decode("utf-8"))
        out = parse_video_chat_command(
            inp.get("command", ""),
            inp.get("availableClips", []),
            inp.get("currentConfig", {}),
        )
        print("AI_COMMAND_JSON:" + json.dumps(out))



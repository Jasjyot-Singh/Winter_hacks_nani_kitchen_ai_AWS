"""
Style Library & Restraint Rules for the Nani's Kitchen AI video editor.

Single source of truth for every creative choice the AI Director can make:
fonts, caption themes, caption animations, transitions, colour grades, music moods
and background VFX. `build_style_plan()` turns a vibe analysis (from
video_understanding.analyze_vibe) plus any explicit user choices into a concrete,
*restrained* plan: one caption font, at most two caption animations, mostly hard
cuts with designed transitions only at story-section changes, at most one music
change, and subtle VFX. Explicit user values always win over AI choices.
"""
from __future__ import annotations

import os

FONTS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "remotion-studio", "public", "fonts"))

# key -> css family (name registered in Remotion), file in public/fonts, ASS family name, character
FONTS = {
    "montserrat": {"family": "Montserrat", "file": "Montserrat.ttf", "weight": 800, "feel": "modern clean"},
    "poppins": {"family": "Poppins", "file": "Poppins-Bold.ttf", "weight": 700, "feel": "friendly modern"},
    "bebas": {"family": "Bebas Neue", "file": "BebasNeue.ttf", "weight": 400, "feel": "bold headline caps"},
    "anton": {"family": "Anton", "file": "Anton.ttf", "weight": 400, "feel": "impact headline"},
    "playfair": {"family": "Playfair Display", "file": "PlayfairDisplay.ttf", "weight": 700, "feel": "elegant serif"},
    "playfair_italic": {"family": "Playfair Display Italic", "file": "PlayfairDisplay-Italic.ttf", "weight": 600, "feel": "elegant italic"},
    "dm_serif": {"family": "DM Serif Display", "file": "DMSerifDisplay.ttf", "weight": 400, "feel": "warm editorial serif"},
    "caveat": {"family": "Caveat", "file": "Caveat.ttf", "weight": 700, "feel": "handwritten warm"},
    "nunito": {"family": "Nunito", "file": "Nunito.ttf", "weight": 800, "feel": "rounded soft"},
    "oswald": {"family": "Oswald", "file": "Oswald.ttf", "weight": 600, "feel": "condensed punchy"},
    "lora": {"family": "Lora", "file": "Lora.ttf", "weight": 600, "feel": "classic book serif"},
    "baloo": {"family": "Baloo 2", "file": "Baloo2.ttf", "weight": 700, "feel": "desi friendly (Devanagari)"},
    "mukta": {"family": "Mukta", "file": "Mukta-Bold.ttf", "weight": 700, "feel": "clean (Devanagari)"},
    "kalam": {"family": "Kalam", "file": "Kalam-Bold.ttf", "weight": 700, "feel": "handwritten (Devanagari)"},
    "fredoka": {"family": "Fredoka", "file": "Fredoka.ttf", "weight": 600, "feel": "bubbly playful"},
}
DEVANAGARI_FONTS = {"baloo", "mukta", "kalam"}

# Fonts fetched from Google Fonts by the chat director are registered here (see font_fetcher.py) and become normal options.
EXTRA_FONTS_FILE = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "local-storage", "fonts_extra.json"))


def _load_extra_fonts():
    try:
        import json as _json
        with open(EXTRA_FONTS_FILE, encoding="utf-8") as fh:
            for key, meta in (_json.load(fh) or {}).items():
                if key not in FONTS and os.path.exists(os.path.join(FONTS_DIR, meta.get("file", ""))):
                    FONTS[key] = meta
    except Exception:  # noqa: BLE001
        pass


_load_extra_fonts()

# Caption themes. bg: none | pill | box | word_box | paper | glass
CAPTION_STYLES = {
    # legacy keys (kept so existing UI presets keep working)
    "karaoke_gold": {"label": "Karaoke Gold", "font": "montserrat", "text": "#FFFFFF", "highlight": "#FBBF24", "bg": "pill", "bgColor": "rgba(15,23,42,0.72)", "stroke": 0, "shadow": True, "upper": False},
    "clean_pill": {"label": "Clean Pill", "font": "poppins", "text": "#FFFFFF", "highlight": "#38BDF8", "bg": "pill", "bgColor": "rgba(15,23,42,0.85)", "stroke": 0, "shadow": False, "upper": False},
    "neon_pop": {"label": "Neon Pop", "font": "montserrat", "text": "#A3FF33", "highlight": "#22D3EE", "bg": "none", "bgColor": "rgba(9,13,22,0.75)", "stroke": 4, "shadow": True, "upper": True, "glow": True},
    "classic_white": {"label": "Classic White", "font": "lora", "text": "#FFFFFF", "highlight": "#FDBA74", "bg": "none", "bgColor": "rgba(15,23,42,0.45)", "stroke": 3, "shadow": True, "upper": False},
    "terracotta_bold": {"label": "Terracotta Bold", "font": "poppins", "text": "#FFFFFF", "highlight": "#FDE047", "bg": "pill", "bgColor": "rgba(234,88,12,0.88)", "stroke": 0, "shadow": True, "upper": False},
    # new themes
    "minimal_clean": {"label": "Minimal Clean", "font": "poppins", "text": "#FFFFFF", "highlight": "#FFFFFF", "bg": "none", "bgColor": "", "stroke": 0, "shadow": True, "upper": False},
    "bold_outline": {"label": "Bold Outline", "font": "montserrat", "text": "#FFFFFF", "highlight": "#FACC15", "bg": "none", "bgColor": "", "stroke": 6, "shadow": True, "upper": True},
    "highlight_box": {"label": "Highlight Box", "font": "montserrat", "text": "#FFFFFF", "highlight": "#111827", "bg": "word_box", "bgColor": "#FACC15", "stroke": 4, "shadow": True, "upper": True},
    "elegant_serif": {"label": "Elegant Serif", "font": "playfair", "text": "#FFF8EE", "highlight": "#F5C16C", "bg": "none", "bgColor": "", "stroke": 0, "shadow": True, "upper": False},
    "handwritten_warm": {"label": "Handwritten Warm", "font": "caveat", "text": "#FFF7E6", "highlight": "#FDBA74", "bg": "none", "bgColor": "", "stroke": 0, "shadow": True, "upper": False, "sizeBoost": 1.25},
    "festive_gold": {"label": "Festive Gold", "font": "dm_serif", "text": "#FFF4D6", "highlight": "#F6C453", "bg": "none", "bgColor": "", "stroke": 0, "shadow": True, "upper": False, "gradient": "linear-gradient(180deg,#FFF1C1 0%,#F6C453 55%,#C98A1B 100%)"},
    "glass_frost": {"label": "Frosted Glass", "font": "poppins", "text": "#FFFFFF", "highlight": "#FDE68A", "bg": "glass", "bgColor": "rgba(255,255,255,0.16)", "stroke": 0, "shadow": False, "upper": False},
    "paper_label": {"label": "Paper Label", "font": "nunito", "text": "#3B2A1A", "highlight": "#C2410C", "bg": "paper", "bgColor": "#FBF3E4", "stroke": 0, "shadow": False, "upper": False},
    "cinema_subtitle": {"label": "Cinema Subtitle", "font": "lora", "text": "#F8FAFC", "highlight": "#F8FAFC", "bg": "none", "bgColor": "", "stroke": 2, "shadow": True, "upper": False, "sizeScale": 0.86},
    "bubbly_fun": {"label": "Bubbly Fun", "font": "fredoka", "text": "#FFFFFF", "highlight": "#FB7185", "bg": "none", "bgColor": "", "stroke": 5, "shadow": True, "upper": False, "strokeColor": "#7C2D12"},
    "desi_warm": {"label": "Desi Warm", "font": "baloo", "text": "#FFFFFF", "highlight": "#FBBF24", "bg": "pill", "bgColor": "rgba(124,45,18,0.80)", "stroke": 0, "shadow": True, "upper": False},
    "headline_impact": {"label": "Headline Impact", "font": "anton", "text": "#FFFFFF", "highlight": "#F97316", "bg": "none", "bgColor": "", "stroke": 5, "shadow": True, "upper": True},
}

CAPTION_ANIMATIONS = {
    "karaoke_pop": "Active word highlight + gentle pop",
    "word_pop": "Each word pops in as it is spoken",
    "highlight_sweep": "A highlight box glides from word to word",
    "fade_soft": "Phrase fades softly in and out (classy)",
    "rise_mask": "Phrase rises up from a mask",
    "blur_in": "Phrase un-blurs into focus",
    "bounce_up": "Phrase bounces up",
    "slide_in": "Phrase slides in from the side",
    "zoom_punch": "Phrase punches in with a zoom",
    "typewriter": "Words type on in sync with speech",
    "glow_pulse": "Soft glow on the active word",
    "word_flash": "One or two big words at a time",
}

# FFmpeg 7+/9 xfade transitions grouped by character ("cut" = hard cut).
TRANSITION_FAMILIES = {
    "subtle": ["cut", "fade", "dissolve", "fadefast"],
    "smooth": ["smoothleft", "smoothright", "smoothup", "slideleft", "slideup", "coverleft", "revealleft"],
    "energetic": ["zoomin", "hlwind", "squeezeh", "wipeleft", "hblur", "slideleft"],
    "dramatic": ["fadeblack", "fadewhite", "radial", "circleclose", "diagtl"],
    "playful": ["circleopen", "vertopen", "horzopen", "squeezev", "circleclose", "slideup"],
}
ALL_TRANSITIONS = sorted({t for fam in TRANSITION_FAMILIES.values() for t in fam} | {
    "wiperight", "wipeup", "wipedown", "slideright", "slidedown", "smoothdown", "circlecrop", "distance",
    "fadegrays", "vertclose", "horzclose", "diagtr", "diagbl", "diagbr", "hlslice", "hrslice", "vuslice",
    "vdslice", "wipetl", "wipetr", "wipebl", "wipebr", "fadeslow", "hrwind", "vuwind", "vdwind",
    "coverright", "coverup", "coverdown", "revealright", "revealup", "revealdown",
})
TRANSITION_DURATION = {"cut": 0.0, "fadefast": 0.18, "fade": 0.32, "dissolve": 0.36, "fadeblack": 0.45, "fadewhite": 0.40, "fadeslow": 0.6}
DEFAULT_TRANSITION_DUR = 0.30

# Colour grades (FFmpeg eq / colorbalance / curves); all deliberately gentle.
COLOR_LOOKS = {
    "natural_true": {"label": "Natural True", "contrast": 1.04, "saturation": 1.06, "brightness": 0.01, "extra": ""},
    "warm_golden": {"label": "Warm Golden Kitchen", "contrast": 1.08, "saturation": 1.16, "brightness": 0.02, "extra": ",colorbalance=rs=.04:gs=.02:bs=-.04"},
    "golden_hour": {"label": "Golden Hour", "contrast": 1.06, "saturation": 1.12, "brightness": 0.03, "extra": ",colorbalance=rs=.06:gs=.03:bs=-.06:rh=.03:bh=-.03"},
    "vibrant_pop": {"label": "Vibrant Reels Pop", "contrast": 1.12, "saturation": 1.28, "brightness": 0.02, "extra": ""},
    "crisp_bright": {"label": "Crisp & Bright", "contrast": 1.06, "saturation": 1.10, "brightness": 0.04, "extra": ""},
    "soft_pastel": {"label": "Soft Pastel", "contrast": 0.96, "saturation": 0.92, "brightness": 0.05, "extra": ",colorbalance=rh=.02:bh=.03"},
    "teal_orange": {"label": "Teal & Orange Cinematic", "contrast": 1.10, "saturation": 1.08, "brightness": 0.0, "extra": ",colorbalance=rs=-.04:bs=.05:rh=.05:bh=-.05"},
    "cinematic": {"label": "Cinematic Moody", "contrast": 1.15, "saturation": 0.92, "brightness": -0.02, "extra": ",colorbalance=rs=-.02:bs=.04"},
    "moody_dark": {"label": "Moody Dark", "contrast": 1.18, "saturation": 0.86, "brightness": -0.04, "extra": ",colorbalance=bs=.03:bm=.02"},
    "vintage_film": {"label": "Nani's Vintage Film", "contrast": 1.05, "saturation": 0.80, "brightness": -0.01, "extra": ",colorbalance=rs=.05:gs=.02:bs=-.07"},
    "festive_glow": {"label": "Festive Glow", "contrast": 1.08, "saturation": 1.20, "brightness": 0.03, "extra": ",colorbalance=rs=.05:gs=.01:bs=-.03:rh=.04"},
}

# Music moods synthesised by bgm_gen (or picked from local-storage/music/<mood>/ if the user supplies tracks).
MUSIC_MOODS = {
    "jolly": {"label": "Jolly & Happy", "bpm": 118.0},
    "piano_calm": {"label": "Calm Piano", "bpm": 76.0},
    "sad_emotional": {"label": "Emotional / Nostalgic Piano", "bpm": 66.0},
    "warm_acoustic": {"label": "Warm Acoustic", "bpm": 100.0},
    "upbeat_festive": {"label": "Upbeat Festive", "bpm": 126.0},
    "calm_lofi": {"label": "Calm Lo-Fi", "bpm": 84.0},
    "cinematic": {"label": "Cinematic Swell", "bpm": 80.0},
    "traditional_sitar": {"label": "Traditional Indian", "bpm": 96.0},
    "christmas_bells": {"label": "Winter / Christmas Bells", "bpm": 104.0},
    "none": {"label": "No Music (Voice Only)", "bpm": 100.0},
}
LEGACY_MUSIC_ALIASES = {"kitchen": "warm_acoustic", "festive": "upbeat_festive", "lofi": "calm_lofi", "piano": "piano_calm", "sad": "sad_emotional", "happy": "jolly"}

PARTICLES = {"none", "steam", "bokeh", "snow", "sparkle"}
VFX_LEVELS = ("none", "subtle", "medium")

SECTION_KEYS = ("HOOK", "PROCESS", "FUN", "PAYOFF")


def stage_to_section(stage: str) -> str:
    st = (stage or "").upper()
    if "HOOK" in st:
        return "HOOK"
    if "FUNNY" in st or "JOKE" in st or "MOMENT" in st:
        return "FUN"
    if "REVEAL" in st or "REACTION" in st or "PAYOFF" in st or "SHOWCASE" in st or "TASTE" in st:
        return "PAYOFF"
    return "PROCESS"


def is_auto(v) -> bool:
    return v is None or str(v).strip().lower() in ("", "auto", "auto_mix", "ai", "ai_auto")


def _pick(value, allowed, fallback):
    v = (str(value).strip().lower() if value is not None else "")
    return v if v in allowed else fallback


def default_vibe() -> dict:
    return {
        "mood": "warm",
        "energy": "medium",
        "captionStyle": "karaoke_gold",
        "captionAnimation": "karaoke_pop",
        "accentAnimation": "word_pop",
        "titleFont": "dm_serif",
        "colorLook": "warm_golden",
        "transitionFamily": "smooth",
        "sectionTransition": "dissolve",
        "music": {"HOOK": "warm_acoustic", "PROCESS": "warm_acoustic", "FUN": "jolly", "PAYOFF": "warm_acoustic"},
        "particles": "none",
        "vfxLevel": "subtle",
        "reason": "default warm home-kitchen look",
    }


def resolve_caption_theme(style_key: str, cfg: dict, language: str = "en") -> dict:
    """Merge a caption theme with explicit user colour/size/position overrides into a render-ready dict."""
    base = dict(CAPTION_STYLES.get(style_key) or CAPTION_STYLES["karaoke_gold"])
    base["key"] = style_key if style_key in CAPTION_STYLES else "karaoke_gold"
    font_key = cfg.get("captionFont") if not is_auto(cfg.get("captionFont")) else base["font"]
    if font_key not in FONTS:
        font_key = base["font"]
    # Hindi / Marathi Devanagari captions need a Devanagari-capable font
    if (language or "en").lower() in ("hi", "mr") and font_key not in DEVANAGARI_FONTS:
        font_key = "baloo"
    base["font"] = font_key
    base["fontFamily"] = FONTS[font_key]["family"]
    base["fontWeight"] = FONTS[font_key]["weight"]
    if cfg.get("captionColor"):
        base["text"] = str(cfg["captionColor"])
    if cfg.get("captionHighlightColor"):
        base["highlight"] = str(cfg["captionHighlightColor"])
    bg_raw = str(cfg.get("captionBgColor") or "").strip()
    if bg_raw.lower() == "none":
        base["bg"] = "none"
    elif bg_raw:
        base["bg"] = "pill" if base["bg"] in ("none", "word_box") else base["bg"]
        base["bgColor"] = bg_raw
    return base


def build_style_plan(vibe: dict | None, cfg: dict, fmt: str, language: str = "en") -> dict:
    """
    Combine AI vibe analysis with explicit user settings into one restrained, render-ready plan.
    Explicit (non-auto) user values always win.
    """
    v = dict(default_vibe())
    if vibe:
        v.update({k: val for k, val in vibe.items() if val not in (None, "")})
        if isinstance(vibe.get("music"), dict):
            mv = dict(default_vibe()["music"])
            mv.update(vibe["music"])
            v["music"] = mv

    cap_style = cfg.get("captionStyle")
    cap_style = cap_style if (not is_auto(cap_style) and cap_style in CAPTION_STYLES) else _pick(v.get("captionStyle"), CAPTION_STYLES, "karaoke_gold")

    anim = cfg.get("captionAnimation")
    anim = anim if (not is_auto(anim) and anim in CAPTION_ANIMATIONS) else _pick(v.get("captionAnimation"), CAPTION_ANIMATIONS, "karaoke_pop")
    accent_anim = _pick(v.get("accentAnimation"), CAPTION_ANIMATIONS, anim)
    if not is_auto(cfg.get("captionAnimation")):
        accent_anim = anim  # user picked one animation: use it everywhere

    look = cfg.get("colorLook")
    look = look if (not is_auto(look) and look in COLOR_LOOKS) else _pick(v.get("colorLook"), COLOR_LOOKS, "warm_golden")

    # Transitions: explicit single transition, else family-based with section-change accents.
    trans_pref = str(cfg.get("transition") or "auto").strip().lower()
    family = _pick(v.get("transitionFamily"), TRANSITION_FAMILIES, "smooth")
    section_trans = _pick(v.get("sectionTransition"), ALL_TRANSITIONS, "dissolve")
    if section_trans == "cut":
        section_trans = "dissolve"
    fixed_transition = trans_pref if (not is_auto(trans_pref) and (trans_pref in ALL_TRANSITIONS)) else None

    # Music: explicit track = whole video; auto = per-section moods with at most one change.
    music_pref = str(cfg.get("musicTrack") or "auto").strip().lower()
    music_pref = LEGACY_MUSIC_ALIASES.get(music_pref, music_pref)
    if not is_auto(music_pref) and music_pref in MUSIC_MOODS:
        music_by_section = {k: music_pref for k in SECTION_KEYS}
        music_source = "user"
    else:
        raw = v.get("music") or {}
        music_by_section = {k: _pick(LEGACY_MUSIC_ALIASES.get(str(raw.get(k, "")).lower(), raw.get(k)), MUSIC_MOODS, "warm_acoustic") for k in SECTION_KEYS}
        # Restraint: never use more than 2 distinct moods in one short video
        distinct = []
        for k in SECTION_KEYS:
            if music_by_section[k] not in distinct:
                distinct.append(music_by_section[k])
        if len(distinct) > 2:
            keep = {music_by_section["PROCESS"], music_by_section["PAYOFF"]}
            for k in SECTION_KEYS:
                if music_by_section[k] not in keep:
                    music_by_section[k] = music_by_section["PROCESS"]
        if music_by_section["HOOK"] != music_by_section["PROCESS"]:
            music_by_section["HOOK"] = music_by_section["PROCESS"]  # a hook-only music change feels jumpy
        music_source = "ai"

    vfx_level = _pick(cfg.get("vfxLevel") if not is_auto(cfg.get("vfxLevel")) else v.get("vfxLevel"), set(VFX_LEVELS), "subtle")
    particles = _pick(cfg.get("particles") if not is_auto(cfg.get("particles")) else v.get("particles"), PARTICLES, "none")
    if vfx_level == "none":
        particles = "none"

    title_font = _pick(cfg.get("titleFont") if not is_auto(cfg.get("titleFont")) else v.get("titleFont"), FONTS, "dm_serif")
    if (language or "en").lower() in ("hi", "mr"):
        title_font = "baloo"

    is_vertical = (fmt or "VERTICAL_9_16").upper() == "VERTICAL_9_16"
    base_theme = resolve_caption_theme(cap_style, cfg, language)
    size_key = str(cfg.get("captionFontSize") or "medium").lower()
    size_px = {"small": 38, "medium": 48, "large": 58}.get(size_key, 48) if is_vertical else {"small": 34, "medium": 42, "large": 50}.get(size_key, 42)
    size_px = int(size_px * float(base_theme.get("sizeBoost", 1.0)) * float(base_theme.get("sizeScale", 1.0)))
    position = str(cfg.get("captionPosition") or "bottom").lower()
    if position not in ("top", "middle", "bottom"):
        position = "bottom"

    # Per-section caption themes: same font & colours everywhere (consistency), accent animation for fun/payoff.
    section_styles = {}
    for sec in SECTION_KEYS:
        th = dict(base_theme)
        th["animation"] = accent_anim if sec in ("FUN", "PAYOFF") else anim
        th["fontSizePx"] = size_px
        th["position"] = position
        section_styles[sec] = th

    return {
        "captionStyle": cap_style,
        "captionAnimation": anim,
        "accentAnimation": accent_anim,
        "captionTheme": base_theme,
        "sectionStyles": section_styles,
        "titleFont": title_font,
        "titleFontFamily": FONTS[title_font]["family"],
        "colorLook": look,
        "colorLookParams": COLOR_LOOKS[look],
        "transitionFamily": family,
        "sectionTransition": fixed_transition or section_trans,
        "fixedTransition": fixed_transition,
        "musicBySection": music_by_section,
        "musicSource": music_source,
        "vfxLevel": vfx_level,
        "particles": particles,
        "mood": str(v.get("mood", "warm")),
        "energy": str(v.get("energy", "medium")),
        "reason": str(v.get("reason", ""))[:220],
        "fontSizePx": size_px,
        "captionPosition": position,
    }


def plan_transitions(sections: list, style_plan: dict, energy_scores: list | None = None) -> list:
    """
    Choose one transition per cut. Restraint rule: inside a story section most cuts are hard
    cuts (or a very short fade); the designed transition is used when the section changes.
    `sections` is the per-clip section key list (len = number of clips).
    """
    out = []
    fixed = style_plan.get("fixedTransition")
    family = TRANSITION_FAMILIES.get(style_plan.get("transitionFamily"), TRANSITION_FAMILIES["smooth"])
    section_t = style_plan.get("sectionTransition") or "dissolve"
    soft_inside = "cut" if style_plan.get("energy") in ("high", "medium") else "fadefast"
    for i in range(1, len(sections)):
        if fixed:
            out.append(fixed)
            continue
        if sections[i] != sections[i - 1]:
            out.append(section_t)
        else:
            # every third in-section cut gets a gentle family transition so long edits stay alive
            fam_t = [t for t in family if t != "cut"]
            out.append(fam_t[(i // 3) % len(fam_t)] if (i % 3 == 0 and fam_t) else soft_inside)
    return out


def transition_duration(name: str) -> float:
    return TRANSITION_DURATION.get(name, DEFAULT_TRANSITION_DUR)


def library_summary_for_llm() -> dict:
    """Compact enum lists given to the vibe-analysis LLM so it can only choose valid options."""
    return {
        "captionStyle": {k: v["label"] for k, v in CAPTION_STYLES.items()},
        "captionAnimation": CAPTION_ANIMATIONS,
        "titleFont": {k: v["feel"] for k, v in FONTS.items()},
        "colorLook": {k: v["label"] for k, v in COLOR_LOOKS.items()},
        "transitionFamily": {k: ", ".join(v) for k, v in TRANSITION_FAMILIES.items()},
        "sectionTransition": ["dissolve", "fade", "fadeblack", "smoothleft", "slideup", "zoomin", "circleopen", "coverleft", "radial", "fadewhite"],
        "music": {k: v["label"] for k, v in MUSIC_MOODS.items()},
        "particles": sorted(PARTICLES),
        "vfxLevel": list(VFX_LEVELS),
    }

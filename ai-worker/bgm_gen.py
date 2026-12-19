"""
Procedural Music Engine for the Nani's Kitchen AI editor (offline, royalty-free by construction).

Instruments: Karplus-Strong plucked strings (guitar / ukulele / sitar), additive piano,
FM bells, warm pads, electric piano, bass, and a small synthesised drum kit, finished with a
convolution reverb. Each MOOD has its own tempo, chord progression, groove and generated melody.

If you drop licensed tracks into local-storage/music/<mood>/ (mp3/wav/m4a), those are used
instead of synthesis for that mood.

Public API (kept backwards compatible):
  get_track_info(name) -> {key,label,bpm,filename}
  ensure_bgm(bgm_path=None, duration_sec=35, track_name="warm_acoustic") -> {path,bpm,key,label,beats}
  build_music_bed(sections, total_dur, out_path, ffmpeg=None) -> {path, bpm, beats, sections}
  ensure_whoosh_sfx() -> path
"""
from __future__ import annotations

import math
import os
import subprocess
import wave

import numpy as np

try:
    from scipy.signal import lfilter, fftconvolve, butter
except Exception:  # pragma: no cover
    lfilter = fftconvolve = butter = None

SR = 44100
STORAGE = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "local-storage"))
MUSIC_LIB = os.path.join(STORAGE, "music")
CACHE = os.path.join(STORAGE, "cache", "music")

# --------------------------------------------------------------------------------------------
# Music theory helpers
# --------------------------------------------------------------------------------------------
NOTE = {"C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5, "F#": 6, "Gb": 6, "G": 7, "G#": 8, "Ab": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11}
QUALITY = {
    "maj": [0, 4, 7], "min": [0, 3, 7], "maj7": [0, 4, 7, 11], "min7": [0, 3, 7, 10], "7": [0, 4, 7, 10],
    "add9": [0, 4, 7, 14], "min9": [0, 3, 7, 10, 14], "sus2": [0, 2, 7], "6": [0, 4, 7, 9],
}


def midi_hz(m: float) -> float:
    return 440.0 * 2 ** ((m - 69) / 12.0)


def chord_notes(sym: str, octave: int = 4) -> list:
    root = sym[:2] if len(sym) > 1 and sym[1] in "#b" else sym[:1]
    q = sym[len(root):] or "maj"
    q = {"m": "min", "m7": "min7", "M7": "maj7", "m9": "min9"}.get(q, q)
    base = 12 * (octave + 1) + NOTE[root]
    return [base + iv for iv in QUALITY.get(q, QUALITY["maj"])]


MOODS = {
    "jolly": {"label": "Jolly & Happy", "bpm": 118, "prog": ["C", "G", "Am", "F"], "scale": [0, 2, 4, 7, 9], "key": 60,
              "lead": "bell", "comp": "uke_strum", "drums": "pop", "bass": "bounce", "pad": 0.10, "reverb": 0.18},
    "piano_calm": {"label": "Calm Piano", "bpm": 76, "prog": ["Fmaj7", "Am7", "Dm7", "Cadd9"], "scale": [0, 2, 4, 7, 9], "key": 65,
                   "lead": "piano", "comp": "piano_arp", "drums": None, "bass": "soft", "pad": 0.16, "reverb": 0.34},
    "sad_emotional": {"label": "Emotional Piano", "bpm": 66, "prog": ["Am", "F", "C", "G"], "scale": [0, 2, 3, 7, 8], "key": 57,
                      "lead": "piano", "comp": "piano_sparse", "drums": None, "bass": "soft", "pad": 0.26, "reverb": 0.42},
    "warm_acoustic": {"label": "Warm Acoustic", "bpm": 100, "prog": ["G", "D", "Em", "C"], "scale": [0, 2, 4, 7, 9], "key": 67,
                      "lead": "pluck", "comp": "guitar_pick", "drums": "soft", "bass": "roots", "pad": 0.10, "reverb": 0.22},
    "upbeat_festive": {"label": "Upbeat Festive", "bpm": 126, "prog": ["D", "A", "Bm", "G"], "scale": [0, 2, 4, 7, 9], "key": 62,
                       "lead": "bell", "comp": "pluck_8ths", "drums": "four", "bass": "octave", "pad": 0.12, "reverb": 0.20},
    "calm_lofi": {"label": "Calm Lo-Fi", "bpm": 84, "prog": ["Am7", "Dm7", "G7", "Cmaj7"], "scale": [0, 3, 5, 7, 10], "key": 57,
                  "lead": "epiano", "comp": "epiano_chords", "drums": "lofi", "bass": "roots", "pad": 0.08, "reverb": 0.26, "crackle": True},
    "cinematic": {"label": "Cinematic Swell", "bpm": 80, "prog": ["Dm", "Bb", "F", "C"], "scale": [0, 2, 3, 7, 8], "key": 62,
                  "lead": "piano", "comp": "ostinato", "drums": "boom", "bass": "soft", "pad": 0.32, "reverb": 0.45},
    "traditional_sitar": {"label": "Traditional Indian", "bpm": 96, "prog": ["D", "D", "D", "D"], "scale": [0, 2, 4, 6, 7, 9, 11], "key": 62,
                          "lead": "sitar", "comp": "drone", "drums": "tabla", "bass": None, "pad": 0.0, "reverb": 0.28},
    "christmas_bells": {"label": "Winter Bells", "bpm": 104, "prog": ["C", "Am", "F", "G"], "scale": [0, 2, 4, 7, 9], "key": 72,
                        "lead": "bell", "comp": "pizz", "drums": "sleigh", "bass": "roots", "pad": 0.18, "reverb": 0.30},
}
ALIASES = {"kitchen": "warm_acoustic", "festive": "upbeat_festive", "lofi": "calm_lofi", "piano": "piano_calm", "sad": "sad_emotional", "happy": "jolly", "traditional": "traditional_sitar"}

TRACK_METADATA = {k: {"label": v["label"], "bpm": float(v["bpm"]), "filename": f"bgm_{k}.wav"} for k, v in MOODS.items()}
TRACK_METADATA["none"] = {"label": "No Music (Voice Only)", "bpm": 100.0, "filename": None}


def get_track_info(track_name: str) -> dict:
    key = ALIASES.get((track_name or "warm_acoustic").strip().lower(), (track_name or "warm_acoustic").strip().lower())
    if key not in TRACK_METADATA:
        key = "warm_acoustic"
    meta = dict(TRACK_METADATA[key])
    meta["key"] = key
    return meta


# --------------------------------------------------------------------------------------------
# Instruments
# --------------------------------------------------------------------------------------------
def _env(n: int, a: float, d: float, sustain: float = 0.0, rel: float = 0.05) -> np.ndarray:
    t = np.arange(n) / SR
    att = np.clip(t / max(a, 1e-4), 0, 1)
    dec = sustain + (1 - sustain) * np.exp(-t / max(d, 1e-4))
    e = att * dec
    r = int(rel * SR)
    if 0 < r < n:
        e[-r:] *= np.linspace(1, 0, r)
    return e.astype(np.float32)


def ks_pluck(freq: float, dur: float, bright: float = 0.5, decay: float = 0.996, buzz: float = 0.0, seed: int = 0) -> np.ndarray:
    """Karplus-Strong plucked string via an IIR comb (fast with lfilter)."""
    n = int(dur * SR)
    N = max(2, int(SR / freq))
    rng = np.random.default_rng(seed)
    burst = rng.uniform(-1, 1, N).astype(np.float32)
    # brightness: smooth the excitation for darker tones
    if bright < 1.0:
        k = max(1, int((1 - bright) * 6))
        burst = np.convolve(burst, np.ones(k) / k, mode="same")
    x = np.zeros(n, dtype=np.float32)
    x[:N] = burst
    if lfilter is None:
        y = x
    else:
        a = np.zeros(N + 2, dtype=np.float64)
        a[0] = 1.0
        a[N] = -decay * 0.5
        a[N + 1] = -decay * 0.5
        y = lfilter([1.0], a, x).astype(np.float32)
    if buzz > 0:  # sitar-like jawari buzz
        y = np.tanh(y * (1 + 4 * buzz)) * 0.8 + 0.2 * y
    return y * _env(n, 0.002, dur * 0.9, 0.0, 0.03)


def piano(freq: float, dur: float, vel: float = 0.8) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    out = np.zeros(n, dtype=np.float32)
    B = 0.0004  # inharmonicity
    for k, amp in enumerate([1.0, 0.55, 0.32, 0.18, 0.10, 0.06], start=1):
        fk = freq * k * math.sqrt(1 + B * k * k)
        if fk > SR / 2.2:
            break
        out += amp * np.sin(2 * math.pi * fk * t) * np.exp(-t * (1.2 + 0.9 * k) * (freq / 440.0) ** 0.3)
    hammer = np.exp(-t * 90) * 0.15 * np.sin(2 * math.pi * freq * 4.1 * t)
    return ((out + hammer) * vel * _env(n, 0.003, 3.0, 0.0, 0.12)).astype(np.float32)


def epiano(freq: float, dur: float, vel: float = 0.7) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    mod = np.sin(2 * math.pi * freq * 1.0 * t) * 1.2 * np.exp(-t * 4)
    tone = np.sin(2 * math.pi * freq * t + mod) * (1 + 0.12 * np.sin(2 * math.pi * 4.5 * t))
    return (tone * vel * _env(n, 0.004, 1.6, 0.15, 0.15)).astype(np.float32)


def bell(freq: float, dur: float, vel: float = 0.6) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    idx = 3.0 * np.exp(-t * 3.0)
    tone = np.sin(2 * math.pi * freq * t + idx * np.sin(2 * math.pi * freq * 3.5 * t))
    return (tone * vel * _env(n, 0.002, 0.9, 0.0, 0.1)).astype(np.float32)


def pad(freqs: list, dur: float, vel: float = 0.5) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    out = np.zeros(n, dtype=np.float32)
    for f in freqs:
        for det in (-0.12, 0.0, 0.11):
            ff = f * (1 + det / 100.0)
            out += (np.sin(2 * math.pi * ff * t) + 0.35 * np.sin(2 * math.pi * 2 * ff * t) + 0.12 * np.sin(2 * math.pi * 3 * ff * t))
    out /= max(1, len(freqs) * 3)
    a = min(0.9, dur * 0.35)
    return (out * vel * _env(n, a, 99.0, 1.0, min(0.8, dur * 0.3))).astype(np.float32)


def bass_note(freq: float, dur: float, vel: float = 0.8) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    tone = np.sin(2 * math.pi * freq * t) + 0.25 * np.sin(2 * math.pi * 2 * freq * t)
    return (tone * vel * _env(n, 0.006, 0.6, 0.35, 0.06)).astype(np.float32)


def kick(vel: float = 1.0) -> np.ndarray:
    n = int(0.35 * SR)
    t = np.arange(n) / SR
    f = 48 + 90 * np.exp(-t * 28)
    ph = 2 * math.pi * np.cumsum(f) / SR
    return (np.sin(ph) * np.exp(-t * 9) * vel).astype(np.float32)


def snare(vel: float = 0.7, rng=None) -> np.ndarray:
    rng = rng or np.random.default_rng(3)
    n = int(0.22 * SR)
    t = np.arange(n) / SR
    noise = rng.uniform(-1, 1, n) * np.exp(-t * 22)
    tone = np.sin(2 * math.pi * 190 * t) * np.exp(-t * 30)
    return ((0.7 * noise + 0.4 * tone) * vel).astype(np.float32)


def hat(vel: float = 0.25, rng=None, open_: bool = False) -> np.ndarray:
    rng = rng or np.random.default_rng(5)
    n = int((0.18 if open_ else 0.05) * SR)
    t = np.arange(n) / SR
    noise = rng.uniform(-1, 1, n)
    noise = np.append(noise[0], np.diff(noise))  # high-pass
    return (noise * np.exp(-t * (18 if open_ else 70)) * vel).astype(np.float32)


def clap(vel: float = 0.5, rng=None) -> np.ndarray:
    rng = rng or np.random.default_rng(9)
    n = int(0.2 * SR)
    t = np.arange(n) / SR
    env = np.zeros(n)
    for d in (0.0, 0.011, 0.022):
        env += np.exp(-np.clip(t - d, 0, None) * 45) * (t >= d)
    return (rng.uniform(-1, 1, n) * env * 0.5 * vel).astype(np.float32)


def tabla(pitch: float, vel: float = 0.6, dry: bool = False) -> np.ndarray:
    n = int(0.4 * SR)
    t = np.arange(n) / SR
    f = pitch * (1 + 0.25 * np.exp(-t * 30))
    ph = 2 * math.pi * np.cumsum(f) / SR
    body = np.sin(ph) * np.exp(-t * (25 if dry else 7))
    return (body * vel).astype(np.float32)


def _add(buf: np.ndarray, sig: np.ndarray, at: float, gain: float = 1.0, pan: float = 0.0):
    i = int(at * SR)
    if i >= buf.shape[1] or i < 0:
        return
    j = min(buf.shape[1], i + len(sig))
    s = sig[: j - i] * gain
    lg = math.cos((pan + 1) * math.pi / 4)
    rg = math.sin((pan + 1) * math.pi / 4)
    buf[0, i:j] += s * lg * 1.414
    buf[1, i:j] += s * rg * 1.414


def _reverb(stereo: np.ndarray, amount: float, seed: int = 11) -> np.ndarray:
    if amount <= 0 or fftconvolve is None:
        return stereo
    rng = np.random.default_rng(seed)
    n = int(1.8 * SR)
    t = np.arange(n) / SR
    out = np.empty_like(stereo)
    for ch in range(2):
        ir = rng.normal(0, 1, n) * np.exp(-t * 3.2)
        ir[: int(0.012 * SR)] = 0
        ir /= np.sqrt(np.sum(ir ** 2))
        wet = fftconvolve(stereo[ch], ir)[: stereo.shape[1]]
        out[ch] = stereo[ch] * (1 - amount * 0.5) + wet * amount * 0.6
    return out


def _lowpass(stereo: np.ndarray, cutoff: float) -> np.ndarray:
    if butter is None or lfilter is None:
        return stereo
    b, a = butter(2, cutoff / (SR / 2), btype="low")
    return np.stack([lfilter(b, a, stereo[0]), lfilter(b, a, stereo[1])]).astype(np.float32)


# --------------------------------------------------------------------------------------------
# Arranger
# --------------------------------------------------------------------------------------------
def _melody(mood: dict, bars: int, rng) -> list:
    """Generate an original motif-based melody: list of (bar, beat_offset, midi, length_beats)."""
    scale = mood["scale"]
    key = mood["key"]
    motif_len = 4
    motif = [rng.integers(0, len(scale)) for _ in range(motif_len)]
    rhythm_opts = [[0, 1, 2, 3], [0, 1.5, 2, 3], [0, 0.5, 1, 2], [0, 2, 2.5, 3]]
    notes = []
    for b in range(bars):
        if b % 8 in (3, 7):  # breathe: sustained note at phrase ends
            notes.append((b, 0.0, key + scale[motif[0] % len(scale)] + 12 * (motif[0] // len(scale)), 3.5))
            continue
        rhythm = rhythm_opts[(b // 2 + rng.integers(0, 2)) % len(rhythm_opts)]
        var = 0 if b % 4 < 2 else rng.integers(-1, 2)
        for i, beat in enumerate(rhythm):
            deg = int(motif[i % motif_len] + var + (b % 2))
            octv, d = divmod(deg, len(scale))
            notes.append((b, float(beat), key + scale[d] + 12 * octv, 0.9))
    return notes


def render_mood(mood_key: str, duration: float, seed: int = 7) -> tuple[np.ndarray, float, list]:
    """Render `duration` seconds of a mood. Returns (stereo float32 [2,n], bpm, beat_times)."""
    mood = MOODS.get(mood_key, MOODS["warm_acoustic"])
    rng = np.random.default_rng(seed + sum(map(ord, mood_key)))
    bpm = float(mood["bpm"])
    beat = 60.0 / bpm
    bar = 4 * beat
    bars = int(math.ceil((duration + 2.0) / bar))
    n = int((bars * bar + 2.5) * SR)
    buf = np.zeros((2, n), dtype=np.float32)
    drng = np.random.default_rng(21)
    prog = mood["prog"]

    for b in range(bars):
        t0 = b * bar
        ch = chord_notes(prog[b % len(prog)], 3 if mood["comp"] in ("piano_sparse", "ostinato") else 4)
        root = ch[0] - 12
        comp = mood["comp"]
        # --- comping
        if comp == "uke_strum":
            for i, off in enumerate([0, 1, 1.5, 2.5, 3]):
                for k, m in enumerate(ch[:3]):
                    _add(buf, ks_pluck(midi_hz(m + 12), 0.9, 0.8, 0.993, seed=b * 7 + i + k), t0 + off * beat + k * 0.012, 0.16, -0.25)
        elif comp == "guitar_pick":
            pattern = [ch[0] - 12, ch[2], ch[1], ch[2], ch[0], ch[2], ch[1], ch[2]]
            for i, m in enumerate(pattern):
                _add(buf, ks_pluck(midi_hz(m), 1.4, 0.55, 0.996, seed=b * 11 + i), t0 + i * beat / 2, 0.22, -0.3 + 0.08 * (i % 3))
        elif comp == "pluck_8ths":
            for i in range(8):
                m = ch[i % len(ch)] + 12
                _add(buf, ks_pluck(midi_hz(m), 0.5, 0.9, 0.99, seed=b * 13 + i), t0 + i * beat / 2, 0.15, 0.3)
        elif comp == "piano_arp":
            pattern = [ch[0] - 12, ch[0], ch[1], ch[2], ch[-1], ch[2], ch[1], ch[0]]
            for i, m in enumerate(pattern):
                _add(buf, piano(midi_hz(m), 2.2, 0.55 if i else 0.7), t0 + i * beat / 2, 0.30, -0.2 + 0.05 * i)
        elif comp == "piano_sparse":
            _add(buf, piano(midi_hz(ch[0] - 12), 3.5, 0.75), t0, 0.32, -0.2)
            for k, m in enumerate(ch):
                _add(buf, piano(midi_hz(m + 12), 3.0, 0.45), t0 + 2 * beat + k * 0.03, 0.22, 0.15)
        elif comp == "epiano_chords":
            for off in (0, 1.5, 2.75):
                for k, m in enumerate(ch):
                    _add(buf, epiano(midi_hz(m), beat * 1.4, 0.45), t0 + off * beat + k * 0.008, 0.16, -0.1)
        elif comp == "ostinato":
            for i in range(8):
                m = (ch[0] if i % 2 == 0 else ch[2])
                _add(buf, piano(midi_hz(m), 1.2, 0.5), t0 + i * beat / 2, 0.20, -0.15)
        elif comp == "drone":
            sa = mood["key"] - 12
            for k, m in enumerate([sa - 5, sa, sa, sa - 12]):  # Pa Sa Sa Sa(low)
                _add(buf, ks_pluck(midi_hz(m), 2.6, 0.6, 0.9985, buzz=0.5, seed=b * 5 + k), t0 + k * beat, 0.16, -0.35)
        elif comp == "pizz":
            for i, off in enumerate([0, 1, 2, 3]):
                m = ch[i % len(ch)] - 12 if i == 0 else ch[i % len(ch)]
                _add(buf, ks_pluck(midi_hz(m), 0.35, 0.7, 0.985, seed=b * 17 + i), t0 + off * beat, 0.24, -0.2)
        # --- pad
        if mood["pad"] > 0:
            _add(buf, pad([midi_hz(m) for m in ch], bar + 0.6, 0.9), t0, mood["pad"], 0.0)
        # --- bass
        bstyle = mood.get("bass")
        if bstyle == "roots":
            _add(buf, bass_note(midi_hz(root), beat * 1.8), t0, 0.32)
            _add(buf, bass_note(midi_hz(root), beat * 1.6), t0 + 2 * beat, 0.26)
        elif bstyle == "bounce":
            for i, off in enumerate([0, 1.5, 2, 3]):
                _add(buf, bass_note(midi_hz(root + (7 if i == 2 else 0)), beat * 0.8), t0 + off * beat, 0.30)
        elif bstyle == "octave":
            for i in range(8):
                _add(buf, bass_note(midi_hz(root + (12 if i % 2 else 0)), beat * 0.45), t0 + i * beat / 2, 0.26)
        elif bstyle == "soft":
            _add(buf, bass_note(midi_hz(root), bar * 0.95, 0.6), t0, 0.22)
        # --- drums
        dr = mood.get("drums")
        if dr in ("pop", "four", "soft", "lofi"):
            kicks = [0, 2] if dr in ("pop", "lofi", "soft") else [0, 1, 2, 3]
            if dr == "lofi":
                kicks = [0, 2.5]
            for k in kicks:
                _add(buf, kick(0.9 if dr != "soft" else 0.6), t0 + k * beat, 0.42)
            if dr in ("pop", "four"):
                for s in (1, 3):
                    _add(buf, clap(0.7, drng), t0 + s * beat, 0.30, 0.1)
            if dr == "lofi":
                for s in (1, 3):
                    _add(buf, snare(0.55, drng), t0 + s * beat + 0.02, 0.26)
            steps = 8 if dr != "four" else 16
            for i in range(steps):
                off = i * 4 / steps
                if dr == "lofi" and i % 2:
                    off += 0.08  # swing
                _add(buf, hat(0.22 if i % 2 == 0 else 0.14, drng, open_=(dr == "four" and i % 4 == 2)), t0 + off * beat, 0.30 if dr != "soft" else 0.16, 0.35)
        elif dr == "boom" and b % 2 == 0:
            _add(buf, kick(1.0), t0, 0.55)
            _add(buf, tabla(55, 0.8), t0, 0.35)
        elif dr == "tabla":
            sa = midi_hz(mood["key"])
            pattern = [(0, 1.0, False), (0.5, 0.5, True), (1, 0.7, False), (1.75, 0.4, True), (2, 0.9, False), (2.5, 0.5, True), (3, 0.6, False), (3.5, 0.4, True)]
            for off, v, dry in pattern:
                _add(buf, tabla(sa if not dry else sa * 1.5, v, dry), t0 + off * beat, 0.30, 0.2)
                if off in (0, 2):
                    _add(buf, tabla(80, 0.8), t0 + off * beat, 0.32, -0.1)
        elif dr == "sleigh":
            for i in range(8):
                _add(buf, hat(0.35 if i % 2 == 0 else 0.25, drng), t0 + i * beat / 2, 0.30, 0.4)
                _add(buf, bell(midi_hz(96 + (i % 2) * 3), 0.12, 0.12), t0 + i * beat / 2, 0.10, 0.45)
            _add(buf, kick(0.6), t0, 0.30)

    # --- melody (enters after 2 bars so the intro breathes)
    lead = mood.get("lead")
    for b, off, m, ln in _melody(mood, bars, rng):
        if b < 2:
            continue
        at = b * bar + off * beat
        if lead == "bell":
            _add(buf, bell(midi_hz(m + 12), ln * beat + 0.4, 0.5), at, 0.14, 0.25)
        elif lead == "piano":
            _add(buf, piano(midi_hz(m + 12), ln * beat + 1.0, 0.5), at, 0.17, 0.2)
        elif lead == "epiano":
            _add(buf, epiano(midi_hz(m + 12), ln * beat, 0.45), at, 0.14, 0.2)
        elif lead == "sitar":
            _add(buf, ks_pluck(midi_hz(m + 12), ln * beat + 0.6, 0.85, 0.997, buzz=0.9, seed=int(at * 10)), at, 0.22, 0.25)
        else:
            _add(buf, ks_pluck(midi_hz(m + 12), ln * beat + 0.5, 0.75, 0.995, seed=int(at * 10)), at, 0.18, 0.25)

    if mood.get("crackle"):
        cr = np.random.default_rng(31)
        mask = cr.random(n) < 0.0009
        buf += (mask * cr.uniform(-0.5, 0.5, n)).astype(np.float32) * 0.18
        buf = _lowpass(buf, 6500)

    buf = _reverb(buf, mood.get("reverb", 0.2))
    beats = [round(i * beat, 3) for i in range(int(duration / beat) + 1)]
    return buf[:, : int(duration * SR)], bpm, beats


# --------------------------------------------------------------------------------------------
# Library tracks (user supplied) + IO
# --------------------------------------------------------------------------------------------
def _library_track(mood_key: str) -> str | None:
    d = os.path.join(MUSIC_LIB, mood_key)
    if not os.path.isdir(d):
        return None
    files = sorted(f for f in os.listdir(d) if f.lower().endswith((".mp3", ".wav", ".m4a", ".ogg", ".flac")))
    return os.path.join(d, files[0]) if files else None


def _decode(ffmpeg: str, path: str, duration: float) -> np.ndarray | None:
    try:
        proc = subprocess.run(
            [ffmpeg, "-nostdin", "-v", "quiet", "-stream_loop", "-1", "-i", path, "-t", str(duration),
             "-ac", "2", "-ar", str(SR), "-f", "f32le", "pipe:1"],
            capture_output=True, timeout=120,
        )
        y = np.frombuffer(proc.stdout, dtype=np.float32)
        if len(y) < SR:
            return None
        return y.reshape(-1, 2).T.copy()
    except Exception:
        return None


def _normalise(stereo: np.ndarray, target_rms: float = 0.12) -> np.ndarray:
    rms = float(np.sqrt(np.mean(stereo ** 2))) + 1e-9
    out = stereo * (target_rms / rms)
    peak = float(np.max(np.abs(out))) + 1e-9
    if peak > 0.95:
        out *= 0.95 / peak
    return out.astype(np.float32)


def _write_wav(path: str, stereo: np.ndarray):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    pcm = (np.clip(stereo.T, -1, 1) * 32767).astype(np.int16)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())


def _get_mood_audio(mood_key: str, duration: float, ffmpeg: str | None) -> tuple[np.ndarray, float, list, str]:
    lib = _library_track(mood_key) if ffmpeg else None
    if lib:
        y = _decode(ffmpeg, lib, duration)
        if y is not None:
            bpm = float(MOODS.get(mood_key, MOODS["warm_acoustic"])["bpm"])
            return _normalise(y), bpm, [round(i * 60.0 / bpm, 3) for i in range(int(duration * bpm / 60.0) + 1)], f"library:{os.path.basename(lib)}"
    y, bpm, beats = render_mood(mood_key, duration)
    return _normalise(y), bpm, beats, "synth"


def ensure_bgm(bgm_path: str = None, duration_sec: float = 35.0, track_name: str = "warm_acoustic", ffmpeg: str | None = None) -> dict:
    meta = get_track_info(track_name)
    key = meta["key"]
    if key == "none" or not meta["filename"]:
        return {"path": None, "bpm": meta["bpm"], "key": "none", "label": meta["label"], "beats": []}
    bucket = int(math.ceil(max(20.0, duration_sec) / 30.0) * 30)
    path = bgm_path or os.path.join(CACHE, f"{key}_{bucket}s_v2.wav")
    bpm = meta["bpm"]
    beats = [round(i * 60.0 / bpm, 3) for i in range(int(bucket * bpm / 60.0) + 1)]
    if os.path.exists(path) and os.path.getsize(path) > 100_000:
        return {"path": path, "bpm": bpm, "key": key, "label": meta["label"], "beats": beats}
    y, bpm, beats, src = _get_mood_audio(key, float(bucket), ffmpeg)
    fade = int(SR * 1.0)
    y[:, -fade:] *= np.linspace(1, 0, fade, dtype=np.float32)
    _write_wav(path, y)
    return {"path": path, "bpm": bpm, "key": key, "label": meta["label"], "beats": beats, "source": src}


def build_music_bed(sections: list, total_dur: float, out_path: str, ffmpeg: str | None = None, xfade: float = 1.6) -> dict:
    """
    sections: [{"mood": "piano_calm", "start": 0.0, "end": 31.2}, ...] covering the timeline.
    Consecutive sections with the same mood are merged; mood changes get an equal-power crossfade.
    """
    merged = []
    for s in sorted(sections, key=lambda x: x["start"]):
        mood = ALIASES.get(s["mood"], s["mood"])
        if mood not in MOODS and mood != "none":
            mood = "warm_acoustic"
        if merged and merged[-1]["mood"] == mood:
            merged[-1]["end"] = max(merged[-1]["end"], s["end"])
        else:
            merged.append({"mood": mood, "start": float(s["start"]), "end": float(s["end"])})
    if not merged or all(m["mood"] == "none" for m in merged):
        return {"path": None, "bpm": 100.0, "beats": [], "sections": merged}
    merged[0]["start"] = 0.0
    merged[-1]["end"] = max(merged[-1]["end"], total_dur)
    n_total = int((total_dur + 0.5) * SR)
    bed = np.zeros((2, n_total), dtype=np.float32)
    first_bpm, first_beats, sources = None, [], []
    for i, sec in enumerate(merged):
        if sec["mood"] == "none":
            continue
        seg_start = max(0.0, sec["start"] - (xfade / 2 if i > 0 else 0.0))
        seg_end = min(total_dur + 0.5, sec["end"] + (xfade / 2 if i + 1 < len(merged) else 0.5))
        y, bpm, beats, src = _get_mood_audio(sec["mood"], seg_end - seg_start + 0.1, ffmpeg)
        sources.append(f"{sec['mood']}:{src}")
        if first_bpm is None:
            first_bpm, first_beats = bpm, beats
        a = int(seg_start * SR)
        seg = y[:, : max(0, min(y.shape[1], n_total - a))].copy()
        L = seg.shape[1]
        xf = int(xfade * SR)
        if i > 0 and xf < L:
            seg[:, :xf] *= np.sin(np.linspace(0, math.pi / 2, xf, dtype=np.float32))
        if i + 1 < len(merged) and xf < L:
            seg[:, -xf:] *= np.cos(np.linspace(0, math.pi / 2, xf, dtype=np.float32))
        bed[:, a:a + L] += seg
    fin = int(SR * 0.6)
    fout = int(SR * 1.2)
    bed[:, :fin] *= np.linspace(0, 1, fin, dtype=np.float32)
    bed[:, -fout:] *= np.linspace(1, 0, fout, dtype=np.float32)
    _write_wav(out_path, bed)
    return {"path": out_path, "bpm": first_bpm or 100.0, "beats": [b for b in first_beats if b <= total_dur], "sections": merged, "sources": sources}


def ensure_whoosh_sfx(sfx_path: str = None) -> str:
    """Soft 0.35s airy transition swoosh."""
    sfx_path = sfx_path or os.path.join(STORAGE, "sfx_whoosh.wav")
    os.makedirs(os.path.dirname(sfx_path), exist_ok=True)
    if os.path.exists(sfx_path) and os.path.getsize(sfx_path) > 4000:
        return sfx_path
    dur = 0.35
    n = int(SR * dur)
    t = np.linspace(0, dur, n, endpoint=False, dtype=np.float32)
    noise = np.random.default_rng(7).normal(0.0, 1.0, size=n).astype(np.float32)
    filtered = np.convolve(noise, np.ones(18, dtype=np.float32) / 18.0, mode="same")
    env = np.sin(math.pi * (t / dur)) ** 1.8
    sweep = 0.25 * np.sin(2 * math.pi * (180.0 + 420.0 * (t / dur)) * t)
    mix = (filtered * 0.85 + sweep * 0.35) * env
    pcm = ((mix / (float(np.max(np.abs(mix))) or 1.0)) * 0.26 * 32767.0).astype(np.int16)
    with wave.open(sfx_path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())
    return sfx_path


def ensure_sfx(kind: str) -> str:
    """Short UI-style sound effects for the catchy pack: whoosh | pop | ding | boom | tick."""
    if kind == "whoosh":
        return ensure_whoosh_sfx()
    path = os.path.join(STORAGE, f"sfx_{kind}.wav")
    if os.path.exists(path) and os.path.getsize(path) > 2000:
        return path
    rng = np.random.default_rng(11)
    if kind == "pop":
        dur = 0.16
        t = np.linspace(0, dur, int(SR * dur), endpoint=False, dtype=np.float32)
        f = 900.0 * np.exp(-t * 18.0) + 260.0
        y = np.sin(2 * math.pi * np.cumsum(f) / SR) * np.exp(-t * 26.0)
    elif kind == "ding":
        dur = 0.9
        t = np.linspace(0, dur, int(SR * dur), endpoint=False, dtype=np.float32)
        y = (np.sin(2 * math.pi * 1318.5 * t) + 0.5 * np.sin(2 * math.pi * 1976.0 * t) + 0.25 * np.sin(2 * math.pi * 2637.0 * t)) * np.exp(-t * 4.2)
    elif kind == "boom":
        dur = 0.55
        t = np.linspace(0, dur, int(SR * dur), endpoint=False, dtype=np.float32)
        thump = np.sin(2 * math.pi * (95.0 * np.exp(-t * 6.0) + 38.0) * t) * np.exp(-t * 7.0)
        hit = rng.normal(0, 1, t.size).astype(np.float32) * np.exp(-t * 38.0) * 0.5
        y = thump + hit
    else:  # tick
        dur = 0.07
        t = np.linspace(0, dur, int(SR * dur), endpoint=False, dtype=np.float32)
        y = np.sin(2 * math.pi * 1800.0 * t) * np.exp(-t * 70.0)
    y = y.astype(np.float32)
    pcm = ((y / (float(np.max(np.abs(y))) or 1.0)) * 0.55 * 32767.0).astype(np.int16)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())
    return path


if __name__ == "__main__":
    import sys
    import time
    out_dir = sys.argv[1] if len(sys.argv) > 1 else CACHE
    for k in MOODS:
        t0 = time.time()
        y, bpm, _ = render_mood(k, 30.0)
        _write_wav(os.path.join(out_dir, f"preview_{k}.wav"), _normalise(y))
        print(f"{k:18s} bpm={bpm:5.0f}  {time.time() - t0:5.1f}s")

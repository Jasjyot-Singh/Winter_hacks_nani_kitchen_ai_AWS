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

"""
Real Audio Transient & Beat-Tracking Analyzer for Nani's Kitchen AI.
Uses `librosa.beat.beat_track` when installed, and seamlessly runs a fast,
accurate `scipy.signal.stft` + spectral-flux onset peak detector when librosa
is absent (zero heavy wheels required, works on any custom music/video audio).
"""
import os
import subprocess
import sys
import tempfile
import numpy as np

sys.path.insert(0, r"D:\py_deps")


def extract_mono_pcm(ffmpeg: str, media_path: str, sr: int = 22050, max_sec: float = 60.0):
    """Decode first `max_sec` of audio into normalized float32 mono numpy array."""
    if not media_path or not os.path.exists(media_path):
        return None, sr
    cmd = [
        ffmpeg, "-nostdin", "-v", "quiet", "-t", str(max_sec),
        "-i", media_path, "-vn", "-ac", "1", "-ar", str(sr),
        "-f", "s16le", "pipe:1",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=12)
        raw = proc.stdout
        if len(raw) < sr * 2:  # < 1 second
            return None, sr
        y = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        return y, sr
    except Exception:
        return None, sr


def analyze_audio_beats(ffmpeg: str, audio_path: str, fallback_bpm: float = 110.0) -> dict:
    """
    Detect true BPM and beat timestamps from any audio/music file.
    Returns { "bpm": float, "beatSec": float, "beats": [float...], "onsets": [float...], "engine": str }.
    """
    y, sr = extract_mono_pcm(ffmpeg, audio_path, sr=22050, max_sec=60.0)
    if y is None or float(np.sqrt(np.mean(y ** 2))) < 0.003:
        bsec = round(60.0 / max(60.0, float(fallback_bpm)), 3)
        beats = [round(i * bsec, 3) for i in range(1, 60)]
        return {"bpm": float(fallback_bpm), "beatSec": bsec, "beats": beats, "onsets": beats, "engine": "grid_fallback"}

    # Try librosa first if available
    try:
        import librosa
        tempo, beat_frames = librosa.beat.beat_track(y=y, sr=sr)
        bpm_val = float(np.atleast_1d(tempo)[0])
        beat_times = [round(float(t), 3) for t in librosa.frames_to_time(beat_frames, sr=sr)]
        onset_frames = librosa.onset.onset_detect(y=y, sr=sr)
        onset_times = [round(float(t), 3) for t in librosa.frames_to_time(onset_frames, sr=sr)]
        if bpm_val > 40 and len(beat_times) >= 4:
            return {
                "bpm": round(bpm_val, 1),
                "beatSec": round(60.0 / bpm_val, 3),
                "beats": beat_times,
                "onsets": onset_times[:120],
                "engine": "librosa",
            }
    except Exception:
        pass

    # Built-in scipy spectral-flux onset + autocorrelation beat tracker
    try:
        from scipy.signal import stft, find_peaks

        nperseg = 1024
        noverlap = 512
        _, times, Zxx = stft(y, fs=sr, nperseg=nperseg, noverlap=noverlap)
        mag = np.abs(Zxx)
        # Log-compressed spectral flux (half-wave rectified frame difference)
        log_mag = np.log1p(10.0 * mag)
        flux = np.maximum(0.0, np.diff(log_mag, axis=1, prepend=log_mag[:, :1])).sum(axis=0)
        flux = flux - np.convolve(flux, np.ones(15) / 15.0, mode="same")
        flux = np.maximum(0.0, flux)

        dt = float(times[1] - times[0]) if len(times) > 1 else (noverlap / float(sr))
        # Estimate BPM via autocorrelation of flux within [75, 165] BPM
        min_lag = max(2, int(round((60.0 / 165.0) / dt)))
        max_lag = max(min_lag + 2, int(round((60.0 / 75.0) / dt)))
        ac = np.correlate(flux, flux, mode="full")[len(flux) - 1:]
        if max_lag < len(ac):
            best_lag = min_lag + int(np.argmax(ac[min_lag:max_lag + 1]))
            est_bpm = 60.0 / max(0.25, best_lag * dt)
        else:
            est_bpm = float(fallback_bpm)

        # Peak-pick real drum/transient onsets spaced at least 65% of a beat apart
        beat_step = 60.0 / max(70.0, min(175.0, est_bpm))
        min_dist_frames = max(3, int(round((beat_step * 0.65) / dt)))
        thresh = float(np.mean(flux) + 0.35 * np.std(flux))
        peaks, _ = find_peaks(flux, height=max(1e-4, thresh), distance=min_dist_frames)
        onset_times = [round(float(times[p]), 3) for p in peaks if p < len(times)]

        # Construct regular beat grid phase-locked to the strongest early onset
        phase0 = onset_times[0] if onset_times else 0.0
        while phase0 > beat_step:
            phase0 -= beat_step
        beats = []
        t = max(0.0, phase0)
        dur = len(y) / float(sr)
        while t <= dur:
            beats.append(round(t, 3))
            t += beat_step

        if len(beats) >= 4:
            return {
                "bpm": round(est_bpm, 1),
                "beatSec": round(beat_step, 3),
                "beats": beats,
                "onsets": onset_times[:120],
                "engine": "scipy_spectral_flux",
            }
    except Exception:
        pass

    bsec = round(60.0 / max(60.0, float(fallback_bpm)), 3)
    beats = [round(i * bsec, 3) for i in range(1, 60)]
    return {"bpm": float(fallback_bpm), "beatSec": bsec, "beats": beats, "onsets": beats, "engine": "grid_fallback"}


def snap_time_to_beat(target_t: float, beats: list, min_t: float, max_t: float) -> float:
    """Snap a transition cut or duration to the nearest detected beat within [min_t, max_t]."""
    candidates = [b for b in (beats or []) if min_t <= b <= max_t]
    if not candidates:
        return round(max(min_t, min(max_t, target_t)), 3)
    best = min(candidates, key=lambda b: abs(b - target_t))
    return round(best, 3)


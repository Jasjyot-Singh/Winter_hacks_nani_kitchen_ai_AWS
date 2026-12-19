"""
Mode 2 merge: phone video + hardware-mic audio -> one MP4 with the hardware audio, in sync.

The phone camera also records its own (worse) audio. We cross-correlate that with the hardware
mic recording to find the exact offset, then replace the phone audio with the hardware audio.

  python hw_av_merge.py --video phone.mp4 --wav hw.wav --out merged.mp4 [--keep-phone-audio-mix 0.0]
Prints:  HW_MERGE_JSON:{"ok":true,"offsetSec":..,"confidence":..,"method":"xcorr|fallback"}
"""
import argparse
import json
import os
import subprocess
import sys
import wave

sys.path.insert(0, r"D:\py_deps")
import numpy as np

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

SR = 8000  # correlation rate (speech/clatter alignment needs no more)


def ffmpeg():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


def decode_mono(path, seconds=90):
    cmd = [ffmpeg(), "-nostdin", "-v", "error", "-i", path, "-t", str(seconds), "-vn", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"]
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode != 0 or not r.stdout:
        return None
    return np.frombuffer(r.stdout, dtype=np.int16).astype(np.float32)


def envelope(x):
    # onset-ish envelope: robust to the two mics having very different tone/gain
    x = np.abs(x)
    k = int(SR * 0.01)
    x = np.convolve(x, np.ones(k) / k, mode="same")
    d = np.diff(x, prepend=x[:1])
    d[d < 0] = 0
    return (d - d.mean()) / (d.std() + 1e-9)


def find_offset(phone, hw, max_lag_s=12.0):
    """Returns (lag_sec, confidence). lag>0 means the hardware recording started lag seconds BEFORE the phone video."""
    a, b = envelope(phone), envelope(hw)
    n = 1 << int(np.ceil(np.log2(len(a) + len(b))))
    corr = np.fft.irfft(np.fft.rfft(b, n) * np.conj(np.fft.rfft(a, n)), n)
    max_lag = int(max_lag_s * SR)
    lags = np.concatenate([np.arange(0, max_lag), np.arange(-max_lag, 0)])
    vals = np.concatenate([corr[:max_lag], corr[-max_lag:]])
    i = int(np.argmax(vals))
    peak = vals[i]
    conf = float(peak / (np.median(np.abs(vals)) + 1e-9))
    return lags[i] / SR, conf


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--wav", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--fallback-offset", type=float, default=0.0, help="used when correlation is not confident")
    ap.add_argument("--keep-phone-audio-mix", type=float, default=0.0, help="0 = hardware audio only")
    ap.add_argument("--fixed-offset", type=float, default=None,
                    help="skip matching: seconds the audio started BEFORE the video (negative = after). Used for mode 4.")
    a = ap.parse_args()

    phone = decode_mono(a.video) if a.fixed_offset is None else None
    hw = decode_mono(a.wav) if a.fixed_offset is None else None
    method, offset, conf = "fallback", a.fallback_offset, 0.0
    if a.fixed_offset is not None:
        method, offset = "clock", a.fixed_offset
    elif phone is not None and hw is not None and len(phone) > SR and len(hw) > SR:
        lag, conf = find_offset(phone, hw)
        if conf >= 15.0:   # real matches score ~100+; unrelated audio scores < 10
            method, offset = "xcorr", float(lag)

    cmd = [ffmpeg(), "-nostdin", "-y", "-i", a.video]
    if offset >= 0:
        cmd += ["-ss", f"{offset:.3f}", "-i", a.wav]          # hardware started earlier -> skip its head
    else:
        cmd += ["-itsoffset", f"{-offset:.3f}", "-i", a.wav]  # hardware started later -> delay it
    if a.keep_phone_audio_mix > 0 and phone is not None:
        mix = max(0.0, min(1.0, a.keep_phone_audio_mix))
        cmd += ["-filter_complex", f"[1:a]volume=1.0[h];[0:a]volume={mix}[p];[h][p]amix=inputs=2:duration=first,apad[aout]",
                "-map", "0:v", "-map", "[aout]"]
    else:
        cmd += ["-map", "0:v", "-map", "1:a", "-af", "apad"]   # pad with silence: never cut the video short
    cmd += ["-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-shortest", "-movflags", "+faststart", a.out]
    r = subprocess.run(cmd, capture_output=True, text=True)
    ok = r.returncode == 0 and os.path.exists(a.out)
    print("HW_MERGE_JSON:" + json.dumps({"ok": ok, "offsetSec": round(offset, 3), "confidence": round(conf, 1),
                                         "method": method, "error": "" if ok else r.stderr[-400:]}))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

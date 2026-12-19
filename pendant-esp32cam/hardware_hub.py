"""
Nani's Kitchen AI - Hardware Hub (laptop side)           http://127.0.0.1:8095
=========================================================================
Owns the USB serial link to the hardware MIC ESP (firmware: nani_mic_usb.ino) and,
optionally, reads the hardware CAMERA's MJPEG stream (from usb_cam_localhost.py on :8090
or straight from an ESP32-CAM over Wi-Fi). Everything is stamped with ONE laptop clock,
so mic audio and camera video recorded together line up.

The Spring Boot backend talks to this hub (HardwareController); the phone app only talks
to the backend. Nothing here touches the internet.

Run:   python hardware_hub.py                    (auto-finds the mic COM port)
       python hardware_hub.py --mic-port COM5    (fixed port)
       python hardware_hub.py --simulate-mic     (no hardware: a test tone, for trying the app)
       python hardware_hub.py --cam-url http://127.0.0.1:8090/stream
"""
import argparse
import ctypes
import io
import json
import math
import os
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
REC_DIR = os.path.join(ROOT, "local-storage", "hardware")
SAMPLE_RATE = 16000
MAGIC = b"NMIC"
HDR = 16


def log(*a):
    print(time.strftime("%H:%M:%S"), "[hub]", *a, flush=True)


# ------------------------------------------------------------------ serial (no pyserial needed)
class SerialPort:
    """Minimal serial port: Win32 via ctypes; pyserial elsewhere."""

    def __init__(self, name, baud):
        self.name = name
        if os.name == "nt":
            from ctypes import wintypes
            self._wt = wintypes
            k32 = ctypes.windll.kernel32
            k32.CreateFileW.restype = wintypes.HANDLE
            h = k32.CreateFileW(f"\\\\.\\{name}", 0x80000000 | 0x40000000, 0, None, 3, 0, None)
            if h in (None, wintypes.HANDLE(-1).value, -1):
                raise OSError(f"cannot open {name} (busy? close the Arduino Serial Monitor)")
            self.k32, self.h = k32, h

            class DCB(ctypes.Structure):
                _fields_ = [("DCBlength", wintypes.DWORD), ("BaudRate", wintypes.DWORD), ("fBits", wintypes.DWORD),
                            ("wReserved", wintypes.WORD), ("XonLim", wintypes.WORD), ("XoffLim", wintypes.WORD),
                            ("ByteSize", wintypes.BYTE), ("Parity", wintypes.BYTE), ("StopBits", wintypes.BYTE),
                            ("XonChar", ctypes.c_char), ("XoffChar", ctypes.c_char), ("ErrorChar", ctypes.c_char),
                            ("EofChar", ctypes.c_char), ("EvtChar", ctypes.c_char), ("wReserved1", wintypes.WORD)]

            class TO(ctypes.Structure):
                _fields_ = [(n, wintypes.DWORD) for n in ("a", "b", "c", "d", "e")]

            dcb = DCB(); dcb.DCBlength = ctypes.sizeof(DCB)
            k32.GetCommState(h, ctypes.byref(dcb))
            dcb.BaudRate = baud; dcb.ByteSize = 8; dcb.Parity = 0; dcb.StopBits = 0
            dcb.fBits = 0x0001  # fBinary only: DTR/RTS control disabled -> opening does NOT reset the ESP
            k32.SetCommState(h, ctypes.byref(dcb))
            k32.SetupComm(h, 262144, 4096)
            to = TO(10, 0, 50, 0, 200)
            k32.SetCommTimeouts(h, ctypes.byref(to))
            k32.EscapeCommFunction(h, 6)  # CLRDTR
            k32.EscapeCommFunction(h, 4)  # CLRRTS
            self._buf = ctypes.create_string_buffer(16384)
        else:
            import serial  # pyserial
            self.ser = serial.Serial(name, baud, timeout=0.05, dsrdtr=False, rtscts=False)

    def read(self):
        if os.name == "nt":
            got = self._wt.DWORD(0)
            ok = self.k32.ReadFile(self.h, self._buf, 16384, ctypes.byref(got), None)
            if not ok:
                raise OSError("serial read failed (cable unplugged?)")
            return self._buf.raw[:got.value]
        return self.ser.read(16384)

    def write(self, data: bytes):
        if os.name == "nt":
            n = self._wt.DWORD(0)
            self.k32.WriteFile(self.h, data, len(data), ctypes.byref(n), None)
        else:
            self.ser.write(data)

    def close(self):
        try:
            if os.name == "nt":
                self.k32.CloseHandle(self.h)
            else:
                self.ser.close()
        except Exception:
            pass


def list_com_ports():
    ports = []
    if os.name == "nt":
        try:
            import winreg
            k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DEVICEMAP\SERIALCOMM")
            i = 0
            while True:
                try:
                    dev, port, _ = winreg.EnumValue(k, i)
                    ports.append({"port": port, "device": dev})
                    i += 1
                except OSError:
                    break
        except OSError:
            pass
    else:
        import glob
        ports = [{"port": p, "device": p} for p in glob.glob("/dev/ttyUSB*") + glob.glob("/dev/ttyACM*")]
    return ports


# ------------------------------------------------------------------ port bookkeeping
PORT_LOCK = threading.Lock()
PORT_OWNER = {}   # port -> "mic" | "cam"  (currently opened by that reader)
PORT_KIND = {}    # port -> "mic" | "cam" | "other"  (what answered there last time)


def probe_port(port, want):
    """Opens `port`, sends 'P', and checks which NANI device answers.
    Keeps the port open (returns it) only if it is the `want` device; remembers what else it saw."""
    with PORT_LOCK:
        if port in PORT_OWNER:
            return None, ""
    sp = SerialPort(port, 921600)
    buf = b""
    t0 = time.time()
    while time.time() - t0 < 2.5:
        sp.write(b"P")
        end = time.time() + 0.4
        while time.time() < end:
            buf += sp.read()
            for kind, tag in (("mic", b"#NANI-MIC"), ("cam", b"#NANI-CAM")):
                if tag in buf:
                    line = buf[buf.index(tag):].split(b"\n")[0].decode("ascii", "ignore").strip()
                    PORT_KIND[port] = kind
                    if kind == want:
                        with PORT_LOCK:
                            PORT_OWNER[port] = want
                        return sp, line
                    sp.close()
                    return None, ""
    sp.close()
    PORT_KIND[port] = "other"
    return None, ""


def release_port(port):
    with PORT_LOCK:
        PORT_OWNER.pop(port, None)


def search_order(want, fixed_port, skip):
    """Ports to try: the fixed one, or every COM port - known matches first, known 'other device' ports last."""
    if fixed_port:
        return [fixed_port]
    ports = [p["port"] for p in list_com_ports() if p["port"].upper() not in skip]
    ports = [p for p in ports if PORT_OWNER.get(p) is None]
    return sorted(ports, key=lambda p: 0 if PORT_KIND.get(p) == want else (2 if PORT_KIND.get(p) in ("mic", "cam") else 1))


# ------------------------------------------------------------------ WAV recorder (gap-aware)
class AudioRecorder:
    def __init__(self, path):
        self.path = path
        self.w = wave.open(path, "wb")
        self.w.setnchannels(1); self.w.setsampwidth(2); self.w.setframerate(SAMPLE_RATE)
        self.samples = 0
        self.start_epoch = None    # laptop time (s) of the FIRST sample written
        self.last_seq = None
        self.gaps = 0
        self.peak = 0
        self.sumsq = 0.0

    def add(self, seq, pcm: bytes, arrival: float, nsamples: int):
        if self.start_epoch is None:
            # the packet's first sample was captured ~(n/SR) before it finished arriving
            self.start_epoch = arrival - nsamples / SAMPLE_RATE
        elif self.last_seq is not None and seq > self.last_seq + 1:
            missing = min(seq - self.last_seq - 1, 200)   # keep the timeline: fill lost packets with silence
            self.w.writeframes(b"\x00\x00" * nsamples * missing)
            self.samples += nsamples * missing
            self.gaps += missing
        self.last_seq = seq
        self.w.writeframes(pcm)
        self.samples += nsamples

    def close(self):
        self.w.close()
        return {"wavPath": self.path, "durationSec": round(self.samples / SAMPLE_RATE, 3),
                "startEpochMs": int((self.start_epoch or time.time()) * 1000), "lostPackets": self.gaps}


# ------------------------------------------------------------------ mic manager
class Mic:
    def __init__(self, fixed_port=None, simulate=False, skip_ports=()):
        self.fixed_port = fixed_port
        self.simulate = simulate
        self.skip_ports = set(p.upper() for p in skip_ports)
        self.port = None
        self.sp = None
        self.info = ""
        self.connected = False
        self.streaming = False
        self.last_packet = 0.0
        self.level_dbfs = -120.0
        self.peak_dbfs = -120.0
        self.clipping = False
        self.packets = 0
        self.lost = 0
        self.crc_errors = 0
        self.logs = []
        self.lock = threading.Lock()
        self.recorder = None
        self.wanted = True
        self.error = ""
        threading.Thread(target=self._run, daemon=True).start()

    # ---- helpers
    def _log(self, s):
        s = s.strip()
        if s:
            self.logs.append(time.strftime("%H:%M:%S ") + s)
            del self.logs[:-40]
            log("[mic]", s)

    def send(self, data: bytes):
        if self.sp:
            self.sp.write(data)

    def _probe(self, port):
        """Opens a port and checks that it is the NANI mic firmware (answers 'P' with '#NANI-MIC')."""
        sp = SerialPort(port, 921600)
        buf = b""
        t0 = time.time()
        while time.time() - t0 < 2.5:
            sp.write(b"P")
            end = time.time() + 0.4
            while time.time() < end:
                buf += sp.read()
                if b"#NANI-MIC" in buf:
                    line = buf[buf.index(b"#NANI-MIC"):].split(b"\n")[0]
                    return sp, line.decode("ascii", "ignore").strip()
        sp.close()
        return None, ""

    def _connect(self):
        candidates = search_order("mic", self.fixed_port, self.skip_ports)
        self.error = ""
        for port in candidates:
            if not port:
                continue
            if not self.fixed_port and PORT_KIND.get(port) == "cam":
                continue   # that's the camera
            try:
                sp, info = probe_port(port, "mic")
            except OSError as ex:
                self.error = str(ex)
                continue
            if sp:
                self.sp, self.port, self.info = sp, port, info
                self.connected, self.error = True, ""
                self._log(f"connected on {port}: {info}")
                sp.write(b"R")
                return True
        if not self.error:
            self.error = "No NANI mic found on " + (", ".join(c for c in candidates if c) or "any COM port")
        return False

    # ---- packets
    def _on_packet(self, seq, pcm: bytes, n, flags, arrival):
        # level meter (fast, on a decimated view)
        samples = struct.unpack(f"<{n}h", pcm)
        pk = max(1, max(abs(v) for v in samples))
        rms = math.sqrt(sum(v * v for v in samples[::4]) / max(1, len(samples[::4]))) or 1
        with self.lock:
            if self.packets and seq > getattr(self, "_last_seq", seq) + 1:
                self.lost += seq - self._last_seq - 1
            self._last_seq = seq
            self.packets += 1
            self.last_packet = arrival
            self.level_dbfs = round(20 * math.log10(rms / 32768), 1)
            self.peak_dbfs = round(20 * math.log10(pk / 32768), 1)
            self.clipping = bool(flags & 1) or pk >= 32700
            rec = self.recorder
        if rec:
            rec.add(seq, pcm, arrival, n)

    def _parse(self, ring: bytearray):
        while True:
            i = ring.find(MAGIC)
            j = ring.find(b"#")
            # text lines before the next packet
            if j >= 0 and (i < 0 or j < i):
                k = ring.find(b"\n", j)
                if k < 0:
                    if len(ring) > 4096:
                        del ring[:j + 1]
                    return
                self._on_text(ring[j:k].decode("ascii", "ignore"))
                del ring[:k + 1]
                continue
            if i < 0:
                if len(ring) > 8192:
                    del ring[:-3]
                return
            if i > 0:
                del ring[:i]
            if len(ring) < HDR:
                return
            seq, _ms, n, flags = struct.unpack("<IIHH", ring[4:16])
            if n == 0 or n > 2048:
                del ring[:4]
                continue
            total = HDR + n * 2 + 2
            if len(ring) < total:
                return
            pcm = bytes(ring[HDR:HDR + n * 2])
            (chk,) = struct.unpack("<H", ring[HDR + n * 2:total])
            del ring[:total]
            if (sum(pcm) & 0xFFFF) != chk:
                self.crc_errors += 1
                continue
            self._on_packet(seq, pcm, n, flags, time.time())

    def _on_text(self, line):
        if line.startswith("#NANI-MIC"):
            self.info = line.strip()
        self._log(line)

    # ---- main loops
    def _run(self):
        if self.simulate:
            return self._run_sim()
        while True:
            if not self.wanted:
                time.sleep(0.3); continue
            if not self.sp and not self._connect():
                time.sleep(3); continue
            ring = bytearray()
            last_kick = time.time()
            try:
                while self.wanted and self.sp:
                    chunk = self.sp.read()
                    if chunk:
                        ring.extend(chunk)
                        self._parse(ring)
                    # ESP rebooted / stopped streaming -> ask again
                    if time.time() - self.last_packet > 2 and time.time() - last_kick > 2:
                        self.sp.write(b"R"); last_kick = time.time()
                    self.streaming = time.time() - self.last_packet < 1.0
            except OSError as ex:
                self._log(f"link lost: {ex}")
                self.error = str(ex)
            if self.sp:
                self.sp.close()
                release_port(self.port)
            self.sp, self.connected, self.streaming = None, False, False
            time.sleep(1)

    def _run_sim(self):
        """Fake mic for trying the whole app without hardware: 440 Hz tone that pulses + a little noise."""
        import random
        self.connected, self.port = True, "SIMULATED"
        self.info = "#NANI-MIC fw=sim rate=16000 bits=16 ch=1 (simulated - no hardware)"
        seq, t = 0, 0
        next_t = time.time()
        while True:
            n = 512
            amp = 6000 if (seq // 30) % 2 == 0 else 1200
            pcm = struct.pack(f"<{n}h", *[int(amp * math.sin(2 * math.pi * 440 * (t + k) / SAMPLE_RATE) + random.randint(-300, 300)) for k in range(n)])
            t += n
            self._on_packet(seq, pcm, n, 0, time.time())
            seq += 1
            self.streaming = True
            next_t += n / SAMPLE_RATE
            time.sleep(max(0, next_t - time.time()))

    # ---- public
    def status(self):
        with self.lock:
            fresh = time.time() - self.last_packet < 1.0
            return {
                "connected": self.connected, "streaming": fresh, "port": self.port, "info": self.info,
                "simulated": self.simulate, "levelDbfs": self.level_dbfs if fresh else -120.0,
                "peakDbfs": self.peak_dbfs if fresh else -120.0, "clipping": self.clipping and fresh,
                "packets": self.packets, "lostPackets": self.lost, "crcErrors": self.crc_errors,
                "recording": self.recorder is not None, "error": "" if self.connected else self.error,
                "logs": self.logs[-12:],
            }

    def start_record(self, path):
        with self.lock:
            if self.recorder:
                return False
            self.recorder = AudioRecorder(path)
        return True

    def stop_record(self):
        with self.lock:
            rec, self.recorder = self.recorder, None
        return rec.close() if rec else None


# ------------------------------------------------------------------ camera (MJPEG reader)
class Camera:
    def __init__(self, url):
        self.url = url
        self.frames = 0
        self.last_frame_t = 0.0
        self.latest = b""
        self.rec = None          # list of (t, jpg)
        self.lock = threading.Lock()
        self.error = ""
        if url:
            threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            try:
                resp = urllib.request.urlopen(self.url, timeout=5)
                self.error = ""
                buf = bytearray()
                while True:
                    chunk = resp.read(16384)
                    if not chunk:
                        break
                    buf.extend(chunk)
                    while True:
                        s = buf.find(b"\xff\xd8")
                        e = buf.find(b"\xff\xd9", s + 2) if s >= 0 else -1
                        if s < 0 or e < 0:
                            if s > 0:
                                del buf[:s]
                            elif s < 0 and len(buf) > 65536:
                                del buf[:-2]
                            break
                        jpg = bytes(buf[s:e + 2]); del buf[:e + 2]
                        now = time.time()
                        with self.lock:
                            self.latest, self.frames, self.last_frame_t = jpg, self.frames + 1, now
                            if self.rec is not None:
                                self.rec.append((now, jpg))
            except Exception as ex:
                self.error = f"camera stream not reachable ({self.url}): {ex.__class__.__name__}"
                time.sleep(3)

    def status(self):
        live = time.time() - self.last_frame_t < 2.0
        return {"configured": bool(self.url), "source": "http", "connected": live, "url": self.url, "frames": self.frames, "rotation": 0,
                "recording": self.rec is not None, "error": "" if live else self.error}

    def start_record(self):
        with self.lock:
            self.rec = []

    def stop_record(self):
        with self.lock:
            frames, self.rec = self.rec, None
        return frames or []


class SerialCamera:
    """ESP32-CAM on USB (firmware nani_cam_usb.ino): frames are "NANI" + u32 len + JPEG, text lines start with '#'."""

    def __init__(self, fixed_port=None, skip_ports=(), rotation=0):
        self.fixed_port = fixed_port
        self.skip_ports = set(p.upper() for p in skip_ports)
        self.url = ""
        self.port = None
        self.sp = None
        self.info = ""
        self.frames = 0
        self.dropped = 0
        self.last_frame_t = 0.0
        self.latest = b""
        self.size = ""
        self.fps = 0.0
        self.flash = False
        self.rotation = rotation
        self.rec = None
        self.lock = threading.Lock()
        self.error = ""
        self.logs = []
        self._times = []
        threading.Thread(target=self._run, daemon=True).start()

    def _log(self, s):
        s = s.strip()
        if s:
            self.logs.append(time.strftime("%H:%M:%S ") + s)
            del self.logs[:-30]
            log("[cam]", s)
            if s.startswith("#NANI-CAM"):
                self.info = s
            if s.startswith("#FLASH"):
                self.flash = s.endswith("1")

    def send(self, data: bytes):
        if self.sp:
            self.sp.write(data)

    def _connect(self):
        self.error = ""
        for port in search_order("cam", self.fixed_port, self.skip_ports):
            if not self.fixed_port and PORT_KIND.get(port) == "mic":
                continue
            try:
                sp, info = probe_port(port, "cam")
            except OSError as ex:
                self.error = str(ex)
                continue
            if sp:
                self.sp, self.port, self.info = sp, port, info
                self._log(f"connected on {port}: {info}")
                sp.write(b"R")
                return True
        if not self.error:
            self.error = "No NANI camera found on any COM port"
        return False

    def _publish(self, jpg):
        now = time.time()
        self._times = [t for t in self._times if now - t < 2.0] + [now]
        with self.lock:
            self.latest, self.frames, self.last_frame_t = jpg, self.frames + 1, now
            span = self._times[-1] - self._times[0]
            if len(self._times) > 1 and span > 0.05:
                self.fps = round((len(self._times) - 1) / span, 1)
            if self.rec is not None:
                self.rec.append((now, jpg))
        if self.frames % 30 == 1:
            wh = jpeg_size(jpg)
            if wh:
                self.size = f"{wh[0]}x{wh[1]}"

    def _parse(self, ring: bytearray):
        while ring:
            if ring.startswith(b"NANI"):
                if len(ring) < 8:
                    return
                (n,) = struct.unpack("<I", ring[4:8])
                if n < 100 or n > 600_000:
                    del ring[:4]; self.dropped += 1; continue
                if len(ring) < 8 + n:
                    return
                jpg = bytes(ring[8:8 + n])
                del ring[:8 + n]
                if jpg[:2] == b"\xff\xd8":
                    self._publish(jpg)
                else:
                    self.dropped += 1
                continue
            if ring[:1] == b"#":
                k = ring.find(b"\n")
                if k < 0:
                    if len(ring) > 512:
                        del ring[:1]
                        continue
                    return
                self._log(ring[:k].decode("ascii", "ignore"))
                del ring[:k + 1]
                continue
            # resync: skip to the next frame header or text line
            i, j = ring.find(b"NANI", 1), ring.find(b"#", 1)
            cut = min([x for x in (i, j) if x > 0], default=len(ring))
            del ring[:cut]

    def _run(self):
        while True:
            if not self.sp and not self._connect():
                time.sleep(3); continue
            ring = bytearray()
            last_kick = time.time()
            try:
                while self.sp:
                    chunk = self.sp.read()
                    if chunk:
                        ring.extend(chunk)
                        self._parse(ring)
                    if time.time() - self.last_frame_t > 3 and time.time() - last_kick > 3:
                        self.sp.write(b"R"); last_kick = time.time()   # ESP reset / stopped -> ask again
            except OSError as ex:
                self._log(f"link lost: {ex}")
                self.error = str(ex)
            if self.sp:
                self.sp.close()
                release_port(self.port)
            self.sp = None
            time.sleep(1)

    def status(self):
        live = time.time() - self.last_frame_t < 2.0
        return {"configured": True, "source": "usb", "connected": live, "port": self.port, "info": self.info,
                "frames": self.frames, "fps": self.fps if live else 0.0, "size": self.size, "rotation": self.rotation,
                "flash": self.flash, "droppedFrames": self.dropped, "recording": self.rec is not None,
                "error": "" if live else (self.error or ("Camera connected but sending no frames" if self.sp else "")),
                "logs": self.logs[-10:]}

    def start_record(self):
        with self.lock:
            self.rec = []

    def stop_record(self):
        with self.lock:
            frames, self.rec = self.rec, None
        return frames or []


def jpeg_size(jpg: bytes):
    """(width, height) from a JPEG's SOF marker, or None."""
    i = 2
    while i + 9 < len(jpg):
        if jpg[i] != 0xFF:
            i += 1; continue
        marker = jpg[i + 1]
        if marker in (0xC0, 0xC1, 0xC2):
            h, w = struct.unpack(">HH", jpg[i + 5:i + 9])
            return w, h
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2; continue
        (seg,) = struct.unpack(">H", jpg[i + 2:i + 4])
        i += 2 + seg
    return None


def ffmpeg_exe():
    try:
        sys.path.insert(0, r"D:\py_deps")
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


def mux_camera_and_mic(frames, audio, out_path, rotation=0):
    """frames: [(t, jpg)] stamped with the laptop clock; audio: AudioRecorder.close() dict (same clock)."""
    if len(frames) < 2:
        raise RuntimeError("camera produced fewer than 2 frames")
    td = tempfile.mkdtemp(prefix="nani_mux_")
    lines = []
    for i, (t, jpg) in enumerate(frames):
        p = os.path.join(td, f"f{i:05d}.jpg")
        with open(p, "wb") as f:
            f.write(jpg)
        dur = (frames[i + 1][0] - t) if i + 1 < len(frames) else 1 / 15
        lines += [f"file '{p.replace(chr(92), '/')}'", f"duration {max(0.001, dur):.4f}"]
    lines.append(f"file '{os.path.join(td, f'f{len(frames) - 1:05d}.jpg').replace(chr(92), '/')}'")
    lst = os.path.join(td, "list.txt")
    with open(lst, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    cmd = [ffmpeg_exe(), "-nostdin", "-y", "-f", "concat", "-safe", "0", "-i", lst]
    if audio:
        # audio offset = when the first mic sample happened relative to the first frame
        offset = audio["startEpochMs"] / 1000.0 - frames[0][0]
        cmd += ["-itsoffset", f"{offset:.3f}", "-i", audio["wavPath"]]
    rot = {90: "transpose=1,", 180: "transpose=1,transpose=1,", 270: "transpose=2,"}.get(int(rotation) % 360, "")
    w, h = jpeg_size(frames[len(frames) // 2][1]) or (640, 480)
    if rot and int(rotation) % 180 == 90:
        w, h = h, w
    # keep the camera's own aspect (the AI editor makes the vertical reel); short side -> 720
    tw, th = (int(round(w * 720 / h / 2)) * 2, 720) if w >= h else (720, int(round(h * 720 / w / 2)) * 2)
    cmd += ["-vf", f"{rot}fps=30,scale={tw}:{th}:flags=lanczos,setsar=1",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p"]
    if audio:
        cmd += ["-map", "0:v", "-map", "1:a", "-af", "apad", "-c:a", "aac", "-b:a", "128k", "-shortest"]
    cmd += ["-movflags", "+faststart", out_path]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg failed: " + r.stderr[-600:])
    return out_path


# ------------------------------------------------------------------ HTTP API
MIC: Mic = None
CAM: Camera = None
SESSIONS = {}


def wav_stats(path):
    with wave.open(path, "rb") as w:
        data = w.readframes(w.getnframes())
    n = len(data) // 2
    if n == 0:
        return {"rmsDbfs": -120.0, "peakDbfs": -120.0}
    try:  # fast path for long recordings
        sys.path.insert(0, r"D:\py_deps")
        import numpy as np
        v = np.frombuffer(data[:n * 2], dtype="<i2").astype(np.float64)
        pk = max(1.0, float(np.abs(v).max()))
        rms = float(np.sqrt(np.mean(v * v))) or 1.0
        return {"rmsDbfs": round(20 * math.log10(rms / 32768), 1), "peakDbfs": round(20 * math.log10(pk / 32768), 1)}
    except ImportError:
        pass
    vals = struct.unpack(f"<{n}h", data)
    pk = max(1, max(abs(v) for v in vals))
    step = max(1, n // 50000)
    sub = vals[::step]
    rms = math.sqrt(sum(v * v for v in sub) / len(sub)) or 1
    return {"rmsDbfs": round(20 * math.log10(rms / 32768), 1), "peakDbfs": round(20 * math.log10(pk / 32768), 1)}


class Handler(BaseHTTPRequestHandler):
    def _json(self, code, obj):
        b = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return {}

    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.startswith("/status"):
            return self._json(200, {"ok": True, "hub": "nani-hardware-hub", "version": 1, "mic": MIC.status(),
                                    "camera": CAM.status(), "sessions": list(SESSIONS.keys())})
        if self.path.startswith("/ports"):
            return self._json(200, {"ports": list_com_ports()})
        if self.path.startswith("/camera/snapshot"):
            jpg = CAM.latest
            if not jpg:
                return self._json(404, {"error": "no camera frame"})
            self.send_response(200); self.send_header("Content-Type", "image/jpeg"); self.end_headers()
            return self.wfile.write(jpg)
        return self._json(404, {"error": "not found"})

    def do_POST(self):
        b = self._body()
        p = self.path.split("?")[0]
        if p == "/mic/connect":
            MIC.fixed_port = b.get("port") or MIC.fixed_port
            MIC.wanted = True
            if MIC.sp:  # force a reconnect on the new port
                MIC.sp.close(); MIC.sp = None
            return self._json(200, {"ok": True, "port": MIC.fixed_port or "auto"})
        if p == "/mic/disconnect":
            MIC.wanted = False
            return self._json(200, {"ok": True})
        if p == "/mic/gain":
            lvl = max(0, min(8, int(b.get("level", 3))))
            MIC.send(b"G" + str(lvl).encode())
            return self._json(200, {"ok": True, "level": lvl})
        if p == "/mic/diag":
            MIC.send(b"D")
            return self._json(200, {"ok": True, "note": "result appears in mic.logs in ~1 s"})
        if p == "/camera/control":
            # {"flash": true} toggles the LED; {"quality":0-9}; {"size":0-2}; {"vflip":0/1}; {"mirror":0/1}; {"rotation":0/90/180/270}
            if not hasattr(CAM, "send"):
                return self._json(409, {"error": "camera is an HTTP stream - controls not available"})
            if b.get("flash"):
                CAM.send(b"F")
            for key, cmd in (("quality", b"Q"), ("size", b"Z"), ("vflip", b"V"), ("mirror", b"M")):
                if key in b:
                    CAM.send(cmd + str(int(b[key])).encode())
            if "rotation" in b:
                CAM.rotation = int(b["rotation"]) % 360
            return self._json(200, {"ok": True, "camera": CAM.status()})
        if p == "/camera/connect":
            if hasattr(CAM, "fixed_port"):
                CAM.fixed_port = b.get("port") or CAM.fixed_port
                if CAM.sp:
                    CAM.sp.close(); release_port(CAM.port); CAM.sp = None
            return self._json(200, {"ok": True})
        if p == "/record/start":
            sid = b.get("sessionId") or f"hw_{int(time.time())}"
            want_cam = bool(b.get("camera"))
            want_mic = b.get("mic", True)
            if sid in SESSIONS:
                return self._json(409, {"error": "session already recording"})
            # Only one recording at a time: the NEWEST request wins. A previous recording that was never
            # stopped (app closed / sheet dismissed mid-recording) is discarded instead of blocking forever.
            for old_sid in list(SESSIONS.keys()):
                old = SESSIONS.pop(old_sid)
                if old.get("mic"):
                    a = MIC.stop_record()
                    if a:
                        try: os.remove(a["wavPath"])
                        except OSError: pass
                if old.get("camera"):
                    CAM.stop_record()
                log(f"discarded unfinished recording {old_sid} (a new one was started)")
            if want_mic and not MIC.status()["streaming"]:
                return self._json(409, {"error": "hardware mic is not streaming", "mic": MIC.status()})
            if want_cam and not CAM.status()["connected"]:
                return self._json(409, {"error": "hardware camera is not connected", "camera": CAM.status()})
            os.makedirs(REC_DIR, exist_ok=True)
            wav = os.path.join(REC_DIR, f"{sid}.wav")
            if want_mic and not MIC.start_record(wav):
                return self._json(409, {"error": "mic is busy with another recording"})
            if want_cam:
                CAM.start_record()
            SESSIONS[sid] = {"mic": bool(want_mic), "camera": want_cam, "startedAt": time.time()}
            log(f"record start {sid} at {int(time.time() * 1000)}")
            log(f"record start {sid} mic={bool(want_mic)} cam={want_cam}")
            return self._json(200, {"ok": True, "sessionId": sid, "startedAtMs": int(time.time() * 1000)})
        if p == "/record/stop":
            sid = b.get("sessionId")
            s = SESSIONS.pop(sid, None)
            if not s:
                return self._json(404, {"error": "unknown session"})
            out = {"ok": True, "sessionId": sid}
            audio = MIC.stop_record() if s["mic"] else None
            if audio:
                out["audio"] = {**audio, **wav_stats(audio["wavPath"]), "file": os.path.basename(audio["wavPath"])}
            if s["camera"]:
                frames = CAM.stop_record()
                mp4 = os.path.join(REC_DIR, f"{sid}.mp4")
                try:
                    mux_camera_and_mic(frames, audio, mp4, rotation=getattr(CAM, "rotation", 0))
                    out["video"] = {"mp4Path": mp4, "file": os.path.basename(mp4), "frames": len(frames),
                                    "firstFrameEpochMs": int(frames[0][0] * 1000),
                                    "fps": round(len(frames) / max(0.1, frames[-1][0] - frames[0][0]), 1) if len(frames) > 1 else 0}
                except Exception as ex:
                    out["videoError"] = str(ex)
            log(f"record stop {sid}: {json.dumps({k: v for k, v in out.items() if k != 'ok'})[:300]}")
            return self._json(200, out)
        if p == "/record/cancel":
            sid = b.get("sessionId")
            s = SESSIONS.pop(sid, None)
            if s and s["mic"]:
                a = MIC.stop_record()
                if a:
                    try: os.remove(a["wavPath"])
                    except OSError: pass
            if s and s["camera"]:
                CAM.stop_record()
            return self._json(200, {"ok": True})
        return self._json(404, {"error": "not found"})


def main():
    global MIC, CAM
    ap = argparse.ArgumentParser()
    ap.add_argument("--mic-port", default=os.environ.get("NANI_MIC_PORT", ""), help="e.g. COM5 (default: auto-detect)")
    ap.add_argument("--skip-ports", default=os.environ.get("NANI_SKIP_PORTS", ""), help="comma list never probed, e.g. the camera's COM4")
    ap.add_argument("--cam-port", default=os.environ.get("NANI_CAM_PORT", ""), help="ESP32-CAM COM port (default: auto-detect)")
    ap.add_argument("--cam-url", default=os.environ.get("NANI_CAM_URL", ""), help="use an MJPEG URL instead of USB, e.g. http://192.168.4.1:81/stream")
    ap.add_argument("--cam-rotate", type=int, default=int(os.environ.get("NANI_CAM_ROTATE", "0")), help="0/90/180/270")
    ap.add_argument("--simulate-mic", action="store_true")
    ap.add_argument("--http-port", type=int, default=int(os.environ.get("NANI_HUB_PORT", "8095")))
    # one-shot mux used by the backend for Wi-Fi sessions: frames named <serverMs>.jpg + a WAV
    ap.add_argument("--mux-frames", default="")
    ap.add_argument("--mux-wav", default="")
    ap.add_argument("--mux-start-ms", type=int, default=0)
    ap.add_argument("--mux-out", default="")
    a = ap.parse_args()
    if a.mux_frames:
        names = sorted(f for f in os.listdir(a.mux_frames) if f.endswith(".jpg"))
        frames = []
        for f in names:
            with open(os.path.join(a.mux_frames, f), "rb") as fh:
                frames.append((int(f[:-4]) / 1000.0, fh.read()))
        audio = {"wavPath": a.mux_wav, "startEpochMs": a.mux_start_ms} if a.mux_wav else None
        mux_camera_and_mic(frames, audio, a.mux_out)
        print("MUX_OK", a.mux_out)
        return
    skip = [s.strip() for s in a.skip_ports.split(",") if s.strip()]
    MIC = Mic(fixed_port=a.mic_port or None, simulate=a.simulate_mic, skip_ports=skip)
    CAM = Camera(a.cam_url) if a.cam_url else SerialCamera(fixed_port=a.cam_port or None, skip_ports=skip, rotation=a.cam_rotate)
    log(f"ready on http://127.0.0.1:{a.http_port}  mic={'SIMULATED' if a.simulate_mic else (a.mic_port or 'auto')}  cam={a.cam_url or a.cam_port or 'usb-auto'}")
    ThreadingHTTPServer(("127.0.0.1", a.http_port), Handler).serve_forever()


if __name__ == "__main__":
    main()

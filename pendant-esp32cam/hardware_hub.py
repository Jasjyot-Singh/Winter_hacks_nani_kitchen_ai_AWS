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

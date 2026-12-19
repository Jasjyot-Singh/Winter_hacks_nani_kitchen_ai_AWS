"""
Nani's Kitchen AI — High-Speed ESP32-CAM Localhost Studio & Instagram Clip Recorder (http://localhost:8090)
- Negotiates 921600 baud over USB (8x faster than 115200) OR reads directly from Wi-Fi AP (http://192.168.4.1:81/stream).
- Zero-sleep frame delivery via threading.Condition + live FPS readout.
- One-click MP4 Recording (FFmpeg 30fps smoothed & upscaled) + Auto-Upload to Nani's Kitchen AI Editor (localhost:8080)!
"""
import argparse
import ctypes
from ctypes import wintypes
import http.server
import json
import os
import socketserver
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import uuid

sys.path.insert(0, r"D:\py_deps")
import imageio_ffmpeg

latest_frame = b""
boot_logs = []
frame_count = 0
fps_value = 0.0
frame_cond = threading.Condition()
serial_cmd_queue = []

is_recording = False
rec_frames = []
rec_start_time = 0.0
rec_status_msg = "Idle"
rec_lock = threading.Lock()

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
OPEN_EXISTING = 3
INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value
SETRTS = 3
CLRRTS = 4
CLRDTR = 6


class DCB(ctypes.Structure):
    _fields_ = [
        ("DCBlength", wintypes.DWORD),
        ("BaudRate", wintypes.DWORD),
        ("fBits", wintypes.DWORD),
        ("wReserved", wintypes.WORD),
        ("XonLim", wintypes.WORD),
        ("XoffLim", wintypes.WORD),
        ("ByteSize", wintypes.BYTE),
        ("Parity", wintypes.BYTE),
        ("StopBits", wintypes.BYTE),
        ("XonChar", ctypes.c_char),
        ("XoffChar", ctypes.c_char),
        ("ErrorChar", ctypes.c_char),
        ("EofChar", ctypes.c_char),
        ("EvtChar", ctypes.c_char),
        ("wReserved1", wintypes.WORD),
    ]


class COMMTIMEOUTS(ctypes.Structure):
    _fields_ = [
        ("ReadIntervalTimeout", wintypes.DWORD),
        ("ReadTotalTimeoutMultiplier", wintypes.DWORD),
        ("ReadTotalTimeoutConstant", wintypes.DWORD),
        ("WriteTotalTimeoutMultiplier", wintypes.DWORD),
        ("WriteTotalTimeoutConstant", wintypes.DWORD),
    ]


def set_com_baud(k32, h, baud: int):
    dcb = DCB()
    dcb.DCBlength = ctypes.sizeof(DCB)
    k32.GetCommState(h, ctypes.byref(dcb))
    dcb.BaudRate = baud
    dcb.ByteSize = 8
    dcb.Parity = 0
    dcb.StopBits = 0
    k32.SetCommState(h, ctypes.byref(dcb))


def open_win32_com(port_name: str, baud: int = 115200):
    k32 = ctypes.windll.kernel32
    path = f"\\\\.\\{port_name}"
    h = k32.CreateFileW(path, GENERIC_READ | GENERIC_WRITE, 0, None, OPEN_EXISTING, 0, None)
    if h == INVALID_HANDLE_VALUE or h == -1:
        raise RuntimeError(f"Could not open {port_name}. Close Arduino Serial Monitor first if open.")

    set_com_baud(k32, h, baud)
    k32.SetupComm(h, 262144, 16384)
    to = COMMTIMEOUTS(10, 0, 120, 0, 200)
    k32.SetCommTimeouts(h, ctypes.byref(to))

    k32.EscapeCommFunction(h, CLRDTR)
    k32.EscapeCommFunction(h, SETRTS)
    time.sleep(0.08)
    k32.EscapeCommFunction(h, CLRRTS)
    return k32, h


def append_ascii_logs(chunk: bytes):
    text = chunk.decode("ascii", errors="ignore")
    for line in text.splitlines():
        s = line.strip()
        if s and any(ch.isalpha() for ch in s):
            boot_logs.append(s)
            print("[ESP32]", s)
            if len(boot_logs) > 25:
                del boot_logs[0]


def publish_frame(jpg: bytes):
    global latest_frame, frame_count, fps_value
    now = time.time()
    with frame_cond:
        latest_frame = jpg
        frame_count += 1
        publish_frame._times = [t for t in getattr(publish_frame, "_times", []) if now - t < 2.0]
        publish_frame._times.append(now)
        if len(publish_frame._times) >= 2:
            span = publish_frame._times[-1] - publish_frame._times[0]
            if span > 0:
                fps_value = round((len(publish_frame._times) - 1) / span, 1)
        frame_cond.notify_all()

    with rec_lock:
        if is_recording:
            rec_frames.append((now - rec_start_time, jpg))


def serial_reader_thread(port_name: str):
    k32, h = open_win32_com(port_name, 115200)
    print(f"[OK] Connected on {port_name} @ 115200 (reading boot info...)")

    written = wintypes.DWORD(0)
    ring = bytearray()
    one = ctypes.create_string_buffer(16384)
    got = wintypes.DWORD(0)
    start_t = time.time()
    upgraded_baud = False
    last_req = 0.0

    while True:
        now = time.time()
        # Wait ~2.2s for boot logs & camera init, then negotiate 921600 baud + start streaming
        if not upgraded_baud and (now - start_t) > 2.2:
            k32.WriteFile(h, b"H", 1, ctypes.byref(written), None)
            time.sleep(0.08)
            set_com_baud(k32, h, 921600)
            upgraded_baud = True
            print("[OK] Switched USB link to 921600 baud high-speed mode!")
        elif upgraded_baud and frame_count == 0 and (now - last_req) > 1.2:
            # Also try 'V' in case old 115200 sketch is still flashed -> fallback baud if needed
            if (now - start_t) > 6.0:
                set_com_baud(k32, h, 115200)
                k32.WriteFile(h, b"V", 1, ctypes.byref(written), None)
                print("[INFO] Falling back to 115200 baud (flash updated sketch for 921600 speed!)")
            else:
                k32.WriteFile(h, b"H", 1, ctypes.byref(written), None)
            last_req = now

        while serial_cmd_queue:
            cmd = serial_cmd_queue.pop(0)
            k32.WriteFile(h, cmd, len(cmd), ctypes.byref(written), None)

        if k32.ReadFile(h, one, 16384, ctypes.byref(got), None) and got.value > 0:
            ring.extend(one.raw[:got.value])
            while True:
                idx = ring.find(b"NANI")
                if idx < 0:
                    if frame_count == 0:
                        append_ascii_logs(bytes(ring))
                        ring.clear()
                    elif len(ring) > 131072:
                        del ring[:-4]
                    break
                if idx > 0:
                    if frame_count == 0:
                        append_ascii_logs(bytes(ring[:idx]))
                    del ring[:idx]
                if len(ring) < 8:
                    break
                flen = struct.unpack("<I", ring[4:8])[0]
                if flen < 100 or flen > 350_000:
                    del ring[:4]
                    continue
                if len(ring) < 8 + flen:
                    break
                jpg = bytes(ring[8:8 + flen])
                del ring[:8 + flen]
                publish_frame(jpg)
        else:
            time.sleep(0.005)


def wifi_reader_thread(stream_url: str):
    print(f"[OK] Connecting to high-speed Wi-Fi MJPEG: {stream_url}")
    while True:
        try:
            resp = urllib.request.urlopen(stream_url, timeout=5)
            buf = bytearray()
            while True:
                chunk = resp.read(16384)
                if not chunk:
                    break
                buf.extend(chunk)
                while True:
                    s = buf.find(b"\xff\xd8")
                    if s < 0:
                        if len(buf) > 65536:
                            del buf[:-2]
                        break
                    e = buf.find(b"\xff\xd9", s + 2)
                    if e < 0:
                        if s > 0:
                            del buf[:s]
                        break
                    jpg = bytes(buf[s:e + 2])
                    del buf[:e + 2]
                    publish_frame(jpg)
        except Exception as ex:
            append_ascii_logs(f"[WIFI] Waiting for {stream_url}: {ex}".encode())
            time.sleep(1.2)


def compile_and_upload_mp4(captured: list):
    global rec_status_msg
    if len(captured) < 3:
        rec_status_msg = "Recording too short (<3 frames). Try again."
        return

    rec_status_msg = f"Processing {len(captured)} frames with FFmpeg -> Instagram 30fps MP4..."
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    tmp_root = r"d:\AWS_hackathon\local-storage\tmp"
    os.makedirs(tmp_root, exist_ok=True)
    clips_dir = r"d:\AWS_hackathon\local-storage\clips"
    os.makedirs(clips_dir, exist_ok=True)

    out_name = f"pendant_{int(time.time())}.mp4"
    out_path = os.path.join(clips_dir, out_name)

    try:
        with tempfile.TemporaryDirectory(dir=tmp_root) as td:
            concat_path = os.path.join(td, "frames.txt")
            lines = []
            for idx, (ts, jpg) in enumerate(captured):
                fpath = os.path.join(td, f"f_{idx:05d}.jpg")
                with open(fpath, "wb") as f:
                    f.write(jpg)
                dur = (captured[idx + 1][0] - ts) if idx + 1 < len(captured) else 0.15
                dur = max(0.033, min(1.5, dur))
                fpath_esc = fpath.replace("\\", "/")
                lines.append(f"file '{fpath_esc}'")
                lines.append(f"duration {dur:.4f}")
            lines.append(f"file '{os.path.join(td, f'f_{len(captured)-1:05d}.jpg').replace(chr(92), '/')}'")

            with open(concat_path, "w", encoding="utf-8") as cf:
                cf.write("\n".join(lines) + "\n")

            # Smooth 30fps motion-blended upscale cleanly to 720x1280 9:16 Reels clip!
            cmd = [
                ffmpeg, "-nostdin", "-y", "-f", "concat", "-safe", "0", "-i", concat_path,
                "-vf", "minterpolate=fps=30:mi_mode=blend,scale=720:1280:force_original_aspect_ratio=increase:flags=lanczos,crop=720:1280,hqdn3d=1.5:1.5:4:4,unsharp=5:5:0.7:5:5:0.0,setsar=1",
                "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                out_path
            ]
            subprocess.run(cmd, check=True, capture_output=True)

        # Auto-upload into Spring Boot Editor Lab (localhost:8080)
        boundary = f"----NaniPendant{uuid.uuid4().hex}"
        with open(out_path, "rb") as vf:
            mp4_bytes = vf.read()
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{out_name}"\r\n'
            f"Content-Type: video/mp4\r\n\r\n"
        ).encode("utf-8") + mp4_bytes + (
            f"\r\n--{boundary}\r\n"
            f'Content-Disposition: form-data; name="title"\r\n\r\nESP32 Pendant Recording\r\n'
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="source"\r\n\r\nESP32-CAM Pendant\r\n'
            f"--{boundary}--\r\n"
        ).encode("utf-8")

        req = urllib.request.Request(
            "http://127.0.0.1:8080/api/v1/editor/clips/upload",
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}
        )
        urllib.request.urlopen(req, timeout=10).read()
        rec_status_msg = f"Saved & uploaded {out_name} to Nani AI Editor! Ready for Instagram Reel editing."
    except Exception as ex:
        rec_status_msg = f"Saved locally ({out_name}) or upload error: {ex}"


class CamHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        global is_recording, rec_frames, rec_start_time, rec_status_msg
        if self.path == "/":
            html = (
                "<!DOCTYPE html><html><head><title>Nani ESP32-CAM Studio</title>"
                "<style>body{font-family:sans-serif;background:#FFFBF5;color:#1E293B;text-align:center;padding:24px}"
                ".card{max-width:540px;margin:auto;background:#fff;padding:20px;border-radius:20px;border:1px solid #FDE68A;box-shadow:0 6px 24px rgba(0,0,0,.06)}"
                "img{width:100%;border-radius:14px;background:#0F172A;min-height:260px;display:block}"
                "pre{text-align:left;background:#F8FAFC;border:1px solid #E2E8F0;border-radius:12px;padding:10px;font-size:11px;max-height:130px;overflow:auto}"
                "button{background:#EA580C;color:#fff;border:none;padding:11px 16px;border-radius:12px;font-weight:700;margin:6px;cursor:pointer}"
                "button.dark{background:#1E293B}button.rec{background:#DC2626}</style>"
                "</head><body><div class='card'>"
                "<h2>Nani ESP32-CAM Pendant Studio</h2>"
                "<p id='st'>Connecting...</p>"
                "<img src='/stream' />"
                "<div>"
                "<button id='recBtn' class='rec' onclick='toggleRec()'>Start Recording for Instagram</button>"
                "<button class='dark' onclick=\"fetch('/flash')\">Flash LED</button>"
                "<button class='dark' onclick=\"window.open('/capture','_blank')\">Snapshot</button>"
                "</div>"
                "<p id='recMsg' style='font-size:13px;font-weight:700;color:#0F766E'></p>"
                "<p style='font-size:12px;color:#64748B'>Recorded clips automatically upload to <a href='http://localhost:5173' target='_blank'>Nani AI Editor Lab</a> for captions, music & Reels export.</p>"
                "<pre id='logs'>Loading diagnostics...</pre>"
                "<script>let recording=false;"
                "async function toggleRec(){if(!recording){await fetch('/rec/start');recording=true;document.getElementById('recBtn').innerText='Stop & Upload to AI Editor';}"
                "else{await fetch('/rec/stop');recording=false;document.getElementById('recBtn').innerText='Start Recording for Instagram';}}"
                "setInterval(async()=>{const r=await fetch('/status');const d=await r.json();"
                "document.getElementById('st').innerText=d.frames>0?('Live: '+d.fps+' FPS | Frames: '+d.frames):'Waiting for camera frames...';"
                "document.getElementById('recMsg').innerText=d.recStatus||'';"
                "document.getElementById('logs').innerText=(d.logs||[]).join('\\n')||'No serial logs yet';},900);</script>"
                "</div></body></html>"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(html)
        elif self.path == "/status":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({
                "frames": frame_count,
                "fps": fps_value,
                "recStatus": rec_status_msg,
                "logs": boot_logs,
            }).encode("utf-8"))
        elif self.path == "/rec/start":
            with rec_lock:
                rec_frames = []
                rec_start_time = time.time()
                is_recording = True
                rec_status_msg = "Recording live video... Cook naturally!"
            self.send_response(200); self.end_headers(); self.wfile.write(b"STARTED")
        elif self.path == "/rec/stop":
            with rec_lock:
                is_recording = False
                captured = list(rec_frames)
                rec_frames = []
            threading.Thread(target=compile_and_upload_mp4, args=(captured,), daemon=True).start()
            self.send_response(200); self.end_headers(); self.wfile.write(b"STOPPED")
        elif self.path == "/flash":
            serial_cmd_queue.append(b"F")
            self.send_response(200); self.end_headers(); self.wfile.write(b"OK")
        elif self.path == "/capture":
            with frame_cond:
                jpg = latest_frame
            if not jpg:
                msg = (
                    "<html><body style='font-family:sans-serif;padding:24px;background:#FFFBF5'>"
                    "<h3>No camera frame received yet</h3><pre>" + "\n".join(boot_logs) + "</pre>"
                    "<a href='/'>Back to Viewer</a></body></html>"
                ).encode("utf-8")
                self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers(); self.wfile.write(msg); return
            self.send_response(200); self.send_header("Content-Type", "image/jpeg"); self.end_headers(); self.wfile.write(jpg)
        elif self.path == "/stream":
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.end_headers()
            last_sent = -1
            try:
                while True:
                    with frame_cond:
                        frame_cond.wait_for(lambda: frame_count != last_sent, timeout=2.0)
                        jpg = latest_frame
                        last_sent = frame_count
                    if jpg:
                        self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpg + b"\r\n")
            except Exception:
                pass
        else:
            self.send_response(404); self.end_headers()

    def log_message(self, format, *args):
        pass


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--port", default="COM4", help="Windows COM port, e.g. COM4")
    p.add_argument("--wifi", default="", help="Optional ESP32 Wi-Fi stream URL e.g. http://192.168.4.1:81/stream")
    p.add_argument("--http-port", type=int, default=8090)
    args = p.parse_args()

    if args.wifi:
        t = threading.Thread(target=wifi_reader_thread, args=(args.wifi,), daemon=True)
    else:
        t = threading.Thread(target=serial_reader_thread, args=(args.port,), daemon=True)
    t.start()

    print(f"[READY] Open in browser: http://localhost:{args.http_port}/")
    with socketserver.ThreadingTCPServer(("127.0.0.1", args.http_port), CamHandler) as httpd:
        httpd.serve_forever()

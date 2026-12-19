"""
Nani's Recording Studio - local web app for the two USB ESPs      http://127.0.0.1:8100
=====================================================================================
One button records the ESP32-CAM (USB) and the INMP441 mic ESP (USB) together.
When a take stops, the files are saved and merged automatically:

    <out>/mic/recording_N.wav       the mic on its own
    <out>/camera/recording_N.mp4    the camera on its own (no sound)
    <out>/merged/recording_N.mp4    camera + mic, lined up on the laptop clock
    <out>/recordings.json           the list (number, name, length, files)

Everything stays on this laptop: the server only listens on 127.0.0.1 and never goes online.
It talks to the boards through the same code as pendant-esp32cam/hardware_hub.py, so do not run
the hub (or anything else using the COM ports, e.g. the Arduino Serial Monitor) at the same time.

Run:   python recorder_server.py                         (auto-finds both boards)
       python recorder_server.py --mic-port COM3 --cam-port COM5
       python recorder_server.py --out "./esp_recordings"
"""
import argparse
import json
import mimetypes
import os
import re
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "pendant-esp32cam"))
import hardware_hub as hh  # noqa: E402  (serial link, mic + camera readers, ffmpeg merge)

STATIC = os.path.join(HERE, "static")
KINDS = ("mic", "camera", "merged")
EXT = {"mic": ".wav", "camera": ".mp4", "merged": ".mp4"}

OUT = ""
MIC = None
CAM = None
LOCK = threading.Lock()
INDEX = {"next": 1, "items": []}
ACTIVE = None   # the take being recorded: {"id", "mic", "camera", "startedAt"}


def log(*a):
    print(time.strftime("%H:%M:%S"), "[studio]", *a, flush=True)


# ------------------------------------------------------------------ the recordings list
def index_path():
    return os.path.join(OUT, "recordings.json")


def save_index():
    tmp = index_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(INDEX, f, indent=2)
    os.replace(tmp, index_path())


def load_index():
    global INDEX
    for k in KINDS:
        os.makedirs(os.path.join(OUT, k), exist_ok=True)
    if os.path.exists(index_path()):
        with open(index_path(), encoding="utf-8") as f:
            INDEX = json.load(f)
    # never reuse a number that already has files on disk
    biggest = 0
    for k in KINDS:
        for name in os.listdir(os.path.join(OUT, k)):
            m = re.match(r"recording_(\d+)", name)
            if m:
                biggest = max(biggest, int(m.group(1)))
    INDEX["next"] = max(INDEX.get("next", 1), biggest + 1)
    for it in INDEX["items"]:
        if it.get("status") in ("recording", "merging"):
            it["status"] = "error"
            it["error"] = "The studio was closed before this take was saved."
    save_index()


def find(rid):
    return next((it for it in INDEX["items"] if it["id"] == rid), None)


def file_path(it, kind):
    name = it["files"].get(kind)
    return os.path.join(OUT, kind, name) if name else None


# ------------------------------------------------------------------ record / stop / merge
def start_take(use_mic, use_cam):
    global ACTIVE
    with LOCK:
        if ACTIVE:
            return 409, {"error": f"Recording {ACTIVE['id']} is still running"}
        mic_ok = MIC.status()["streaming"]
        cam_ok = CAM.status()["connected"]
        use_mic = bool(use_mic) and mic_ok
        use_cam = bool(use_cam) and cam_ok
        if not use_mic and not use_cam:
            return 409, {"error": "Neither the mic nor the camera is sending anything. Check the cables and the COM ports."}
        n = INDEX["next"]
        INDEX["next"] = n + 1
        base = f"recording_{n}"
        it = {"id": n, "name": f"Recording {n}", "base": base, "createdAt": int(time.time() * 1000),
              "status": "recording", "durationSec": 0, "files": {}, "used": {"mic": use_mic, "camera": use_cam},
              "error": ""}
        if use_mic and not MIC.start_record(os.path.join(OUT, "mic", base + ".wav")):
            MIC.stop_record()   # a stale recorder: clear it and try once more
            MIC.start_record(os.path.join(OUT, "mic", base + ".wav"))
        if use_cam:
            CAM.start_record()
        ACTIVE = {"id": n, "mic": use_mic, "camera": use_cam, "startedAt": time.time()}
        INDEX["items"].append(it)
        save_index()
    log(f"start recording {n}  mic={use_mic} camera={use_cam}")
    return 200, {"ok": True, "recording": it}


def stop_take():
    global ACTIVE
    with LOCK:
        if not ACTIVE:
            return 409, {"error": "Nothing is recording"}
        act, ACTIVE = ACTIVE, None
        audio = MIC.stop_record() if act["mic"] else None
        frames = CAM.stop_record() if act["camera"] else []
        it = find(act["id"])
        it["status"] = "merging"
        it["durationSec"] = round(time.time() - act["startedAt"], 1)
        save_index()
    log(f"stop recording {act['id']}  audio={'yes' if audio else 'no'} frames={len(frames)}")
    threading.Thread(target=finish_take, args=(it, audio, frames), daemon=True).start()
    return 200, {"ok": True, "recording": it}


def finish_take(it, audio, frames):
    errors = []
    base = it["base"]
    try:
        if audio:
            it["files"]["mic"] = base + ".wav"
            it["micDbfs"] = hh.wav_stats(audio["wavPath"]).get("rmsDbfs")
        if len(frames) >= 2:
            rot = getattr(CAM, "rotation", 0)
            cam_out = os.path.join(OUT, "camera", base + ".mp4")
            hh.mux_camera_and_mic(frames, None, cam_out, rotation=rot)
            it["files"]["camera"] = base + ".mp4"
            span = frames[-1][0] - frames[0][0]
            it["fps"] = round((len(frames) - 1) / span, 1) if span > 0 else 0
            if audio:
                merged_out = os.path.join(OUT, "merged", base + ".mp4")
                hh.mux_camera_and_mic(frames, audio, merged_out, rotation=rot)
                it["files"]["merged"] = base + ".mp4"
            else:
                errors.append("No mic sound in this take, so there is no merged video.")
        elif it["used"]["camera"]:
            errors.append("The camera sent fewer than 2 frames.")
        elif audio:
            errors.append("No camera in this take - only the mic was recorded.")
    except Exception as ex:  # keep whatever was saved
        errors.append(str(ex)[-400:])
    with LOCK:
        it["status"] = "ready" if it["files"] else "error"
        it["error"] = " ".join(errors)
        save_index()
    log(f"recording {it['id']} {it['status']}  files={it['files']}  {it['error']}")


def rename_take(rid, new_name):
    with LOCK:
        it = find(rid)
        if not it:
            return 404, {"error": "No such recording"}
        if it["status"] in ("recording", "merging"):
            return 409, {"error": "Wait until this take has finished saving"}
        clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", (new_name or "")).strip().rstrip(".")[:80]
        if not clean:
            return 400, {"error": "Please type a name"}
        new_base = f"recording_{rid} - {clean}" if clean.lower() != f"recording {rid}" else f"recording_{rid}"
        moved = []
        try:
            for kind, old in list(it["files"].items()):
                src = os.path.join(OUT, kind, old)
                dst = os.path.join(OUT, kind, new_base + EXT[kind])
                if src != dst:
                    if os.path.exists(dst):
                        raise OSError(f"{kind}/{new_base + EXT[kind]} already exists")
                    os.replace(src, dst)
                    moved.append((dst, src))
                it["files"][kind] = new_base + EXT[kind]
        except OSError as ex:
            for dst, src in reversed(moved):   # put everything back
                os.replace(dst, src)
            for kind in it["files"]:
                it["files"][kind] = it["base"] + EXT[kind]
            return 409, {"error": f"Could not rename: {ex}"}
        it["name"], it["base"] = clean, new_base
        save_index()
        return 200, {"ok": True, "recording": it}


# ------------------------------------------------------------------ HTTP
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _json(self, code, obj):
        b = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        try:
            return json.loads(self.rfile.read(n) or b"{}") if n else {}
        except Exception:
            return {}

    def _file(self, path, ctype=None):
        """Serve a file, with Range support so the video player can seek."""
        size = os.path.getsize(path)
        ctype = ctype or mimetypes.guess_type(path)[0] or "application/octet-stream"
        start, end = 0, size - 1
        rng = self.headers.get("Range")
        m = re.match(r"bytes=(\d*)-(\d*)", rng or "")
        if m and size:
            if m.group(1):
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else size - 1
            else:
                start = max(0, size - int(m.group(2) or 0))
            end = min(end, size - 1)
            if start > end:
                self.send_response(416); self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0"); self.end_headers(); return
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(256 * 1024, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    def _live(self):
        """The camera as an MJPEG stream for the preview <img>."""
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        last = None
        try:
            while True:
                jpg = CAM.latest
                if jpg and jpg is not last:
                    last = jpg
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                     + str(len(jpg)).encode() + b"\r\n\r\n" + jpg + b"\r\n")
                time.sleep(0.04)
        except (ConnectionError, OSError):
            pass
        self.close_connection = True

    def do_GET(self):
        path = urllib.parse.unquote(self.path.split("?")[0])
        if path in ("/", "/index.html"):
            return self._file(os.path.join(STATIC, "index.html"), "text/html; charset=utf-8")
        if path in ("/app.js", "/styles.css"):
            return self._file(os.path.join(STATIC, path[1:]))
        if path == "/api/status":
            act = ACTIVE
            return self._json(200, {
                "mic": MIC.status(), "camera": CAM.status(), "outDir": OUT,
                "recording": {"id": act["id"], "mic": act["mic"], "camera": act["camera"],
                              "elapsed": round(time.time() - act["startedAt"], 1)} if act else None,
                "next": INDEX["next"]})
        if path == "/api/recordings":
            return self._json(200, {"items": list(reversed(INDEX["items"])), "outDir": OUT})
        if path == "/api/ports":
            return self._json(200, {"ports": hh.list_com_ports()})
        if path == "/api/live.mjpg":
            return self._live()
        m = re.match(r"^/media/(mic|camera|merged)/([^/\\]+)$", path)
        if m:
            kind, name = m.groups()
            full = os.path.join(OUT, kind, name)
            if os.path.dirname(os.path.abspath(full)) != os.path.abspath(os.path.join(OUT, kind)) or not os.path.isfile(full):
                return self._json(404, {"error": "file not found"})
            return self._file(full)
        return self._json(404, {"error": "not found"})

    def do_POST(self):
        b = self._body()
        path = self.path.split("?")[0]
        if path == "/api/record/start":
            return self._json(*start_take(b.get("mic", True), b.get("camera", True)))
        if path == "/api/record/stop":
            return self._json(*stop_take())
        m = re.match(r"^/api/recordings/(\d+)/rename$", path)
        if m:
            return self._json(*rename_take(int(m.group(1)), b.get("name", "")))
        if path == "/api/mic/gain":
            lvl = max(0, min(8, int(b.get("level", 3))))
            MIC.send(b"G" + str(lvl).encode())
            return self._json(200, {"ok": True, "level": lvl})
        if path == "/api/camera/control":
            if not hasattr(CAM, "send"):
                return self._json(409, {"error": "This camera has no controls"})
            if b.get("flash"):
                CAM.send(b"F")
            for key, cmd in (("quality", b"Q"), ("size", b"Z"), ("vflip", b"V"), ("mirror", b"M")):
                if key in b:
                    CAM.send(cmd + str(int(b[key])).encode())
            if "rotation" in b:
                CAM.rotation = int(b["rotation"]) % 360
            return self._json(200, {"ok": True})
        if path == "/api/reconnect":
            # {"mic": "COM3"} / {"camera": "COM5"}: "" means auto-detect
            if "mic" in b:
                MIC.fixed_port = b["mic"] or None
                MIC.wanted = True
                if MIC.sp:
                    MIC.sp.close(); hh.release_port(MIC.port); MIC.sp = None
            if "camera" in b and hasattr(CAM, "fixed_port"):
                CAM.fixed_port = b["camera"] or None
                if CAM.sp:
                    CAM.sp.close(); hh.release_port(CAM.port); CAM.sp = None
            return self._json(200, {"ok": True})
        return self._json(404, {"error": "not found"})


def main():
    global OUT, MIC, CAM
    ap = argparse.ArgumentParser(description="Nani's Recording Studio (local)")
    ap.add_argument("--out", default=os.environ.get("NANI_REC_OUT", r"D:\AWS_hackathon\esp_recordings"))
    ap.add_argument("--port", type=int, default=8100)
    ap.add_argument("--mic-port", default="", help="e.g. COM3 (default: auto-detect)")
    ap.add_argument("--cam-port", default="", help="e.g. COM5 (default: auto-detect)")
    ap.add_argument("--cam-rotate", type=int, default=0, help="0/90/180/270")
    ap.add_argument("--cam-url", default="", help="testing only: read an MJPEG URL instead of the USB camera")
    ap.add_argument("--simulate-mic", action="store_true", help="testing only: a test tone instead of the mic")
    a = ap.parse_args()
    OUT = os.path.abspath(a.out)
    load_index()
    MIC = hh.Mic(fixed_port=a.mic_port or None, simulate=a.simulate_mic)
    CAM = hh.Camera(a.cam_url) if a.cam_url else hh.SerialCamera(fixed_port=a.cam_port or None, rotation=a.cam_rotate)
    log(f"saving to {OUT}")
    log(f"open http://127.0.0.1:{a.port}")
    ThreadingHTTPServer(("127.0.0.1", a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()

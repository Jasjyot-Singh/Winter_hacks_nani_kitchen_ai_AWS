package com.naniskitchen.service;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.naniskitchen.config.AppPaths;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import java.io.*;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.file.*;
import java.time.Duration;
import java.util.*;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ConcurrentLinkedQueue;

/**
 * Hardware layer for the Nani pendant camera + mic.
 *
 * Two transports, same API for the app:
 *  - "usb"  (today):  ESPs are wired to the laptop; hardware_hub.py (port 8095) owns the serial ports
 *                     and this service drives it over HTTP.
 *  - "wifi" (after deployment): ESPs join the same Wi-Fi, register at /api/v1/devices/register,
 *                     poll /devices/{id}/commands/next and upload audio/frames straight to this backend.
 * The transport is picked automatically ("auto"): the hub if it is online, else Wi-Fi devices seen recently.
 */
@Service
public class HardwareService {

    public static final String MODE_PHONE = "PHONE_CAM_PHONE_MIC";
    public static final String MODE_PHONE_CAM_HW_MIC = "PHONE_CAM_HW_MIC";
    public static final String MODE_HW = "HW_CAM_HW_MIC";
    public static final String MODE_HW_CAM_PHONE_MIC = "HW_CAM_PHONE_MIC";
    public static final String MODE_MIC_TEST = "MIC_TEST";

    private final ObjectMapper mapper = new ObjectMapper();
    private final HttpClient http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();
    private final Path hwDir;
    private final Path devicesFile;
    private final String hubUrl;
    private final boolean autostartHub;
    private final boolean hubSimulate;
    private final String hubScript;
    private final String transportPref;
    private final String deviceKey;   // from env NANI_DEVICE_KEY - never hard-coded
    private final AppPaths appPaths;
    private Process hubProcess;

    private final Map<String, Map<String, Object>> devices = new ConcurrentHashMap<>();
    private final Map<String, Queue<Map<String, Object>>> commandQueues = new ConcurrentHashMap<>();
    private final Map<String, Map<String, Object>> sessions = new ConcurrentHashMap<>();

    public HardwareService(
            AppPaths appPaths,
            @Value("${nani.storage-root:}") String storageRoot,
            @Value("${nani.hardware.hub-url:http://127.0.0.1:8095}") String hubUrl,
            @Value("${nani.hardware.autostart-hub:true}") boolean autostartHub,
            @Value("${nani.hardware.hub-simulate:false}") boolean hubSimulate,
            @Value("${nani.hardware.hub-script:}") String hubScript,
            @Value("${nani.hardware.transport:auto}") String transportPref,
            @Value("${NANI_DEVICE_KEY:}") String deviceKey) {
        this.appPaths = appPaths;
        Path root = (storageRoot == null || storageRoot.isBlank()) ? appPaths.storageRoot() : Paths.get(storageRoot);
        this.hwDir = root.resolve("hardware");
        this.devicesFile = hwDir.resolve("devices.json");
        this.hubUrl = hubUrl;
        this.autostartHub = autostartHub;
        this.hubSimulate = hubSimulate;
        this.hubScript = (hubScript == null || hubScript.isBlank()) ? appPaths.pendantDir().resolve("hardware_hub.py").toString() : hubScript;
        this.transportPref = transportPref;
        this.deviceKey = deviceKey == null ? "" : deviceKey.trim();
        loadDevices();
    }

    public Path hardwareDir() { return hwDir; }

    // ============================================================== hub (USB transport)

    public Map<String, Object> hubGet(String path) {
        try {
            HttpResponse<String> r = http.send(HttpRequest.newBuilder(URI.create(hubUrl + path))
                    .timeout(Duration.ofSeconds(3)).GET().build(), HttpResponse.BodyHandlers.ofString());
            return mapper.readValue(r.body(), new TypeReference<Map<String, Object>>() {});
        } catch (Exception e) {
            return null;
        }
    }

    /** Raw bytes from the hub (camera snapshot). */
    public byte[] hubGetBytes(String path) {
        try {
            HttpResponse<byte[]> r = http.send(HttpRequest.newBuilder(URI.create(hubUrl + path))
                    .timeout(Duration.ofSeconds(3)).GET().build(), HttpResponse.BodyHandlers.ofByteArray());
            return r.statusCode() == 200 ? r.body() : null;
        } catch (Exception e) {
            return null;
        }
    }

    public Map<String, Object> hubPost(String path, Map<String, Object> body, int timeoutSec) {
        try {
            HttpResponse<String> r = http.send(HttpRequest.newBuilder(URI.create(hubUrl + path))
                    .timeout(Duration.ofSeconds(timeoutSec))
                    .header("Content-Type", "application/json")
                    .POST(HttpRequest.BodyPublishers.ofString(mapper.writeValueAsString(body == null ? Map.of() : body)))
                    .build(), HttpResponse.BodyHandlers.ofString());
            Map<String, Object> out = mapper.readValue(r.body(), new TypeReference<Map<String, Object>>() {});
            out.put("_http", r.statusCode());
            return out;
        } catch (Exception e) {
            Map<String, Object> err = new LinkedHashMap<>();
            err.put("error", "hardware hub not reachable at " + hubUrl + " (" + e.getClass().getSimpleName() + ")");
            err.put("_http", 503);
            return err;
        }
    }

    /** Starts hardware_hub.py if it is not already running (local/laptop mode only). */
    public synchronized Map<String, Object> ensureHub() {
        Map<String, Object> st = hubGet("/status");
        Map<String, Object> out = new LinkedHashMap<>();
        if (st != null) { out.put("hubOnline", true); out.put("started", false); return out; }
        if (!autostartHub) { out.put("hubOnline", false); out.put("note", "autostart disabled"); return out; }
        if (hubProcess != null && hubProcess.isAlive()) { out.put("hubOnline", false); out.put("starting", true); return out; }
        try {
            Files.createDirectories(hwDir);
            List<String> cmd = new ArrayList<>(List.of("python", "-u", hubScript));
            if (hubSimulate) cmd.add("--simulate-mic");
            ProcessBuilder pb = new ProcessBuilder(cmd).redirectErrorStream(true)
                    .redirectOutput(ProcessBuilder.Redirect.appendTo(hwDir.resolve("hub.log").toFile()));
            hubProcess = pb.start();
            for (int i = 0; i < 20 && st == null; i++) { Thread.sleep(250); st = hubGet("/status"); }
            out.put("hubOnline", st != null);
            out.put("started", true);
        } catch (Exception e) {
            out.put("hubOnline", false);
            out.put("error", "could not start hardware hub: " + e.getMessage());
        }
        return out;
    }

    // ============================================================== status

    public String activeTransport(Map<String, Object> hubStatus) {
        if ("usb".equals(transportPref)) return "usb";
        if ("wifi".equals(transportPref)) return "wifi";
        if (hubStatus != null) return "usb";
        return wifiDevice("mic") != null || wifiDevice("camera") != null ? "wifi" : "usb";
    }

    @SuppressWarnings("unchecked")
    public Map<String, Object> status() {
        Map<String, Object> hub = hubGet("/status");
        String transport = activeTransport(hub);
        boolean micOk, camOk;
        Map<String, Object> mic = Map.of(), cam = Map.of();
        if ("usb".equals(transport) && hub != null) {
            mic = (Map<String, Object>) hub.getOrDefault("mic", Map.of());
            cam = (Map<String, Object>) hub.getOrDefault("camera", Map.of());
            micOk = Boolean.TRUE.equals(mic.get("streaming"));
            camOk = Boolean.TRUE.equals(cam.get("connected"));
        } else {
            micOk = wifiDevice("mic") != null || wifiDevice("combo") != null;
            camOk = wifiDevice("camera") != null || wifiDevice("combo") != null;
        }
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("transport", transport);
        out.put("hubOnline", hub != null);
        out.put("hubUrl", hubUrl);
        out.put("mic", mic);
        out.put("camera", cam);
        out.put("micReady", micOk);
        out.put("cameraReady", camOk);
        out.put("wifiDevices", listDevices());
        out.put("deviceKeyConfigured", !deviceKey.isEmpty());
        List<Map<String, Object>> modes = new ArrayList<>();
        modes.add(mode(MODE_PHONE, "Phone camera + phone mic", true, ""));
        modes.add(mode(MODE_PHONE_CAM_HW_MIC, "Phone camera + Nani mic", micOk,
                micOk ? "" : (hub == null && "usb".equals(transport) ? "Hardware hub is offline" : "Nani mic not connected")));
        modes.add(mode(MODE_HW, "Nani camera + Nani mic", micOk && camOk,
                !camOk ? "Nani camera not connected" : (!micOk ? "Nani mic not connected" : "")));
        modes.add(mode(MODE_HW_CAM_PHONE_MIC, "Nani camera + phone mic", camOk, camOk ? "" : "Nani camera not connected"));
        out.put("modes", modes);
        out.put("activeSessions", sessions.keySet());
        return out;
    }

    private static Map<String, Object> mode(String id, String label, boolean available, String reason) {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("id", id); m.put("label", label); m.put("available", available); m.put("reason", reason);
        return m;
    }

    // ============================================================== recording sessions

    public Map<String, Object> startSession(String mode, String dishHint) {
        String id = "hw_" + System.currentTimeMillis();
        Map<String, Object> s = new LinkedHashMap<>();
        s.put("sessionId", id); s.put("mode", mode); s.put("dishHint", dishHint == null ? "" : dishHint);
        s.put("startedAtMs", System.currentTimeMillis());
        boolean needMic = MODE_PHONE_CAM_HW_MIC.equals(mode) || MODE_HW.equals(mode) || MODE_MIC_TEST.equals(mode);
        boolean needCam = MODE_HW.equals(mode) || MODE_HW_CAM_PHONE_MIC.equals(mode);
        if (!needMic && !needCam) { s.put("hardware", false); sessions.put(id, s); return s; }

        Map<String, Object> hub = hubGet("/status");
        String transport = activeTransport(hub);
        s.put("transport", transport);
        if ("usb".equals(transport)) {
            if (hub == null) { ensureHub(); }
            Map<String, Object> r = hubPost("/record/start", Map.of("sessionId", id, "camera", needCam, "mic", needMic), 5);
            if (!Integer.valueOf(200).equals(r.get("_http"))) {
                s.put("error", r.getOrDefault("error", "hardware failed to start"));
                return s;
            }
            s.put("hubStartedAtMs", r.get("startedAtMs"));   // laptop clock: mode 4 syncs the phone audio to this
        } else {
            boolean queued = false;
            List<String> types = new ArrayList<>();
            if (needMic) types.addAll(List.of("mic", "combo"));
            if (needCam) types.addAll(List.of("camera", "combo"));
            for (String type : new LinkedHashSet<>(types)) {
                Map<String, Object> d = wifiDevice(type);
                if (d != null) { queueCommand((String) d.get("deviceId"), "start", id); queued = true; }
            }
            if (!queued) { s.put("error", "no Wi-Fi hardware online"); return s; }
        }
        s.put("hardware", true);
        sessions.put(id, s);
        return s;
    }

    @SuppressWarnings("unchecked")
    public Map<String, Object> stopSession(String id) throws Exception {
        Map<String, Object> s = sessions.get(id);
        if (s == null) return Map.of("error", "unknown session " + id);
        if (!Boolean.TRUE.equals(s.get("hardware"))) { sessions.remove(id); s.put("stopped", true); return s; }
        Map<String, Object> result = new LinkedHashMap<>(s);
        if ("usb".equals(s.get("transport"))) {
            Map<String, Object> r = hubPost("/record/stop", Map.of("sessionId", id), 180);
            if (r.get("audio") instanceof Map<?, ?> a) result.put("audio", a);
            if (r.get("video") instanceof Map<?, ?> v) result.put("video", v);
            if (r.get("videoError") != null) result.put("videoError", r.get("videoError"));
            if (r.get("error") != null) result.put("error", r.get("error"));
        } else {
            for (Map<String, Object> d : listDevices()) queueCommand((String) d.get("deviceId"), "stop", id);
            Thread.sleep(1500);   // let the last chunk arrive
            result.putAll(finalizeWifiSession(id));
        }
        if (result.get("audio") instanceof Map<?, ?> a && a.get("file") != null) {
            result.put("audioUrl", appPaths.publicUrl("/api/v1/hardware/files/" + a.get("file")));
        }
        result.put("stopped", true);
        if (MODE_PHONE_CAM_HW_MIC.equals(s.get("mode"))) {
            s.put("audio", result.get("audio"));
            s.put("awaitingPhoneVideo", true);   // keep the session until the phone uploads its video
        } else if (MODE_HW_CAM_PHONE_MIC.equals(s.get("mode"))) {
            s.put("video", result.get("video"));
            s.put("awaitingPhoneAudio", true);   // keep the session until the phone uploads its audio
        } else {
            sessions.remove(id);
        }
        return result;
    }

    public Map<String, Object> cancelSession(String id) {
        Map<String, Object> s = sessions.remove(id);
        if (s != null && "usb".equals(s.get("transport"))) hubPost("/record/cancel", Map.of("sessionId", id), 5);
        if (s != null && "wifi".equals(s.get("transport"))) for (Map<String, Object> d : listDevices()) queueCommand((String) d.get("deviceId"), "stop", id);
        return Map.of("cancelled", s != null);
    }

    public Map<String, Object> session(String id) { return sessions.get(id); }
    public void finishSession(String id) { sessions.remove(id); }

    /** Mode 2: merge the phone's video with the hardware mic audio (aligned by cross-correlation). */
    @SuppressWarnings("unchecked")
    public Map<String, Object> mergePhoneVideo(String id, Path phoneVideo, Path outMp4) throws Exception {
        Map<String, Object> s = sessions.get(id);
        if (s == null) return Map.of("error", "unknown session " + id);
        Object a = s.get("audio");
        if (!(a instanceof Map<?, ?> audio) || audio.get("wavPath") == null) return Map.of("error", "no hardware audio for this session");
        Process p = new ProcessBuilder(appPaths.pythonBin(), appPaths.workerScript("hw_av_merge.py"),
                "--video", phoneVideo.toString(), "--wav", String.valueOf(audio.get("wavPath")), "--out", outMp4.toString())
                .redirectErrorStream(true).start();
        String out = new String(p.getInputStream().readAllBytes());
        p.waitFor();
        for (String line : out.split("\\R")) {
            if (line.startsWith("HW_MERGE_JSON:")) {
                return mapper.readValue(line.substring(14), new TypeReference<Map<String, Object>>() {});
            }
        }
        return Map.of("ok", false, "error", out.length() > 400 ? out.substring(out.length() - 400) : out);
    }

    /**
     * Mode 4: Nani camera video + phone mic audio. There is no shared sound to match, so we use clocks:
     * the phone measured how long before the laptop's record-start its own recorder started (leadMs).
     */
    @SuppressWarnings("unchecked")
    public Map<String, Object> mergePhoneAudio(String id, Path phoneAudio, long leadMs, Path outMp4) throws Exception {
        Map<String, Object> s = sessions.get(id);
        if (s == null) return Map.of("error", "unknown session " + id);
        if (!(s.get("video") instanceof Map<?, ?> v) || v.get("mp4Path") == null) return Map.of("error", "no camera video for this session");
        long hubStart = s.get("hubStartedAtMs") instanceof Number n ? n.longValue() : 0L;
        long firstFrame = v.get("firstFrameEpochMs") instanceof Number n ? n.longValue() : hubStart;
        double audioLeadsVideoSec = hubStart > 0 ? ((firstFrame - (hubStart - leadMs)) / 1000.0) : 0.0;
        Process p = new ProcessBuilder(appPaths.pythonBin(), appPaths.workerScript("hw_av_merge.py"),
                "--video", String.valueOf(v.get("mp4Path")), "--wav", phoneAudio.toString(), "--out", outMp4.toString(),
                "--fixed-offset", String.format(java.util.Locale.ROOT, "%.3f", audioLeadsVideoSec))
                .redirectErrorStream(true).start();
        String out = new String(p.getInputStream().readAllBytes());
        p.waitFor();
        for (String line : out.split("\\R")) {
            if (line.startsWith("HW_MERGE_JSON:")) {
                Map<String, Object> m = new LinkedHashMap<>(mapper.readValue(line.substring(14), new TypeReference<Map<String, Object>>() {}));
                m.put("videoPath", v.get("mp4Path"));
                return m;
            }
        }
        return Map.of("ok", false, "error", out.length() > 400 ? out.substring(out.length() - 400) : out, "videoPath", String.valueOf(v.get("mp4Path")));
    }

    // ============================================================== Wi-Fi devices (future, after deployment)

    /** Device auth: X-Device-Key must equal env NANI_DEVICE_KEY. If no key is configured, only LAN/loopback callers are accepted. */
    public boolean deviceAuthorized(String headerKey, String remoteAddr) {
        if (!deviceKey.isEmpty()) return deviceKey.equals(headerKey);
        try {
            java.net.InetAddress ip = java.net.InetAddress.getByName(remoteAddr);
            return ip.isLoopbackAddress() || ip.isSiteLocalAddress() || ip.isLinkLocalAddress();
        } catch (Exception e) {
            return false;
        }
    }

    public Map<String, Object> registerDevice(Map<String, Object> body, String remoteAddr) {
        String id = String.valueOf(body.getOrDefault("deviceId", "")).replaceAll("[^A-Za-z0-9_.-]", "");
        if (id.isEmpty()) return Map.of("error", "deviceId required");
        Map<String, Object> d = devices.computeIfAbsent(id, k -> new LinkedHashMap<>());
        d.put("deviceId", id);
        d.put("type", String.valueOf(body.getOrDefault("type", "mic")));
        d.put("firmware", String.valueOf(body.getOrDefault("firmware", "")));
        d.put("ip", String.valueOf(body.getOrDefault("ip", remoteAddr)));
        d.put("transport", "wifi");
        d.put("lastSeenMs", System.currentTimeMillis());
        saveDevices();
        return Map.of("ok", true, "deviceId", id, "pollMs", 700);
    }

    public Map<String, Object> nextCommand(String deviceId) {
        Map<String, Object> d = devices.get(deviceId);
        if (d != null) d.put("lastSeenMs", System.currentTimeMillis());
        Queue<Map<String, Object>> q = commandQueues.get(deviceId);
        Map<String, Object> c = q == null ? null : q.poll();
        return c != null ? c : Map.of("command", "none");
    }

    private void queueCommand(String deviceId, String command, String sessionId) {
        commandQueues.computeIfAbsent(deviceId, k -> new ConcurrentLinkedQueue<>())
                .add(Map.of("command", command, "sessionId", sessionId, "issuedAtMs", System.currentTimeMillis()));
    }

    public Map<String, Object> acceptAudioChunk(String deviceId, String sessionId, byte[] pcm) throws IOException {
        Path dir = wifiSessionDir(sessionId);
        Files.write(dir.resolve(safe(deviceId) + ".pcm"), pcm, StandardOpenOption.CREATE, StandardOpenOption.APPEND);
        Path first = dir.resolve(safe(deviceId) + ".start");
        if (!Files.exists(first)) {   // laptop/server clock of the first sample in this session
            long startMs = System.currentTimeMillis() - (pcm.length / 2) * 1000L / 16000;
            Files.writeString(first, Long.toString(startMs));
        }
        Map<String, Object> d = devices.get(deviceId);
        if (d != null) d.put("lastSeenMs", System.currentTimeMillis());
        return Map.of("ok", true, "bytes", pcm.length);
    }

    public Map<String, Object> acceptFrame(String deviceId, String sessionId, byte[] jpeg) throws IOException {
        Path dir = wifiSessionDir(sessionId).resolve("frames");
        Files.createDirectories(dir);
        Files.write(dir.resolve(System.currentTimeMillis() + ".jpg"), jpeg);
        Map<String, Object> d = devices.get(deviceId);
        if (d != null) d.put("lastSeenMs", System.currentTimeMillis());
        return Map.of("ok", true);
    }

    private Map<String, Object> finalizeWifiSession(String sessionId) throws Exception {
        Map<String, Object> out = new LinkedHashMap<>();
        Path dir = wifiSessionDir(sessionId);
        try (var files = Files.list(dir)) {
            Optional<Path> pcm = files.filter(f -> f.toString().endsWith(".pcm")).findFirst();
            if (pcm.isPresent()) {
                Path wav = hwDir.resolve(sessionId + ".wav");
                byte[] data = Files.readAllBytes(pcm.get());
                writeWav(wav, data, 16000);
                Path startFile = Paths.get(pcm.get().toString().replace(".pcm", ".start"));
                long startMs = Files.exists(startFile) ? Long.parseLong(Files.readString(startFile).trim()) : System.currentTimeMillis();
                Map<String, Object> a = new LinkedHashMap<>();
                a.put("wavPath", wav.toString()); a.put("file", wav.getFileName().toString());
                a.put("durationSec", data.length / 2 / 16000.0); a.put("startEpochMs", startMs);
                out.put("audio", a);
            }
        }
        Path frames = dir.resolve("frames");
        if (Files.isDirectory(frames) && out.get("audio") instanceof Map<?, ?> a) {
            Path mp4 = hwDir.resolve(sessionId + ".mp4");
            Process p = new ProcessBuilder("python", hubScript, "--mux-frames", frames.toString(),
                    "--mux-wav", String.valueOf(a.get("wavPath")), "--mux-start-ms", String.valueOf(a.get("startEpochMs")),
                    "--mux-out", mp4.toString()).redirectErrorStream(true).start();
            p.getInputStream().readAllBytes();
            if (p.waitFor() == 0 && Files.exists(mp4)) out.put("video", Map.of("mp4Path", mp4.toString(), "file", mp4.getFileName().toString()));
        }
        return out;
    }

    private static void writeWav(Path wav, byte[] pcm, int rate) throws IOException {
        ByteBuffer h = ByteBuffer.allocate(44).order(ByteOrder.LITTLE_ENDIAN);
        h.put("RIFF".getBytes()).putInt(36 + pcm.length).put("WAVE".getBytes()).put("fmt ".getBytes())
                .putInt(16).putShort((short) 1).putShort((short) 1).putInt(rate).putInt(rate * 2)
                .putShort((short) 2).putShort((short) 16).put("data".getBytes()).putInt(pcm.length);
        try (OutputStream o = Files.newOutputStream(wav)) { o.write(h.array()); o.write(pcm); }
    }

    private Path wifiSessionDir(String sessionId) throws IOException {
        Path d = hwDir.resolve("wifi").resolve(safe(sessionId));
        Files.createDirectories(d);
        return d;
    }

    private static String safe(String s) { return s == null ? "x" : s.replaceAll("[^A-Za-z0-9_.-]", ""); }

    public List<Map<String, Object>> listDevices() {
        long now = System.currentTimeMillis();
        List<Map<String, Object>> out = new ArrayList<>();
        for (Map<String, Object> d : devices.values()) {
            Map<String, Object> c = new LinkedHashMap<>(d);
            long seen = ((Number) d.getOrDefault("lastSeenMs", 0L)).longValue();
            c.put("online", now - seen < 30000);
            out.add(c);
        }
        return out;
    }

    private Map<String, Object> wifiDevice(String type) {
        for (Map<String, Object> d : listDevices()) {
            if (type.equals(d.get("type")) && Boolean.TRUE.equals(d.get("online"))) return d;
        }
        return null;
    }

    private void loadDevices() {
        try {
            if (Files.exists(devicesFile)) {
                List<Map<String, Object>> list = mapper.readValue(devicesFile.toFile(), new TypeReference<List<Map<String, Object>>>() {});
                for (Map<String, Object> d : list) devices.put(String.valueOf(d.get("deviceId")), new LinkedHashMap<>(d));
            }
        } catch (Exception ignored) {}
    }

    private synchronized void saveDevices() {
        try {
            Files.createDirectories(hwDir);
            mapper.writerWithDefaultPrettyPrinter().writeValue(devicesFile.toFile(), new ArrayList<>(devices.values()));
        } catch (Exception ignored) {}
    }
}

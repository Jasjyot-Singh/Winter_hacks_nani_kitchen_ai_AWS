package com.naniskitchen.controller;

import com.naniskitchen.service.HardwareService;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.core.io.FileSystemResource;
import org.springframework.core.io.Resource;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.multipart.MultipartFile;

import java.nio.file.*;
import java.util.*;

/**
 * Hardware endpoints.
 *  /api/v1/hardware/...  - used by the phone app (status, mic test, recording sessions in 3 modes)
 *  /api/v1/devices/...   - used by ESP devices directly over Wi-Fi once the backend is deployed
 */
@RestController
@RequestMapping("/api/v1")
public class HardwareController {

    private final HardwareService hw;
    private final EditorController editor;

    public HardwareController(HardwareService hw, EditorController editor) {
        this.hw = hw;
        this.editor = editor;
    }

    // ------------------------------------------------------------------ app: status + hub control

    @GetMapping("/hardware/status")
    public Map<String, Object> status() {
        return hw.status();
    }

    @PostMapping("/hardware/hub/start")
    public Map<String, Object> startHub() {
        return hw.ensureHub();
    }

    @GetMapping("/hardware/ports")
    public Map<String, Object> ports() {
        Map<String, Object> r = hw.hubGet("/ports");
        return r != null ? r : Map.of("ports", List.of(), "error", "hardware hub offline");
    }

    @PostMapping("/hardware/mic/connect")
    public Map<String, Object> micConnect(@RequestBody(required = false) Map<String, Object> body) {
        hw.ensureHub();
        return hw.hubPost("/mic/connect", body == null ? Map.of() : body, 5);
    }

    @PostMapping("/hardware/mic/gain")
    public Map<String, Object> micGain(@RequestBody Map<String, Object> body) {
        return hw.hubPost("/mic/gain", body, 5);
    }

    @PostMapping("/hardware/mic/diag")
    public Map<String, Object> micDiag() {
        return hw.hubPost("/mic/diag", Map.of(), 5);
    }

    // ------------------------------------------------------------------ app: mic test

    @PostMapping("/hardware/mic/test/start")
    public ResponseEntity<Map<String, Object>> micTestStart() {
        Map<String, Object> s = hw.startSession(HardwareService.MODE_MIC_TEST, "Mic test");
        return s.containsKey("error") ? ResponseEntity.status(409).body(s) : ResponseEntity.ok(s);
    }

    @PostMapping("/hardware/mic/test/{sessionId}/stop")
    public Map<String, Object> micTestStop(@PathVariable String sessionId) throws Exception {
        return hw.stopSession(sessionId);
    }

    // ------------------------------------------------------------------ app: recording sessions (3 modes)

    @PostMapping("/hardware/sessions")
    public ResponseEntity<Map<String, Object>> startSession(@RequestBody Map<String, Object> body) {
        String mode = String.valueOf(body.getOrDefault("mode", HardwareService.MODE_PHONE));
        if (!List.of(HardwareService.MODE_PHONE, HardwareService.MODE_PHONE_CAM_HW_MIC, HardwareService.MODE_HW,
                HardwareService.MODE_HW_CAM_PHONE_MIC).contains(mode)) {
            return ResponseEntity.badRequest().body(Map.of("error", "unknown mode " + mode));
        }
        Map<String, Object> s = hw.startSession(mode, String.valueOf(body.getOrDefault("dishHint", "")));
        return s.containsKey("error") ? ResponseEntity.status(409).body(s) : ResponseEntity.ok(s);
    }

    /** Stops the hardware side. Mode 3 returns the finished clip; mode 2 waits for the phone video upload. */
    @PostMapping("/hardware/sessions/{sessionId}/stop")
    @SuppressWarnings("unchecked")
    public ResponseEntity<Map<String, Object>> stopSession(@PathVariable String sessionId) throws Exception {
        Map<String, Object> r = new LinkedHashMap<>(hw.stopSession(sessionId));
        if (HardwareService.MODE_HW.equals(r.get("mode")) && r.get("video") instanceof Map<?, ?> v && v.get("mp4Path") != null) {
            String title = String.valueOf(r.getOrDefault("dishHint", "")).isBlank() ? "Nani Camera Recording" : String.valueOf(r.get("dishHint"));
            r.put("clip", editor.registerClipFile(Paths.get(String.valueOf(v.get("mp4Path"))), title, "Nani Camera + Mic"));
        }
        return r.containsKey("error") && !r.containsKey("audio") ? ResponseEntity.status(409).body(r) : ResponseEntity.ok(r);
    }

    /** Mode 2: phone uploads its camera video; the backend swaps in the hardware mic audio (auto-synced). */
    @PostMapping("/hardware/sessions/{sessionId}/video")
    public ResponseEntity<Map<String, Object>> uploadPhoneVideo(@PathVariable String sessionId,
                                                                @RequestParam("file") MultipartFile file,
                                                                @RequestParam(value = "title", defaultValue = "") String title) throws Exception {
        Map<String, Object> s = hw.session(sessionId);
        if (s == null) return ResponseEntity.status(404).body(Map.of("error", "unknown session"));
        Path dir = hw.hardwareDir();
        Files.createDirectories(dir);
        Path phone = dir.resolve(sessionId + "_phone.mp4");
        Path merged = dir.resolve(sessionId + "_merged.mp4");
        file.transferTo(phone);
        Map<String, Object> merge = hw.mergePhoneVideo(sessionId, phone, merged);
        String t = !title.isBlank() ? title : (String.valueOf(s.getOrDefault("dishHint", "")).isBlank() ? "Phone Camera + Nani Mic" : String.valueOf(s.get("dishHint")));
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("merge", merge);
        if (Boolean.TRUE.equals(merge.get("ok")) && Files.exists(merged)) {
            out.put("clip", editor.registerClipFile(merged, t, "Phone Camera + Nani Mic"));
        } else {
            out.put("warning", "Could not merge the hardware audio - kept the phone's own audio.");
            out.put("clip", editor.registerClipFile(phone, t, "Live Camera"));
        }
        hw.finishSession(sessionId);
        return ResponseEntity.ok(out);
    }

    /** Mode 4: phone uploads the audio it recorded with its own mic; the backend lays it under the Nani camera video. */
    @PostMapping("/hardware/sessions/{sessionId}/audio")
    public ResponseEntity<Map<String, Object>> uploadPhoneAudio(@PathVariable String sessionId,
                                                                @RequestParam("file") MultipartFile file,
                                                                @RequestParam(value = "leadMs", defaultValue = "0") long leadMs,
                                                                @RequestParam(value = "title", defaultValue = "") String title) throws Exception {
        Map<String, Object> s = hw.session(sessionId);
        if (s == null) return ResponseEntity.status(404).body(Map.of("error", "unknown session"));
        Path dir = hw.hardwareDir();
        Files.createDirectories(dir);
        Path audio = dir.resolve(sessionId + "_phone.m4a");
        Path merged = dir.resolve(sessionId + "_merged.mp4");
        file.transferTo(audio);
        Map<String, Object> merge = hw.mergePhoneAudio(sessionId, audio, leadMs, merged);
        String t = !title.isBlank() ? title : (String.valueOf(s.getOrDefault("dishHint", "")).isBlank() ? "Nani Camera + Phone Mic" : String.valueOf(s.get("dishHint")));
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("merge", merge);
        if (Boolean.TRUE.equals(merge.get("ok")) && Files.exists(merged)) {
            out.put("clip", editor.registerClipFile(merged, t, "Nani Camera + Phone Mic"));
        } else if (merge.get("videoPath") != null && Files.exists(Paths.get(String.valueOf(merge.get("videoPath"))))) {
            out.put("warning", "Could not add the phone audio - saved the camera video without sound.");
            out.put("clip", editor.registerClipFile(Paths.get(String.valueOf(merge.get("videoPath"))), t, "Nani Camera"));
        } else {
            return ResponseEntity.status(409).body(Map.of("error", String.valueOf(merge.getOrDefault("error", "merge failed"))));
        }
        hw.finishSession(sessionId);
        return ResponseEntity.ok(out);
    }

    // ------------------------------------------------------------------ app: camera preview + controls

    @GetMapping("/hardware/camera/snapshot")
    public ResponseEntity<byte[]> cameraSnapshot() {
        byte[] jpg = hw.hubGetBytes("/camera/snapshot");
        if (jpg == null) return ResponseEntity.notFound().build();
        return ResponseEntity.ok().contentType(MediaType.IMAGE_JPEG)
                .header("Cache-Control", "no-store").body(jpg);
    }

    @PostMapping("/hardware/camera/control")
    public Map<String, Object> cameraControl(@RequestBody Map<String, Object> body) {
        return hw.hubPost("/camera/control", body, 5);
    }

    @PostMapping("/hardware/camera/connect")
    public Map<String, Object> cameraConnect(@RequestBody(required = false) Map<String, Object> body) {
        hw.ensureHub();
        return hw.hubPost("/camera/connect", body == null ? Map.of() : body, 5);
    }

    @DeleteMapping("/hardware/sessions/{sessionId}")
    public Map<String, Object> cancelSession(@PathVariable String sessionId) {
        return hw.cancelSession(sessionId);
    }

    @GetMapping("/hardware/files/{name}")
    public ResponseEntity<Resource> file(@PathVariable String name) {
        if (!name.matches("[A-Za-z0-9_.-]+") || name.contains("..")) return ResponseEntity.badRequest().build();
        Path p = hw.hardwareDir().resolve(name);
        if (!Files.exists(p)) return ResponseEntity.notFound().build();
        MediaType type = name.endsWith(".wav") ? MediaType.parseMediaType("audio/wav")
                : name.endsWith(".mp4") ? MediaType.parseMediaType("video/mp4") : MediaType.APPLICATION_OCTET_STREAM;
        return ResponseEntity.ok().contentType(type).body(new FileSystemResource(p));
    }

    // ------------------------------------------------------------------ devices over Wi-Fi (after deployment)

    private boolean authorized(HttpServletRequest req) {
        return hw.deviceAuthorized(req.getHeader("X-Device-Key"), req.getRemoteAddr());
    }

    @GetMapping("/devices")
    public List<Map<String, Object>> devices() {
        return hw.listDevices();
    }

    @PostMapping("/devices/register")
    public ResponseEntity<Map<String, Object>> register(@RequestBody Map<String, Object> body, HttpServletRequest req) {
        if (!authorized(req)) return ResponseEntity.status(401).body(Map.of("error", "bad device key"));
        return ResponseEntity.ok(hw.registerDevice(body, req.getRemoteAddr()));
    }

    @PostMapping("/devices/{deviceId}/commands/next")
    public ResponseEntity<Map<String, Object>> nextCommand(@PathVariable String deviceId, HttpServletRequest req) {
        if (!authorized(req)) return ResponseEntity.status(401).body(Map.of("error", "bad device key"));
        return ResponseEntity.ok(hw.nextCommand(deviceId));
    }

    @PostMapping(value = "/devices/{deviceId}/audio", consumes = MediaType.ALL_VALUE)
    public ResponseEntity<Map<String, Object>> audio(@PathVariable String deviceId, @RequestParam String sessionId,
                                                     @RequestBody byte[] pcm, HttpServletRequest req) throws Exception {
        if (!authorized(req)) return ResponseEntity.status(401).body(Map.of("error", "bad device key"));
        return ResponseEntity.ok(hw.acceptAudioChunk(deviceId, sessionId, pcm));
    }

    @PostMapping(value = "/devices/{deviceId}/frame", consumes = MediaType.ALL_VALUE)
    public ResponseEntity<Map<String, Object>> frame(@PathVariable String deviceId, @RequestParam String sessionId,
                                                     @RequestBody byte[] jpeg, HttpServletRequest req) throws Exception {
        if (!authorized(req)) return ResponseEntity.status(401).body(Map.of("error", "bad device key"));
        return ResponseEntity.ok(hw.acceptFrame(deviceId, sessionId, jpeg));
    }
}

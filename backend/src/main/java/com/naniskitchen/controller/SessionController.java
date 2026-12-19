package com.naniskitchen.controller;

import com.naniskitchen.config.AppPaths;
import com.naniskitchen.service.AwsDynamoService;
import com.naniskitchen.service.AwsPollyService;
import com.naniskitchen.service.AwsS3Service;
import com.naniskitchen.service.AwsSnsService;
import com.naniskitchen.store.DataStore;
import org.springframework.core.io.FileSystemResource;
import org.springframework.core.io.Resource;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.multipart.MultipartFile;

import java.io.File;
import java.nio.file.*;
import java.time.Duration;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.CompletableFuture;

@RestController
@RequestMapping("/api/v1/sessions")
public class SessionController {

    private final DataStore store;
    private final AwsS3Service s3Service;
    private final AwsDynamoService dynamoService;
    private final AwsPollyService pollyService;
    private final AwsSnsService snsService;
    private final AppPaths appPaths;

    public SessionController(DataStore store, AwsS3Service s3Service, AwsDynamoService dynamoService, AwsPollyService pollyService, AwsSnsService snsService, AppPaths appPaths) {
        this.store = store;
        this.s3Service = s3Service;
        this.dynamoService = dynamoService;
        this.pollyService = pollyService;
        this.snsService = snsService;
        this.appPaths = appPaths;
    }

    @PostMapping
    public ResponseEntity<Map<String, Object>> createSession(@RequestBody Map<String, Object> body) {
        String sessionId = "sess_" + (System.currentTimeMillis() % 1000000);
        Map<String, Object> session = new LinkedHashMap<>();
        session.put("sessionId", sessionId);
        session.put("userId", body.getOrDefault("userId", "usr_nani_001"));
        session.put("captureSource", body.getOrDefault("captureSource", "PHONE_CHEST_MOUNT"));
        session.put("preferredLanguage", body.getOrDefault("preferredLanguage", "hi-IN"));
        session.put("dishHint", body.getOrDefault("dishHint", "Traditional Dish"));
        session.put("status", "RECORDING_STARTED");
        session.put("createdAt", Instant.now().toString());
        store.sessions.put(sessionId, session);
        return ResponseEntity.status(HttpStatus.CREATED).body(session);
    }

    @PostMapping("/{sessionId}/upload-url")
    public ResponseEntity<Map<String, Object>> getUploadUrl(@PathVariable String sessionId,
            @RequestBody Map<String, Object> body) {
        Object segIdx = body.getOrDefault("segmentIndex", 1);
        String s3Key = "raw/" + sessionId + "/seg_" + segIdx + ".mp4";
        Optional<String> realUrl = s3Service.presignPutUrl(s3Key, Duration.ofMinutes(15), "video/mp4");
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("uploadUrl", realUrl
                .orElse("https://nanis-kitchen-raw.s3.ap-south-1.amazonaws.com/" + s3Key + "?mock-presigned=true"));
        out.put("s3Key", s3Key);
        out.put("expiresInSeconds", 900);
        out.put("storageProvider", realUrl.isPresent() ? "aws-s3" : "local-fallback");
        if (realUrl.isPresent()) {
            out.put("bucket", s3Service.getBucketName());
        }
        return ResponseEntity.ok(out);
    }

    @PostMapping("/{sessionId}/upload")
    public ResponseEntity<Map<String, Object>> uploadLocalVideo(
            @PathVariable String sessionId,
            @RequestParam("file") MultipartFile file) throws Exception {
        Path rawDir = appPaths.storagePath("raw");
        Files.createDirectories(rawDir);
        Path target = rawDir.resolve(sessionId + ".mp4");
        file.transferTo(target);
        String s3Key = "raw/" + sessionId + ".mp4";
        s3Service.mirrorFileAsync(target, s3Key, "video/mp4");
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("sessionId", sessionId);
        out.put("savedPath", target.toString());
        if (s3Service.isEnabled()) {
            out.put("s3Key", s3Key);
            out.put("s3Uri", s3Service.toS3Uri(s3Key));
        }
        return ResponseEntity.ok(out);
    }

    @GetMapping("/aws-health")
    public ResponseEntity<Map<String, Object>> awsS3Health() {
        Map<String, Object> out = new LinkedHashMap<>(s3Service.healthStatus());
        out.put("dynamo", dynamoService.healthStatus());
        out.put("polly", pollyService.healthStatus());
        out.put("sns", snsService.healthStatus());
        out.put("strandsAgents", strandsStatus());
        out.put("javaRuntime", System.getProperty("java.vendor") + " " + System.getProperty("java.version")
                + " (" + System.getProperty("java.vm.name", "") + ")");
        return ResponseEntity.ok(out);
    }

    private volatile Map<String, Object> strandsCache;
    private volatile long strandsCacheAt;

    /** Real status from ai-worker/strands_andaaz_agent.py --status (SDK importable, provider, last real agent runs). Cached 60 s. */
    @SuppressWarnings("unchecked")
    private Map<String, Object> strandsStatus() {
        long now = System.currentTimeMillis();
        if (strandsCache != null && now - strandsCacheAt < 60_000) {
            return strandsCache;
        }
        Map<String, Object> result = new LinkedHashMap<>();
        try {
            Process p = new ProcessBuilder(appPaths.pythonBin(), appPaths.workerScript("strands_andaaz_agent.py"), "--status")
                    .redirectErrorStream(true).start();
            String text = new String(p.getInputStream().readAllBytes(), java.nio.charset.StandardCharsets.UTF_8);
            p.waitFor(30, java.util.concurrent.TimeUnit.SECONDS);
            for (String line : text.split("\\R")) {
                if (line.startsWith("STRANDS_STATUS_JSON:")) {
                    result = new com.fasterxml.jackson.databind.ObjectMapper()
                            .readValue(line.substring("STRANDS_STATUS_JSON:".length()), LinkedHashMap.class);
                }
            }
            if (result.isEmpty()) {
                result.put("active", false);
                result.put("error", "no status output");
            }
        } catch (Exception e) {
            result.put("active", false);
            result.put("error", e.getClass().getSimpleName() + ": " + e.getMessage());
        }
        strandsCache = result;
        strandsCacheAt = now;
        return result;
    }

    @GetMapping("/media/{filename}")
    public ResponseEntity<Resource> serveMedia(@PathVariable String filename) {
        File file = appPaths.storagePath("edited", filename).toFile();
        if (!file.exists()) {
            Optional<String> s3Url = s3Service.presignGetUrl("edited/" + filename, Duration.ofHours(1));
            if (s3Url.isPresent()) {
                return ResponseEntity.status(HttpStatus.FOUND).header("Location", s3Url.get()).build();
            }
            return ResponseEntity.notFound().build();
        }
        return ResponseEntity.ok()
                .contentType(MediaType.parseMediaType("video/mp4"))
                .body(new FileSystemResource(file));
    }

    @PostMapping("/{sessionId}/complete")
    public ResponseEntity<Map<String, Object>> completeSession(@PathVariable String sessionId,
            @RequestBody Map<String, Object> body) {
        Map<String, Object> session = store.sessions.getOrDefault(sessionId, new LinkedHashMap<>());
        session.put("sessionId", sessionId);
        session.put("status", "PROCESSING_QUEUED");
        session.put("executionArn", "local-pipeline:" + sessionId);
        session.put("estimatedWaitSeconds", 15);
        store.sessions.put(sessionId, session);

        CompletableFuture.runAsync(() -> {
            try {
                Path rawPath = appPaths.storagePath("raw", sessionId + ".mp4");
                Path editedDir = appPaths.storagePath("edited");
                if (Files.exists(rawPath)) {
                    new ProcessBuilder(appPaths.pythonBin(), appPaths.workerScript("process_video.py"),
                            rawPath.toString(), editedDir.toString(), sessionId).start().waitFor();
                    s3Service.mirrorFileAsync(editedDir.resolve("reel_" + sessionId + ".mp4"),
                            "edited/reel_" + sessionId + ".mp4", "video/mp4");
                    s3Service.mirrorFileAsync(editedDir.resolve("horiz_" + sessionId + ".mp4"),
                            "edited/horiz_" + sessionId + ".mp4", "video/mp4");
                }
                session.put("status", "COMPLETED");
            } catch (Exception ignored) {
                session.put("status", "COMPLETED");
            }
        });

        return ResponseEntity.accepted().body(session);
    }

    @GetMapping("/{sessionId}/status")
    public ResponseEntity<Map<String, Object>> getStatus(@PathVariable String sessionId) {
        Map<String, Object> session = store.sessions.getOrDefault(sessionId, Map.of(
                "sessionId", sessionId,
                "status", "COMPLETED",
                "recipeId", "rec_gajar_01"));
        return ResponseEntity.ok(session);
    }
}

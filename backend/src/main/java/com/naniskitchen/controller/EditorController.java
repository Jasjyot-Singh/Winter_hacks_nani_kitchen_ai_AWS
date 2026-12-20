package com.naniskitchen.controller;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.naniskitchen.config.AppPaths;
import com.naniskitchen.service.AwsS3Service;
import com.naniskitchen.service.AwsSnsService;
import com.naniskitchen.service.ConversationalAgentClient;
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
import java.util.*;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.Semaphore;
import java.util.concurrent.TimeUnit;
import java.util.stream.Stream;

@RestController
@RequestMapping("/api/v1/editor")
public class EditorController {

    private static final int MAX_CLIPS_PER_EDIT = 10;
    private static final long MAX_UPLOAD_BYTES = 250L * 1024L * 1024L;
    private static final Semaphore RENDER_LOCK = new Semaphore(1, true);

    private final Path clipsDir;
    private final Path editedDir;
    private final Path libraryFile;
    private final List<Map<String, Object>> clipDb = new CopyOnWriteArrayList<>();
    private final ObjectMapper mapper = new ObjectMapper();
    private final DataStore store;
    private final ConversationalAgentClient agentClient;
    private final RecipeController recipeController;
    private final AwsS3Service s3Service;
    private final AwsSnsService snsService;
    private final AppPaths appPaths;

    public EditorController(DataStore store, ConversationalAgentClient agentClient, RecipeController recipeController, AwsS3Service s3Service, AwsSnsService snsService, AppPaths appPaths) {
        this.store = store;
        this.agentClient = agentClient;
        this.recipeController = recipeController;
        this.s3Service = s3Service;
        this.snsService = snsService;
        this.appPaths = appPaths;
        this.clipsDir = appPaths.storagePath("clips");
        this.editedDir = appPaths.storagePath("edited");
        this.libraryFile = appPaths.storagePath("edited_library.json");
        loadSamplesIntoDb();
    }

    private synchronized void loadSamplesIntoDb() {
        try {
            Files.createDirectories(clipsDir);
            Files.createDirectories(editedDir);
            Set<String> knownFilenames = new HashSet<>();
            for (Map<String, Object> existing : clipDb) {
                knownFilenames.add(String.valueOf(existing.get("filename")));
            }
            List<Path> mp4s;
            try (Stream<Path> s = Files.list(clipsDir)) {
                mp4s = s.filter(p -> p.toString().toLowerCase().endsWith(".mp4"))
                        .sorted(Comparator.comparing((Path p) -> {
                            String n = p.getFileName().toString().toLowerCase();
                            return n.contains("comfort_food") || n.startsWith("clip_") ? 0 : 1;
                        }).thenComparing(p -> p.getFileName().toString()))
                        .toList();
            }
            int idx = clipDb.size() + 1;
            for (Path p : mp4s) {
                String fn = p.getFileName().toString();
                if (knownFilenames.contains(fn)) continue;
                String id = "clip_" + idx;
                String quality = fn.contains("uhd") ? "4K Vertical" : (fn.contains("hd") || fn.contains("720p") ? "720p/HD Video" : "Uploaded Recording");
                String label = fn.contains("comfort_food")
                        ? "1 Hr Comfort Food Recipes (720p)"
                        : (fn.startsWith("clip_") ? "Uploaded Recording #" + idx + " (" + fn + ")" : "Cooking Clip #" + idx + " (" + fn.substring(0, Math.min(8, fn.length())) + ")");
                Map<String, Object> item = new LinkedHashMap<>();
                item.put("clipId", id);
                item.put("title", label);
                item.put("filename", fn);
                item.put("source", quality);
                item.put("videoUrl", appPaths.publicUrl("/api/v1/editor/media/" + fn));
                clipDb.add(item);
                knownFilenames.add(fn);
                idx++;
            }
        } catch (Exception ignored) {}
    }

    @GetMapping("/clips")
    public ResponseEntity<List<Map<String, Object>>> listClips() {
        loadSamplesIntoDb();
        return ResponseEntity.ok(clipDb);
    }

    @PostMapping("/clips/upload")
    public ResponseEntity<Map<String, Object>> uploadClip(
            @RequestParam("file") MultipartFile file,
            @RequestParam(value = "title", defaultValue = "My Kitchen Clip") String title,
            @RequestParam(value = "source", defaultValue = "Gallery / Camera") String source) throws Exception {
        if (file.getSize() > MAX_UPLOAD_BYTES) {
            return ResponseEntity.status(HttpStatus.PAYLOAD_TOO_LARGE)
                    .body(Map.of("error", "Clip exceeds 250 MB safety limit"));
        }
        Files.createDirectories(clipsDir);
        String id = "clip_" + (System.currentTimeMillis() % 1000000);
        String filename = id + ".mp4";
        Path target = clipsDir.resolve(filename);
        file.transferTo(target);
        String s3Key = "clips/" + filename;
        s3Service.mirrorFileAsync(target, s3Key, "video/mp4");

        Map<String, Object> item = new LinkedHashMap<>();
        item.put("clipId", id);
        item.put("title", title);
        item.put("filename", filename);
        item.put("source", source);
        item.put("videoUrl", appPaths.publicUrl("/api/v1/editor/media/" + filename));
        if (s3Service.isEnabled()) {
            item.put("s3Key", s3Key);
            item.put("s3Uri", s3Service.toS3Uri(s3Key));
        }
        clipDb.add(0, item);
        return ResponseEntity.ok(item);
    }

    /** Adds an already-recorded MP4 (e.g. from the hardware camera/mic) to the editor clip list. */
    public Map<String, Object> registerClipFile(Path source, String title, String sourceLabel) throws Exception {
        Files.createDirectories(clipsDir);
        String id = "clip_" + (System.currentTimeMillis() % 1000000);
        String filename = id + ".mp4";
        Path target = clipsDir.resolve(filename);
        Files.copy(source, target, StandardCopyOption.REPLACE_EXISTING);
        String s3Key = "clips/" + filename;
        s3Service.mirrorFileAsync(target, s3Key, "video/mp4");
        Map<String, Object> item = new LinkedHashMap<>();
        item.put("clipId", id);
        item.put("title", title);
        item.put("filename", filename);
        item.put("source", sourceLabel);
        item.put("videoUrl", appPaths.publicUrl("/api/v1/editor/media/" + filename));
        if (s3Service.isEnabled()) {
            item.put("s3Key", s3Key);
            item.put("s3Uri", s3Service.toS3Uri(s3Key));
        }
        clipDb.add(0, item);
        return item;
    }

    @GetMapping("/media/{filename}")
    public ResponseEntity<Resource> serveMedia(@PathVariable String filename) {
        File clipFile = clipsDir.resolve(filename).toFile();
        File editedFile = editedDir.resolve(filename).toFile();
        File target = editedFile.exists() ? editedFile : clipFile;
        if (!target.exists()) {
            Optional<String> s3Url = s3Service.presignGetUrl("edited/" + filename, Duration.ofHours(1))
                    .or(() -> s3Service.presignGetUrl("clips/" + filename, Duration.ofHours(1)));
            if (s3Url.isPresent()) {
                return ResponseEntity.status(HttpStatus.FOUND).header("Location", s3Url.get()).build();
            }
            return ResponseEntity.notFound().build();
        }
        return ResponseEntity.ok()
                .contentType(MediaType.parseMediaType("video/mp4"))
                .body(new FileSystemResource(target));
    }

    private synchronized List<Map<String, Object>> readLibrary() {
        try {
            if (Files.exists(libraryFile)) {
                return mapper.readValue(libraryFile.toFile(), new com.fasterxml.jackson.core.type.TypeReference<List<Map<String, Object>>>() {});
            }
        } catch (Exception ignored) {}
        return new ArrayList<>();
    }

    /** Every AI-edited video the app produces is recorded here, so the Library and the Home counter show real numbers. */
    private synchronized void recordEdited(String filename, String title) {
        try {
            List<Map<String, Object>> lib = readLibrary();
            Map<String, Object> e = new LinkedHashMap<>();
            e.put("videoId", filename.replace(".mp4", ""));
            e.put("filename", filename);
            e.put("title", title);
            e.put("createdAt", java.time.Instant.now().toString());
            e.put("videoUrl", appPaths.publicUrl("/api/v1/editor/media/" + filename));
            lib.add(0, e);
            Files.createDirectories(libraryFile.getParent());
            mapper.writerWithDefaultPrettyPrinter().writeValue(libraryFile.toFile(), lib);
            store.syncEditedReelAsync(e);
        } catch (Exception ex) {
            System.err.println("[editor] could not record edited video: " + ex);
        }
    }

    /**
     * After a video is edited, write a recipe card for every distinct dish cooked in it (from its transcript) and add it to the
     * recipe book, unless a recipe or menu item for that dish already exists. Never blocks or fails the video edit.
     */
    private List<Map<String, Object>> autoSaveRecipes(List<?> transcripts, Map<?, ?> understanding, Map<?, ?> fromVideo) {
        List<Map<String, Object>> saved = new ArrayList<>();
        // The editor already wrote the card (Hindi measures converted, cook's voice only, steps seen on camera) or found
        // that the book has this dish: use that instead of a second, less informed pass over the raw transcript.
        String status = String.valueOf(fromVideo == null ? "" : fromVideo.get("status"));
        if ("exists".equals(status) || "off".equals(status) || "none".equals(status) || "no_speech".equals(status)) return saved;
        if ("draft".equals(status) && fromVideo.get("recipes") instanceof List<?> drafts) {
            for (Object o : drafts) saveVideoRecipe(o, saved);
            return saved;
        }
        try {
            StringBuilder text = new StringBuilder();
            for (Object t : transcripts) {
                if (t instanceof Map<?, ?> m && m.get("fullText") != null) text.append(m.get("fullText")).append("\n");
            }
            if (text.toString().trim().length() < 80) return saved;
            List<String> dishes = new ArrayList<>();
            if (understanding.get("recipesFound") instanceof List<?> rf) {
                for (Object o : rf) if (o instanceof Map<?, ?> m && m.get("dishName") != null) dishes.add(String.valueOf(m.get("dishName")));
            }
            Map<String, Object> in = new LinkedHashMap<>();
            in.put("transcript", text.toString());
            in.put("dishes", dishes);
            Path tmp = Files.createTempFile("video_recipes_", ".json");
            Files.writeString(tmp, mapper.writeValueAsString(in), java.nio.charset.StandardCharsets.UTF_8);
            Process p = new ProcessBuilder(appPaths.pythonBin(), appPaths.workerScript("video_recipes.py"), "--in-file", tmp.toString()).redirectErrorStream(true).start();
            String out = new String(p.getInputStream().readAllBytes(), java.nio.charset.StandardCharsets.UTF_8);
            p.waitFor();
            Files.deleteIfExists(tmp);
            for (String line : out.split("\\r?\\n")) {
                if (!line.startsWith("VIDEO_RECIPES_JSON:")) continue;
                Map<?, ?> parsed = mapper.readValue(line.substring("VIDEO_RECIPES_JSON:".length()), Map.class);
                if (!(parsed.get("recipes") instanceof List<?> recs)) break;
                for (Object o : recs) saveVideoRecipe(o, saved);
                break;
            }
        } catch (Exception e) {
            System.err.println("[editor] auto recipe failed: " + e);
        }
        return saved;
    }

    /** Adds one recipe written from a video to the book, unless the book (or a menu item with a recipe) already has the dish. */
    private void saveVideoRecipe(Object o, List<Map<String, Object>> saved) {
        if (!(o instanceof Map<?, ?> rm)) return;
        String title = String.valueOf(rm.get("title") == null ? "" : rm.get("title")).trim();
        if (title.isEmpty()) return;
        boolean exists = store.recipes.values().stream().anyMatch(r -> RecipeController.sameDish(String.valueOf(r.get("title")), title))
                || store.menuItems.stream().anyMatch(mi -> RecipeController.sameDish(String.valueOf(mi.get("name")), title)
                    && store.recipes.values().stream().anyMatch(r -> RecipeController.sameDish(String.valueOf(r.get("title")), String.valueOf(mi.get("name")))));
        if (exists) return;
        @SuppressWarnings("unchecked")
        Map<String, Object> body = new LinkedHashMap<>((Map<String, Object>) rm);
        body.put("source", "video");
        ResponseEntity<Map<String, Object>> r = recipeController.createRecipe(body);
        if (r.getBody() != null && r.getBody().get("recipeId") != null) {
            saved.add(new LinkedHashMap<>(Map.of("recipeId", r.getBody().get("recipeId"), "title", title)));
        }
    }

    @GetMapping("/edited")
    public ResponseEntity<List<Map<String, Object>>> editedLibrary() {
        List<Map<String, Object>> lib = new ArrayList<>();
        for (Map<String, Object> e : readLibrary()) {
            if (Files.exists(editedDir.resolve(String.valueOf(e.get("filename"))))) lib.add(e);
        }
        return ResponseEntity.ok(lib);
    }

    @DeleteMapping("/edited/{videoId}")
    public synchronized ResponseEntity<List<Map<String, Object>>> removeEdited(@PathVariable String videoId) throws Exception {
        List<Map<String, Object>> lib = readLibrary();
        lib.removeIf(e -> videoId.equals(String.valueOf(e.get("videoId"))));
        mapper.writerWithDefaultPrettyPrinter().writeValue(libraryFile.toFile(), lib);
        store.deleteEditedReelCloudAsync(videoId);
        return ResponseEntity.ok(lib);
    }

    @PostMapping("/merge-edit")
    public ResponseEntity<Map<String, Object>> mergeAndEdit(@RequestBody Map<String, Object> body) throws Exception {
        @SuppressWarnings("unchecked")
        List<String> clipIds = (List<String>) body.getOrDefault("clipIds", List.of());
        @SuppressWarnings("unchecked")
        List<String> customCaptions = (List<String>) body.getOrDefault("customCaptions", List.of());
        String format = String.valueOf(body.getOrDefault("format", "VERTICAL_9_16"));
        boolean addCaptions = Boolean.parseBoolean(String.valueOf(body.getOrDefault("addCaptions", true)));
        String title = String.valueOf(body.getOrDefault("title", "Nani's Kitchen Special"));
        String prompt = String.valueOf(body.getOrDefault("prompt", ""));

        Map<String, Object> config = buildConfigFromMap(body, format, addCaptions, title);
        return runMergeEditInternal(clipIds, customCaptions, prompt, config);
    }

    // ---- Background edit jobs: a render can take longer than an HTTP request may stay open (e.g. on a small EC2 instance),
    // so clients can start an edit here and poll for the result. /merge-edit and /ai-command keep working as before.
    private static final Map<String, Map<String, Object>> EDIT_JOBS = new java.util.concurrent.ConcurrentHashMap<>();

    @PostMapping("/jobs")
    public ResponseEntity<Map<String, Object>> startEditJob(@RequestBody Map<String, Object> body) {
        String kind = String.valueOf(body.getOrDefault("kind", "merge-edit"));
        if (!kind.equals("merge-edit") && !kind.equals("ai-command")) {
            return ResponseEntity.badRequest().body(Map.of("error", "kind must be merge-edit or ai-command"));
        }
        boolean busy = EDIT_JOBS.values().stream().anyMatch(j -> "RUNNING".equals(j.get("status")));
        if (busy) {
            return ResponseEntity.status(HttpStatus.TOO_MANY_REQUESTS)
                    .body(Map.of("error", "Another AI video edit is rendering right now. Please try again when it finishes."));
        }
        String jobId = "job_" + System.currentTimeMillis();
        Map<String, Object> job = new java.util.concurrent.ConcurrentHashMap<>();
        job.put("jobId", jobId);
        job.put("kind", kind);
        job.put("status", "RUNNING");
        job.put("startedAt", java.time.Instant.now().toString());
        EDIT_JOBS.put(jobId, job);
        // keep the map small: drop finished jobs older than the 20 most recent
        if (EDIT_JOBS.size() > 20) {
            EDIT_JOBS.values().stream().filter(j -> !"RUNNING".equals(j.get("status")))
                    .map(j -> String.valueOf(j.get("jobId"))).sorted().limit(EDIT_JOBS.size() - 20).toList()
                    .forEach(EDIT_JOBS::remove);
        }
        Thread t = new Thread(() -> {
            try {
                ResponseEntity<Map<String, Object>> r = kind.equals("ai-command") ? handleAiCommand(body) : mergeAndEdit(body);
                job.put("httpStatus", r.getStatusCode().value());
                job.put("result", r.getBody() == null ? Map.of() : r.getBody());
                job.put("status", r.getStatusCode().is2xxSuccessful() ? "DONE" : "FAILED");
            } catch (Exception e) {
                job.put("httpStatus", 500);
                job.put("result", Map.of("error", "Video edit failed: " + e.getMessage()));
                job.put("status", "FAILED");
            }
            job.put("finishedAt", java.time.Instant.now().toString());
        }, "edit-" + jobId);
        t.setDaemon(true);
        t.start();
        return ResponseEntity.accepted().body(Map.of("jobId", jobId, "status", "RUNNING"));
    }

    @GetMapping("/jobs/{jobId}")
    public ResponseEntity<Map<String, Object>> getEditJob(@PathVariable String jobId) {
        Map<String, Object> job = EDIT_JOBS.get(jobId);
        if (job == null) return ResponseEntity.status(HttpStatus.NOT_FOUND).body(Map.of("error", "Unknown job " + jobId));
        return ResponseEntity.ok(job);
    }

    @GetMapping("/ai-history")
    public ResponseEntity<List<Map<String, String>>> getEditorHistory() {
        return ResponseEntity.ok(store.editorChatHistory);
    }

    @DeleteMapping("/ai-history")
    public ResponseEntity<Map<String, Object>> clearEditorHistory() {
        store.editorChatHistory.clear();
        store.editorChatHistory.add(new LinkedHashMap<>(Map.of(
                "sender", "ai",
                "text", "Namaste Nani! Fresh Video Editor session started. Tell me what video look you want or ask for suggestions!"
        )));
        return ResponseEntity.ok(Map.of("status", "CLEARED"));
    }

    @PostMapping("/ai-command")
    public ResponseEntity<Map<String, Object>> handleAiCommand(@RequestBody Map<String, Object> body) throws Exception {
        String command = String.valueOf(body.getOrDefault("command", "")).trim();
        if (command.isEmpty()) {
            return ResponseEntity.badRequest().body(Map.of("error", "Command cannot be empty"));
        }

        if (clipDb.isEmpty()) {
            loadSamplesIntoDb();
        }

        @SuppressWarnings("unchecked")
        List<String> requestedClipIds = (List<String>) body.getOrDefault("clipIds", List.of());
        @SuppressWarnings("unchecked")
        List<String> customCaptions = (List<String>) body.getOrDefault("customCaptions", List.of());
        @SuppressWarnings("unchecked")
        Map<String, Object> currentConfig = body.get("currentConfig") instanceof Map<?, ?> m
                ? new LinkedHashMap<>((Map<String, Object>) m)
                : new LinkedHashMap<>();

        List<Map<String, Object>> availableClips = new ArrayList<>();
        for (Map<String, Object> c : clipDb) {
            availableClips.add(Map.of(
                    "id", String.valueOf(c.get("clipId")),
                    "title", String.valueOf(c.get("title"))
            ));
        }

        Map<String, Object> agentPayload = new LinkedHashMap<>();
        agentPayload.put("domain", "video_editor");
        agentPayload.put("message", command);
        agentPayload.put("history", store.editorChatHistory);
        agentPayload.put("availableClips", availableClips);
        agentPayload.put("currentConfig", currentConfig);
        agentPayload.put("selectedClipIds", requestedClipIds);

        Map<String, Object> parsedResult = agentClient.invokeAgent(agentPayload);
        String providerUsed = String.valueOf(parsedResult.getOrDefault("providerUsed", "local_fallback"));

        @SuppressWarnings("unchecked")
        Map<String, Object> appliedConfig = parsedResult.get("appliedConfig") instanceof Map<?, ?> ac
                ? new LinkedHashMap<>((Map<String, Object>) ac)
                : buildConfigFromMap(currentConfig, "VERTICAL_9_16", true, "Nani's Kitchen Special");

        List<String> finalClipIds = new ArrayList<>();
        if (parsedResult.get("selectedClipIds") instanceof List<?> sc && !sc.isEmpty()) {
            for (Object o : sc) finalClipIds.add(String.valueOf(o));
        } else if (requestedClipIds != null && !requestedClipIds.isEmpty()) {
            finalClipIds.addAll(requestedClipIds);
        } else {
            for (int i = 0; i < Math.min(3, clipDb.size()); i++) {
                finalClipIds.add(String.valueOf(clipDb.get(i).get("clipId")));
            }
        }

        boolean shouldExecute = Boolean.TRUE.equals(parsedResult.get("shouldExecuteEdit"));
        String reply = String.valueOf(parsedResult.getOrDefault("reply",
                "Done, Nani! I updated your video settings."));

        Map<String, Object> editedResult = null;
        if (shouldExecute && !finalClipIds.isEmpty()) {
            ResponseEntity<Map<String, Object>> editResp = runMergeEditInternal(
                    finalClipIds, customCaptions, command, appliedConfig);
            if (editResp.getStatusCode().is2xxSuccessful()) {
                editedResult = editResp.getBody();
            } else {
                reply = "Sorry Nani, the video render hit a hiccup. Please try again with fewer clips.";
            }
        }

        store.editorChatHistory.add(Map.of("sender", "user", "text", command));
        store.editorChatHistory.add(Map.of("sender", "ai", "text", reply));
        if (store.editorChatHistory.size() > 30) {
            store.editorChatHistory.subList(0, store.editorChatHistory.size() - 30).clear();
        }

        Map<String, Object> resp = new LinkedHashMap<>();
        resp.put("reply", reply);
        resp.put("providerUsed", providerUsed);
        resp.put("shouldExecuteEdit", shouldExecute);
        resp.put("appliedConfig", appliedConfig);
        resp.put("selectedClipIds", shouldExecute ? finalClipIds : requestedClipIds);
        if (editedResult != null) {
            resp.put("editedResult", editedResult);
        }
        return ResponseEntity.ok(resp);
    }

    private Map<String, Object> buildConfigFromMap(Map<String, Object> src, String format, boolean addCaptions, String title) {
        Map<String, Object> cfg = new LinkedHashMap<>();
        if (src.get("stylePreset") != null) cfg.put("stylePreset", String.valueOf(src.get("stylePreset")));
        cfg.put("captionStyle", String.valueOf(src.getOrDefault("captionStyle", "auto")));
        cfg.put("captionAnimation", String.valueOf(src.getOrDefault("captionAnimation", "auto")));
        cfg.put("captionColor", String.valueOf(src.getOrDefault("captionColor", "")));
        cfg.put("captionHighlightColor", String.valueOf(src.getOrDefault("captionHighlightColor", "")));
        cfg.put("captionBgColor", String.valueOf(src.getOrDefault("captionBgColor", "")));
        cfg.put("captionFontSize", String.valueOf(src.getOrDefault("captionFontSize", "medium")));
        cfg.put("captionPosition", String.valueOf(src.getOrDefault("captionPosition", "bottom")));
        cfg.put("musicTrack", String.valueOf(src.getOrDefault("musicTrack", "auto")));
        cfg.put("colorLook", String.valueOf(src.getOrDefault("colorLook", "auto")));
        cfg.put("transition", String.valueOf(src.getOrDefault("transition", "auto")));
        cfg.put("clipDuration", Double.parseDouble(String.valueOf(src.getOrDefault("clipDuration", 3.0))));
        cfg.put("speed", Double.parseDouble(String.valueOf(src.getOrDefault("speed", 1.0))));
        cfg.put("showStepBadges", Boolean.parseBoolean(String.valueOf(src.getOrDefault("showStepBadges", true))));
        cfg.put("showOutro", Boolean.parseBoolean(String.valueOf(src.getOrDefault("showOutro", true))));
        cfg.put("smartSequence", Boolean.parseBoolean(String.valueOf(src.getOrDefault("smartSequence", true))));
        cfg.put("editMode", String.valueOf(src.getOrDefault("editMode", "full_story")));
        if (src.get("targetDurationSec") != null) cfg.put("targetDurationSec", src.get("targetDurationSec"));
        // New AI-editor options ("auto" lets the video-vibe analysis decide)
        cfg.put("vfxLevel", String.valueOf(src.getOrDefault("vfxLevel", "auto")));
        cfg.put("particles", String.valueOf(src.getOrDefault("particles", "auto")));
        cfg.put("captionFont", String.valueOf(src.getOrDefault("captionFont", "auto")));
        cfg.put("language", String.valueOf(src.getOrDefault("language", "en")));
        // Options set through the AI Video Director chat (hook/CTA wording, fonts, stickers, jump cuts)
        for (String k : List.of("hookHeadline", "ctaText", "titleFont", "catchLevel", "introText", "speechLanguage")) {
            if (src.get(k) != null && !String.valueOf(src.get(k)).isBlank()) cfg.put(k, String.valueOf(src.get(k)));
        }
        for (String k : List.of("stickers", "jumpCuts", "onlyMainVoice", "autoRecipe")) {
            if (src.get(k) != null) cfg.put(k, Boolean.parseBoolean(String.valueOf(src.get(k))));
        }
        // Content instructions from the AI Video Director chat (what to trim / include / remove)
        if (src.get("editorNotes") != null && !String.valueOf(src.get("editorNotes")).isBlank()) cfg.put("editorNotes", String.valueOf(src.get("editorNotes")));
        if (src.get("mustInclude") instanceof List<?> mi && !mi.isEmpty()) cfg.put("mustInclude", mi);
        if (src.get("maxShotSec") != null) {
            try { cfg.put("maxShotSec", Double.parseDouble(String.valueOf(src.get("maxShotSec")))); } catch (NumberFormatException ignored) { }
        }
        if (src.get("targetRecipe") != null) cfg.put("targetRecipe", String.valueOf(src.get("targetRecipe")));
        if (src.get("recipeIndex") != null) cfg.put("recipeIndex", src.get("recipeIndex"));
        cfg.put("addCaptions", addCaptions);
        cfg.put("format", format);
        cfg.put("title", title);
        return cfg;
    }

    private ResponseEntity<Map<String, Object>> runMergeEditInternal(
            List<String> clipIds,
            List<String> customCaptions,
            String prompt,
            Map<String, Object> config) throws Exception {

        String format = String.valueOf(config.getOrDefault("format", "VERTICAL_9_16"));
        boolean addCaptions = Boolean.parseBoolean(String.valueOf(config.getOrDefault("addCaptions", true)));
        String title = String.valueOf(config.getOrDefault("title", "Nani's Kitchen Special"));

        List<String> inputPaths = new ArrayList<>();
        for (String id : clipIds) {
            if (inputPaths.size() >= MAX_CLIPS_PER_EDIT) break;
            clipDb.stream()
                    .filter(c -> id.equals(c.get("clipId")))
                    .findFirst()
                    .ifPresent(c -> inputPaths.add(clipsDir.resolve(String.valueOf(c.get("filename"))).toString()));
        }

        if (inputPaths.isEmpty()) {
            return ResponseEntity.badRequest().body(Map.of("error", "No valid clips selected"));
        }

        if (!RENDER_LOCK.tryAcquire(90, TimeUnit.SECONDS)) {
            return ResponseEntity.status(HttpStatus.TOO_MANY_REQUESTS)
                    .body(Map.of("error", "Another AI video edit is rendering right now. Please try again in a few seconds."));
        }

        String outFilename = "edited_" + System.currentTimeMillis() + ".mp4";
        String outPath = editedDir.resolve(outFilename).toString();
        String logs;
        int exit;
        try {
            String customCapsB64 = Base64.getEncoder().encodeToString(
                    mapper.writeValueAsString(customCaptions).getBytes(java.nio.charset.StandardCharsets.UTF_8));
            String configB64 = Base64.getEncoder().encodeToString(
                    mapper.writeValueAsString(config).getBytes(java.nio.charset.StandardCharsets.UTF_8));

            List<String> cmd = new ArrayList<>(List.of(
                    appPaths.pythonBin(), appPaths.workerScript("edit_multi_clips.py"),
                    "--output", outPath,
                    "--format", format,
                    "--captions", String.valueOf(addCaptions),
                    "--title", title,
                    "--prompt", prompt == null ? "" : prompt,
                    "--custom-captions-b64", customCapsB64,
                    "--config-b64", configB64,
                    "--clips"
            ));
            cmd.addAll(inputPaths);

            Process p = new ProcessBuilder(cmd).redirectErrorStream(true).start();
            logs = new String(p.getInputStream().readAllBytes());
            exit = p.waitFor();
        } finally {
            RENDER_LOCK.release();
        }

        if (exit != 0 || !Files.exists(Paths.get(outPath))) {
            // Put the real cause (the traceback's last line) first, so the app's one-line error message is useful.
            String reason = "";
            String[] lines = logs.split("\\r?\\n");
            for (int i = lines.length - 1; i >= 0; i--) {
                String l = lines[i].trim();
                if (!l.isEmpty() && !l.startsWith("[") && !l.startsWith("File ")) { reason = l; break; }
            }
            if (reason.length() > 300) reason = reason.substring(0, 300);
            System.err.println("[editor] video edit failed (exit " + exit + "): " + reason + "\n" + logs);
            return ResponseEntity.internalServerError().body(Map.of(
                    "error", reason.isEmpty() ? "Video edit failed" : "Video edit failed: " + reason, "logs", logs));
        }

        recordEdited(outFilename, title);

        List<?> aiSegments = List.of();
        List<?> transcripts = List.of();
        String styleApplied = "Crisp Reels Pop";
        Map<?, ?> appliedConfig = config;
        Map<?, ?> editingPlan = Map.of();
        Map<?, ?> qaReport = Map.of();
        Map<?, ?> activeTools = Map.of();
        Map<?, ?> remotionSpec = Map.of();
        Map<?, ?> storyVerification = Map.of();
        Map<?, ?> videoUnderstanding = Map.of();
        Map<?, ?> stylePlan = Map.of();
        Map<?, ?> captionSync = Map.of();
        Map<?, ?> timings = Map.of();
        Map<?, ?> recipeFromVideo = Map.of();
        for (String line : logs.split("\r?\n")) {
            if (line.startsWith("AI_SUMMARY:")) {
                Map<?, ?> parsed = mapper.readValue(line.substring("AI_SUMMARY:".length()), Map.class);
                Object segs = parsed.get("segments");
                if (segs instanceof List<?> list) aiSegments = list;
                Object trs = parsed.get("transcripts");
                if (trs instanceof List<?> tlist) transcripts = tlist;
                if (parsed.get("styleApplied") != null) styleApplied = String.valueOf(parsed.get("styleApplied"));
                if (parsed.get("appliedConfig") instanceof Map<?, ?> ac) appliedConfig = ac;
                if (parsed.get("editingPlan") instanceof Map<?, ?> ep) editingPlan = ep;
                if (parsed.get("qaReport") instanceof Map<?, ?> qa) qaReport = qa;
                if (parsed.get("activeTools") instanceof Map<?, ?> at) activeTools = at;
                if (parsed.get("remotionSpec") instanceof Map<?, ?> rs) remotionSpec = rs;
                if (parsed.get("storyVerification") instanceof Map<?, ?> sv) storyVerification = sv;
                if (parsed.get("videoUnderstanding") instanceof Map<?, ?> vu) videoUnderstanding = vu;
                if (parsed.get("stylePlan") instanceof Map<?, ?> sp) stylePlan = sp;
                if (parsed.get("captionSync") instanceof Map<?, ?> cs) captionSync = cs;
                if (parsed.get("timings") instanceof Map<?, ?> tm) timings = tm;
                if (parsed.get("recipeFromVideo") instanceof Map<?, ?> rv) recipeFromVideo = rv;
            }
        }

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("status", "COMPLETED");
        out.put("format", format);
        out.put("clipCount", inputPaths.size());
        out.put("title", title);
        out.put("styleApplied", styleApplied);
        out.put("appliedConfig", appliedConfig);
        out.put("editingPlan", editingPlan);
        out.put("qaReport", qaReport);
        out.put("activeTools", activeTools);
        out.put("remotionSpec", remotionSpec);
        out.put("storyVerification", storyVerification);
        out.put("videoUnderstanding", videoUnderstanding);
        out.put("stylePlan", stylePlan);
        out.put("captionSync", captionSync);
        out.put("timings", timings);
        out.put("editedVideoUrl", appPaths.publicUrl("/api/v1/editor/media/" + outFilename));
        out.put("filename", outFilename);
        String editedS3Key = "edited/" + outFilename;
        if (s3Service.isEnabled()) {
            s3Service.mirrorFileAsync(Paths.get(outPath), editedS3Key, "video/mp4");
            out.put("s3Key", editedS3Key);
            out.put("s3Uri", s3Service.toS3Uri(editedS3Key));
            s3Service.presignGetUrl(editedS3Key, Duration.ofHours(1))
                    .ifPresent(url -> out.put("s3PresignedUrl", url));
        }
        out.put("aiSegments", aiSegments);
        out.put("transcripts", transcripts);
        out.put("recipeFromVideo", recipeFromVideo);
        out.put("recipesSaved", autoSaveRecipes(transcripts, videoUnderstanding, recipeFromVideo));
        String watchUrl = out.containsKey("s3PresignedUrl")
                ? String.valueOf(out.get("s3PresignedUrl"))
                : String.valueOf(out.get("editedVideoUrl"));
        snsService.publishAlertAsync(
                "Reel Ready: " + title,
                "Nani's Kitchen AI finished rendering \"" + title + "\" (" + inputPaths.size()
                        + " clips, style: " + styleApplied + "). Watch: " + watchUrl
        );
        return ResponseEntity.ok(out);
    }
}

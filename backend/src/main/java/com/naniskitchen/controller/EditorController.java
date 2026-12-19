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

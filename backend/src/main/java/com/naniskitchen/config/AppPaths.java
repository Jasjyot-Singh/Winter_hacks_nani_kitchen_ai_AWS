package com.naniskitchen.config;

import org.springframework.stereotype.Component;

import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.Locale;

/**
 * Central portable resolver for storage directories, AI worker paths, Python executable,
 * and public server URL — works identically on Windows local dev and Linux EC2.
 */
@Component
public class AppPaths {

    private final Path baseDir;
    private final Path storageDir;
    private final Path workerDir;
    private final Path pendantDir;
    private final String pythonBin;
    private final String publicOrigin;

    public AppPaths() {
        this.baseDir = resolveBaseDir();
        String sOverride = env("NANI_STORAGE_DIR");
        String wOverride = env("NANI_WORKER_DIR");
        this.storageDir = (sOverride.isEmpty() ? baseDir.resolve("local-storage") : Paths.get(sOverride)).toAbsolutePath().normalize();
        this.workerDir = (wOverride.isEmpty() ? baseDir.resolve("ai-worker") : Paths.get(wOverride)).toAbsolutePath().normalize();
        this.pendantDir = baseDir.resolve("pendant-esp32cam").toAbsolutePath().normalize();
        String pyEnv = env("NANI_PYTHON_BIN");
        if (!pyEnv.isEmpty()) {
            this.pythonBin = pyEnv;
        } else {
            boolean win = System.getProperty("os.name", "").toLowerCase(Locale.ROOT).contains("win");
            this.pythonBin = win ? "python" : "python3";
        }
        String pub = env("PUBLIC_BASE_URL");
        this.publicOrigin = pub.isEmpty() ? "http://localhost:8080" : pub.replaceAll("/+$", "");
    }

    public static AppPaths defaultPaths() {
        return new AppPaths();
    }

    private static String env(String name) {
        String v = System.getenv(name);
        return v == null ? "" : v.trim();
    }

    private static Path resolveBaseDir() {
        String explicit = env("NANI_BASE_DIR");
        if (!explicit.isEmpty()) {
            return Paths.get(explicit).toAbsolutePath().normalize();
        }
        Path cwd = Paths.get("").toAbsolutePath().normalize();
        if (Files.isDirectory(cwd.resolve("ai-worker"))) {
            return cwd;
        }
        Path parent = cwd.getParent();
        if (parent != null && Files.isDirectory(parent.resolve("ai-worker"))) {
            return parent;
        }
        Path winFallback = Paths.get("d:/AWS_hackathon");
        if (Files.isDirectory(winFallback)) {
            return winFallback;
        }
        return cwd;
    }

    public Path storageRoot() {
        return storageDir;
    }

    public Path storagePath(String... subPaths) {
        Path p = storageDir;
        for (String sub : subPaths) {
            p = p.resolve(sub);
        }
        return p;
    }

    public Path workerDir() {
        return workerDir;
    }

    public String workerScript(String scriptName) {
        return workerDir.resolve(scriptName).toString();
    }

    public Path pendantDir() {
        return pendantDir;
    }

    public String pythonBin() {
        return pythonBin;
    }

    public String publicOrigin() {
        return publicOrigin;
    }

    public String publicUrl(String path) {
        String clean = path.startsWith("/") ? path : "/" + path;
        return publicOrigin + clean;
    }
}


package com.naniskitchen.controller;

import com.naniskitchen.store.DataStore;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.util.Map;

@RestController
@RequestMapping("/api/v1/videos")
public class VideoStudioController {

    private final DataStore store;

    public VideoStudioController(DataStore store) {
        this.store = store;
    }

    @GetMapping("/{sessionId}")
    public ResponseEntity<Map<String, Object>> getVideos(@PathVariable String sessionId) {
        Map<String, Object> videoData = store.videos.getOrDefault(sessionId, store.videos.get("sess_987654"));
        return ResponseEntity.ok(videoData);
    }
}


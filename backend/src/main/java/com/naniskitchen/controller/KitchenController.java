package com.naniskitchen.controller;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.naniskitchen.config.AppPaths;
import com.naniskitchen.service.AwsPollyService;
import com.naniskitchen.service.AwsSnsService;
import com.naniskitchen.service.ConversationalAgentClient;
import com.naniskitchen.service.KitchenAgentTools;
import com.naniskitchen.store.DataStore;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.net.URI;
import java.net.URLDecoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.time.Duration;
import java.util.*;

@RestController
@RequestMapping("/api/v1/kitchen")
public class KitchenController {

    private final Path chatFile;
    private final DataStore store;
    private final KitchenAgentTools agentTools;
    private final ConversationalAgentClient agentClient;
    private final AwsPollyService pollyService;
    private final AwsSnsService snsService;
    private final ObjectMapper mapper = new ObjectMapper();

    public KitchenController(DataStore store, KitchenAgentTools agentTools, ConversationalAgentClient agentClient, AwsPollyService pollyService, AwsSnsService snsService, AppPaths appPaths) {
        this.store = store;
        this.agentTools = agentTools;
        this.agentClient = agentClient;
        this.pollyService = pollyService;
        this.snsService = snsService;
        this.chatFile = appPaths.storagePath("chat_history.json");
        loadChatHistory();
        deduplicateMenu();
    }

    private void deduplicateMenu() {
        Set<String> seen = new HashSet<>();
        store.menuItems.removeIf(m -> !seen.add(String.valueOf(m.get("name")).trim().toLowerCase()));
    }

    private void loadChatHistory() {
        try {
            if (Files.exists(chatFile)) {
                Map<String, List<Map<String, String>>> loaded = mapper.readValue(
                        chatFile.toFile(), new TypeReference<>() {});
                store.chatHistory.putAll(loaded);
            }
        } catch (Exception ignored) {}
    }

    private void saveChatHistory() {
        try {
            Files.createDirectories(chatFile.getParent());
            mapper.writerWithDefaultPrettyPrinter().writeValue(chatFile.toFile(), store.chatHistory);
        } catch (Exception ignored) {}
    }

    @GetMapping("/menu")
    public ResponseEntity<List<Map<String, Object>>> getMenu() {
        deduplicateMenu();
        return ResponseEntity.ok(store.menuItems);
    }

    @PostMapping("/menu")
    public ResponseEntity<List<Map<String, Object>>> addMenuItem(@RequestBody Map<String, Object> item) {
        String name = String.valueOf(item.getOrDefault("name", "")).trim();
        if (!name.isEmpty()) {
            boolean exists = store.menuItems.stream()
                    .anyMatch(m -> String.valueOf(m.get("name")).trim().equalsIgnoreCase(name));
            if (!exists) {
                Map<String, Object> newItem = new LinkedHashMap<>(item);
                newItem.put("menuId", "menu_" + System.currentTimeMillis());
                store.menuItems.add(newItem);
                store.syncMenuToCloudAsync();
            }
        }
        return ResponseEntity.ok(store.menuItems);
    }

    @DeleteMapping("/menu/{name}")
    public ResponseEntity<List<Map<String, Object>>> removeMenuItem(@PathVariable String name) {
        String decoded = URLDecoder.decode(name, StandardCharsets.UTF_8).trim().toLowerCase();
        store.menuItems.removeIf(m -> {
            String n = String.valueOf(m.get("name")).trim().toLowerCase();
            boolean match = n.equals(decoded) || n.startsWith(decoded) || decoded.startsWith(n);
            if (match) {
                store.deleteMenuCloudAsync(String.valueOf(m.getOrDefault("menuId", m.getOrDefault("name", ""))));
            }
            return match;
        });
        return ResponseEntity.ok(store.menuItems);
    }

    @GetMapping("/inventory")
    public ResponseEntity<List<Map<String, Object>>> getInventory() {
        return ResponseEntity.ok(store.inventory);
    }

    @PostMapping("/inventory/calculate-batch")
    public ResponseEntity<Map<String, Object>> calculateBatch(@RequestBody Map<String, Object> body) {
        int batches = ((Number) body.getOrDefault("plannedBatches", 5)).intValue();
        double carrotShortage = Math.max(0.0, batches * 1.0 - 2.0);
        if (carrotShortage > 0.0) {
            snsService.publishAlertAsync(
                    "Nani's Kitchen Low Stock Alert",
                    String.format("Batch prep (%d batches / %d servings) needs %.1f kg extra Red Carrots.",
                            batches, batches * 6, carrotShortage)
            );
        }
        return ResponseEntity.ok(Map.of(
                "recipeTitle", "Traditional Winter Gajar Ka Halwa",
                "plannedServings", batches * 6,
                "requirements", List.of(
                        Map.of("ingredient", "Red Carrots", "required", batches * 1.0, "available", 2.0, "shortage", carrotShortage, "unit", "kg"),
                        Map.of("ingredient", "Desi Ghee", "required", batches * 0.06, "available", 1.5, "shortage", 0.0, "unit", "kg")
                )
        ));
    }

    @GetMapping("/advisor/history")
    public ResponseEntity<List<Map<String, String>>> getHistory(@RequestParam(defaultValue = "kit_01") String kitchenId) {
        List<Map<String, String>> hist = store.chatHistory.getOrDefault(kitchenId, List.of(
                Map.of("sender", "ai", "text", "Namaste Nani! Ask me anything about your menu, stock, or festival specials.")
        ));
        return ResponseEntity.ok(hist);
    }

    @DeleteMapping("/advisor/history")
    public ResponseEntity<Map<String, Object>> clearHistory(@RequestParam(defaultValue = "kit_01") String kitchenId) {
        store.chatHistory.put(kitchenId, new ArrayList<>(List.of(
                Map.of("sender", "ai", "text", "Namaste Nani! Fresh conversation started. How can I help your kitchen today?")
        )));
        saveChatHistory();
        return ResponseEntity.ok(Map.of("status", "CLEARED"));
    }

    @GetMapping("/voice-bridge")
    public ResponseEntity<List<Map<String, String>>> getVoiceBridgeLog() {
        return ResponseEntity.ok(store.cookVoiceLog);
    }

    @PostMapping("/voice-bridge/reply")
    public ResponseEntity<Map<String, Object>> recordElderVoiceReply(@RequestBody Map<String, Object> body) {
        String elderText = String.valueOf(body.getOrDefault("text", "")).trim();
        if (!elderText.isEmpty()) {
            store.cookVoiceLog.add(new LinkedHashMap<>(Map.of(
                    "speaker", "Nani",
                    "text", elderText,
                    "timestamp", java.time.LocalTime.now().toString().substring(0, 5)
            )));
            snsService.publishAlertAsync(
                    "Nani Kitchen Voice Bridge Update",
                    "Nani sent a live kitchen voice update: \"" + elderText + "\""
            );
        }
        return ResponseEntity.ok(Map.of(
                "status", "RECORDED",
                "summaryForOperator", "Nani responded: \"" + elderText + "\"",
                "voiceLogCount", store.cookVoiceLog.size()
        ));
    }

    @GetMapping("/agent-providers")
    public ResponseEntity<Map<String, Object>> getAgentProviders() {
        return ResponseEntity.ok(Map.of(
                "activeOffline", Map.of("ollamaQwen3", true, "toolCallingBridge", true),
                "optionalCloud", Map.of(
                        "DIFY_API_KEY", System.getenv("DIFY_API_KEY") != null,
                        "OPENAI_API_KEY", System.getenv("OPENAI_API_KEY") != null,
                        "GEMINI_API_KEY", System.getenv("GEMINI_API_KEY") != null
                )
        ));
    }

    @PostMapping("/advisor/chat")
    public ResponseEntity<Map<String, Object>> advisorChat(@RequestBody Map<String, Object> body) {
        String kitchenId = String.valueOf(body.getOrDefault("kitchenId", "kit_01"));
        String rawQuery = String.valueOf(body.getOrDefault("query", "")).trim();
        String q = rawQuery.toLowerCase();

        List<Map<String, String>> history = store.chatHistory.computeIfAbsent(kitchenId, k -> new ArrayList<>(List.of(
                Map.of("sender", "ai", "text", "Namaste Nani! Ask me anything about your menu, stock, or festival specials.")
        )));

        List<String> recipesSummary = new ArrayList<>();
        for (Map<String, Object> rec : store.recipes.values()) {
            recipesSummary.add(String.valueOf(rec.get("title")));
        }

        Map<String, Object> agentPayload = new LinkedHashMap<>();
        agentPayload.put("domain", "kitchen");
        agentPayload.put("message", rawQuery);
        agentPayload.put("history", history);
        agentPayload.put("menu", store.menuItems);
        agentPayload.put("inventory", store.inventory);
        agentPayload.put("cookVoiceLog", store.cookVoiceLog);
        agentPayload.put("recipesSummary", recipesSummary);
        agentPayload.put("festivals", List.of(
                Map.of("name", "Christmas", "date", "2026-12-25", "topItems", List.of("Plum Cake", "Carrot Jaggery Cake")),
                Map.of("name", "New Year", "date", "2027-01-01", "topItems", List.of("Gajar Ka Halwa", "Festive Sweets")),
                Map.of("name", "Lohri", "date", "2027-01-13", "topItems", List.of("Sarson Ka Saag", "Gajar Ka Halwa")),
                Map.of("name", "Makar Sankranti", "date", "2027-01-14", "topItems", List.of("Til-Gud Laddoo"))
        ));

        Map<String, Object> agentOut = agentClient.invokeAgent(agentPayload);
        String providerUsed = String.valueOf(agentOut.getOrDefault("providerUsed", "local_fallback"));
        String agentReply = agentOut.get("reply") != null ? String.valueOf(agentOut.get("reply")).trim() : "";

        List<String> actionsTaken = new ArrayList<>();
        if (agentOut.get("pendingMutations") instanceof List<?> muts) {
            for (Object o : muts) {
                if (o instanceof Map<?, ?> rawM) {
                    @SuppressWarnings("unchecked")
                    String res = agentTools.applyStructuredMutation((Map<String, Object>) rawM, store.cookVoiceLog);
                    if (res != null) actionsTaken.add(res);
                }
            }
        }

        if (agentReply.isBlank()) {
            actionsTaken.addAll(agentTools.executeDetectedActions(rawQuery));
            String gemini = tryGeminiWithMemory(rawQuery, history, buildRichSystemPrompt(actionsTaken));
            agentReply = (gemini != null && !gemini.isBlank())
                    ? gemini
                    : fallbackSmartReply(rawQuery, q, history, actionsTaken);
        }

        List<String> suggestions = List.of(
                "Check low stock",
                "Ask Nani if ghee is ready",
                "What did Nani say earlier?",
                "Add Plum Cake to menu at ₹350"
        );

        history.add(Map.of("sender", "user", "text", rawQuery));
        history.add(Map.of("sender", "ai", "text", agentReply));
        if (history.size() > 40) {
            history.subList(0, history.size() - 40).clear();
        }
        saveChatHistory();

        return ResponseEntity.ok(Map.of(
                "reply", agentReply,
                "providerUsed", providerUsed,
                "suggestions", suggestions,
                "actionsTaken", actionsTaken,
                "voiceLogCount", store.cookVoiceLog.size(),
                "historyCount", history.size(),
                "referencedData", List.of("intent_classifier", "tool_calling_agent", "dual_channel_memory", "live_menu", "live_inventory")
        ));
    }

    private String buildRichSystemPrompt(List<String> actionsTaken) {
        try {
            String contextJson = mapper.writeValueAsString(Map.of(
                    "menu", store.menuItems,
                    "inventory", store.inventory,
                    "savedRecipes", store.recipes.values(),
                    "upcomingFestivals", List.of(
                            Map.of("name", "Christmas", "date", "2026-12-25", "topItems", List.of("Plum Cake", "Carrot Jaggery Cake")),
                            Map.of("name", "New Year", "date", "2027-01-01", "topItems", List.of("Gajar Ka Halwa", "Festive Sweets")),
                            Map.of("name", "Lohri", "date", "2027-01-13", "topItems", List.of("Sarson Ka Saag", "Gajar Ka Halwa")),
                            Map.of("name", "Makar Sankranti", "date", "2027-01-14", "topItems", List.of("Til-Gud Laddoo"))
                    ),
                    "actionsJustExecuted", actionsTaken
            ));
            return "You are Nani's Kitchen AI — a warm, respectful, practical kitchen companion helping an Indian grandmother (Nani) run her cloud kitchen. "
                    + "Keep answers concise (3-5 lines), warm, and specific to ONLY this real live data: " + contextJson;
        } catch (Exception e) {
            return "You are Nani's Kitchen AI, a warm kitchen assistant.";
        }
    }

    private String detectInstalledOllamaModel(HttpClient client) {
        try {
            HttpRequest req = HttpRequest.newBuilder()
                    .uri(URI.create("http://localhost:11434/api/tags"))
                    .timeout(Duration.ofSeconds(2))
                    .GET()
                    .build();
            HttpResponse<String> resp = client.send(req, HttpResponse.BodyHandlers.ofString());
            if (resp.statusCode() == 200) {
                Map<?, ?> parsed = mapper.readValue(resp.body(), Map.class);
                List<?> models = (List<?>) parsed.get("models");
                if (models != null && !models.isEmpty()) {
                    for (Object m : models) {
                        String name = String.valueOf(((Map<?, ?>) m).get("name"));
                        if (name.contains("qwen")) return name;
                    }
                    return String.valueOf(((Map<?, ?>) models.get(0)).get("name"));
                }
            }
        } catch (Exception ignored) {}
        return null;
    }

    private String tryOllamaWithMemory(String query, List<Map<String, String>> history, String systemPrompt) {
        try {
            HttpClient client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();
            String model = detectInstalledOllamaModel(client);
            if (model == null) return null;

            List<Map<String, String>> msgs = new ArrayList<>();
            msgs.add(Map.of("role", "system", "content", systemPrompt));
            int start = Math.max(0, history.size() - 8);
            for (int i = start; i < history.size(); i++) {
                Map<String, String> h = history.get(i);
                msgs.add(Map.of("role", "user".equals(h.get("sender")) ? "user" : "assistant", "content", h.get("text")));
            }
            msgs.add(Map.of("role", "user", "content", query));

            Map<String, Object> reqBody = new LinkedHashMap<>();
            reqBody.put("model", model);
            reqBody.put("messages", msgs);
            reqBody.put("stream", false);
            reqBody.put("think", false);

            HttpRequest req = HttpRequest.newBuilder()
                    .uri(URI.create("http://localhost:11434/api/chat"))
                    .header("Content-Type", "application/json")
                    .POST(HttpRequest.BodyPublishers.ofString(mapper.writeValueAsString(reqBody)))
                    .timeout(Duration.ofSeconds(25))
                    .build();
            HttpResponse<String> resp = client.send(req, HttpResponse.BodyHandlers.ofString());
            if (resp.statusCode() == 200) {
                Map<?, ?> parsed = mapper.readValue(resp.body(), Map.class);
                Map<?, ?> msg = (Map<?, ?>) parsed.get("message");
                if (msg != null) {
                    String content = String.valueOf(msg.get("content")).trim();
                    return content.replaceAll("(?s)<think>.*?</think>", "").trim();
                }
            }
        } catch (Exception ignored) {}
        return null;
    }

    private String tryGeminiWithMemory(String query, List<Map<String, String>> history, String systemPrompt) {
        String apiKey = System.getenv("GEMINI_API_KEY");
        if (apiKey == null || apiKey.isBlank()) return null;
        try {
            List<Map<String, Object>> contents = new ArrayList<>();
            contents.add(Map.of("role", "user", "parts", List.of(Map.of("text", systemPrompt))));
            int start = Math.max(0, history.size() - 8);
            for (int i = start; i < history.size(); i++) {
                Map<String, String> h = history.get(i);
                contents.add(Map.of(
                        "role", "user".equals(h.get("sender")) ? "user" : "model",
                        "parts", List.of(Map.of("text", h.get("text")))
                ));
            }
            contents.add(Map.of("role", "user", "parts", List.of(Map.of("text", query))));
            String body = mapper.writeValueAsString(Map.of("contents", contents));
            HttpClient client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(4)).build();
            HttpRequest req = HttpRequest.newBuilder()
                    .uri(URI.create("https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key=" + apiKey))
                    .header("Content-Type", "application/json")
                    .POST(HttpRequest.BodyPublishers.ofString(body))
                    .timeout(Duration.ofSeconds(12))
                    .build();
            HttpResponse<String> resp = client.send(req, HttpResponse.BodyHandlers.ofString());
            if (resp.statusCode() == 200) {
                Map<?, ?> parsed = mapper.readValue(resp.body(), Map.class);
                List<?> candidates = (List<?>) parsed.get("candidates");
                Map<?, ?> first = (Map<?, ?>) candidates.get(0);
                Map<?, ?> content = (Map<?, ?>) first.get("content");
                List<?> parts = (List<?>) content.get("parts");
                return String.valueOf(((Map<?, ?>) parts.get(0)).get("text")).trim();
            }
        } catch (Exception ignored) {}
        return null;
    }

    private String fallbackSmartReply(String rawQuery, String q, List<Map<String, String>> history, List<String> actionsTaken) {
        if (!actionsTaken.isEmpty()) {
            return "Done, Nani! " + String.join(" and ", actionsTaken) + ". I've updated your live kitchen catalog right away.";
        }
        if (q.contains("low") || q.contains("stock") || q.contains("inventory")) {
            List<String> low = new ArrayList<>();
            for (Map<String, Object> item : store.inventory) {
                if (Boolean.TRUE.equals(item.get("lowStock"))) low.add(item.get("name") + " (" + item.get("available") + " " + item.get("unit") + ")");
            }
            return low.isEmpty() ? "All your ingredients are well-stocked!" : "Running low on: " + String.join(", ", low) + ".";
        }
        return "Namaste Nani! I'm tracking your " + store.menuItems.size() + " menu dishes and " + store.inventory.size() + " stock items.";
    }

    @PostMapping("/tts")
    public ResponseEntity<byte[]> synthesizeSpeech(@RequestBody Map<String, Object> body) {
        String text = String.valueOf(body.getOrDefault("text", "")).trim();
        String lang = String.valueOf(body.getOrDefault("lang", "en-IN"));
        return pollyService.synthesizeSpeech(text, lang)
                .map(bytes -> ResponseEntity.ok()
                        .contentType(MediaType.parseMediaType("audio/mpeg"))
                        .body(bytes))
                .orElseGet(() -> ResponseEntity.noContent().build());
    }

    @PostMapping("/alerts/test")
    public ResponseEntity<Map<String, Object>> sendTestAlert(@RequestBody(required = false) Map<String, Object> body) {
        String subject = body == null ? "Nani's Kitchen Live Alert"
                : String.valueOf(body.getOrDefault("subject", "Nani's Kitchen Live Alert"));
        String message = body == null ? "Live kitchen alert triggered from Nani's Kitchen AI backend via Amazon SNS."
                : String.valueOf(body.getOrDefault("message", "Live kitchen alert triggered from Nani's Kitchen AI backend via Amazon SNS."));
        return ResponseEntity.ok(snsService.publishAlertSync(subject, message));
    }
}

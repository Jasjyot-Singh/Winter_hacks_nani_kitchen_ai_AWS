package com.naniskitchen.store;

import com.naniskitchen.config.AppPaths;
import com.naniskitchen.service.AwsDynamoService;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Component;
import java.nio.file.Path;
import java.util.*;
import java.util.concurrent.ConcurrentHashMap;

@Component
public class DataStore {
    public final Map<String, Map<String, Object>> sessions = new ConcurrentHashMap<>();
    public final Map<String, Map<String, Object>> recipes = new ConcurrentHashMap<>();
    public final Map<String, Map<String, Object>> videos = new ConcurrentHashMap<>();
    public final List<Map<String, Object>> menuItems = Collections.synchronizedList(new ArrayList<>());
    public final List<Map<String, Object>> inventory = Collections.synchronizedList(new ArrayList<>());
    public final Map<String, List<Map<String, String>>> chatHistory = new ConcurrentHashMap<>();
    public final List<Map<String, String>> cookVoiceLog = Collections.synchronizedList(new ArrayList<>());
    public final List<Map<String, String>> editorChatHistory = Collections.synchronizedList(new ArrayList<>());

    private final AwsDynamoService dynamoService;
    private final Path recipesFile;

    public DataStore() {
        this(null, AppPaths.defaultPaths());
    }

    @Autowired
    public DataStore(AwsDynamoService dynamoService, AppPaths appPaths) {
        this.dynamoService = dynamoService;
        this.recipesFile = (appPaths != null ? appPaths : AppPaths.defaultPaths()).storagePath("recipes.json");
        seedData();
    }

    private final com.fasterxml.jackson.databind.ObjectMapper mapper = new com.fasterxml.jackson.databind.ObjectMapper();

    /**
     * Recipes persist in local-storage/recipes.json; the first run seeds them from
     * the bundled seed_recipes.json.
     */
    private void loadRecipes() {
        try {
            java.io.InputStream in;
            if (java.nio.file.Files.exists(recipesFile)) {
                in = java.nio.file.Files.newInputStream(recipesFile);
            } else {
                in = getClass().getResourceAsStream("/seed_recipes.json");
            }
            if (in == null)
                return;
            try (in) {
                List<Map<String, Object>> list = mapper.readValue(in,
                        new com.fasterxml.jackson.core.type.TypeReference<>() {
                        });
                for (Map<String, Object> r : list)
                    recipes.put(String.valueOf(r.get("recipeId")), r);
            }
            if (!java.nio.file.Files.exists(recipesFile))
                saveRecipes();
        } catch (Exception e) {
            System.err.println("[store] could not load recipes: " + e);
        }
    }

    public synchronized void saveRecipes() {
        try {
            java.nio.file.Files.createDirectories(recipesFile.getParent());
            List<Map<String, Object>> list = new ArrayList<>(recipes.values());
            list.sort(Comparator.comparing(m -> String.valueOf(m.getOrDefault("createdAt", "0")) + m.get("recipeId")));
            mapper.writerWithDefaultPrettyPrinter().writeValue(recipesFile.toFile(), list);
        } catch (Exception e) {
            System.err.println("[store] could not save recipes: " + e);
        }
    }

    public void syncRecipeAsync(String recipeId) {
        if (dynamoService == null || !dynamoService.isEnabled())
            return;
        Map<String, Object> r = recipes.get(recipeId);
        if (r != null)
            dynamoService.putItemAsync("RECIPE", recipeId, r);
    }

    public void deleteRecipeCloudAsync(String recipeId) {
        if (dynamoService != null && dynamoService.isEnabled()) {
            dynamoService.deleteItemAsync("RECIPE", recipeId);
        }
    }

    public void syncMenuToCloudAsync() {
        if (dynamoService == null || !dynamoService.isEnabled())
            return;
        synchronized (menuItems) {
            for (Map<String, Object> item : menuItems) {
                String id = String.valueOf(item.getOrDefault("menuId", item.getOrDefault("name", "")));
                if (!id.isBlank())
                    dynamoService.putItemAsync("MENU", id, item);
            }
        }
    }

    public void syncEditedReelAsync(Map<String, Object> entry) {
        if (dynamoService != null && dynamoService.isEnabled() && entry != null) {
            String vid = String.valueOf(entry.getOrDefault("videoId", ""));
            if (!vid.isBlank())
                dynamoService.putItemAsync("EDITED_REEL", vid, entry);
        }
    }

    public void deleteEditedReelCloudAsync(String videoId) {
        if (dynamoService != null && dynamoService.isEnabled() && videoId != null && !videoId.isBlank()) {
            dynamoService.deleteItemAsync("EDITED_REEL", videoId);
        }
    }

    private void hydrateFromDynamoIfEnabled() {
        if (dynamoService == null || !dynamoService.isEnabled())
            return;
        List<Map<String, Object>> cloudRecipes = dynamoService.loadCategory("RECIPE");
        if (!cloudRecipes.isEmpty()) {
            for (Map<String, Object> r : cloudRecipes) {
                String id = String.valueOf(r.getOrDefault("recipeId", ""));
                if (!id.isBlank())
                    recipes.put(id, r);
            }
        } else {
            for (String id : recipes.keySet())
                syncRecipeAsync(id);
        }
        List<Map<String, Object>> cloudMenu = dynamoService.loadCategory("MENU");
        if (!cloudMenu.isEmpty()) {
            menuItems.clear();
            menuItems.addAll(cloudMenu);
        } else {
            syncMenuToCloudAsync();
        }
    }

    public void deleteMenuCloudAsync(String menuId) {
        if (dynamoService != null && dynamoService.isEnabled() && menuId != null && !menuId.isBlank()) {
            dynamoService.deleteItemAsync("MENU", menuId);
        }
    }

    private void seedData() {
        loadRecipes();

        // Seed Video Studio Outputs
        videos.put("sess_987654", Map.of(
                "sessionId", "sess_987654",
                "outputs", List.of(
                        Map.of("videoId", "vid_vert_01", "format", "VERTICAL_9_16", "durationSeconds", 58, "videoUrl",
                                "https://www.w3schools.com/html/mov_bbb.mp4", "thumbnailUrl",
                                "https://images.unsplash.com/photo-1606491956689-2ea866880c84?w=600",
                                "subtitlesAvailable", List.of("hi", "en")),
                        Map.of("videoId", "vid_horiz_01", "format", "HORIZONTAL_16_9", "durationSeconds", 210,
                                "videoUrl", "https://www.w3schools.com/html/mov_bbb.mp4", "thumbnailUrl",
                                "https://images.unsplash.com/photo-1606491956689-2ea866880c84?w=800",
                                "subtitlesAvailable", List.of("hi", "en"))),
                "socialContent", Map.of(
                        "title", "Winter Special: Authentic Gajar Ka Halwa Made the Traditional Way by Nani",
                        "instagramCaption",
                        "Nothing beats Nani's winter Gajar Ka Halwa! Made with fresh red carrots and slow-cooked with love.",
                        "hashtags",
                        List.of("#GajarKaHalwa", "#NaniKiRecipe", "#WinterSpecial", "#TraditionalCooking"))));

        // Seed Menu
        menuItems.add(new LinkedHashMap<>(Map.of("menuId", "menu_1", "name", "Gajar Ka Halwa (250g)", "priceInr", 180,
                "isWinterSpecial", true, "category", "Desserts")));
        menuItems.add(new LinkedHashMap<>(Map.of("menuId", "menu_2", "name", "Sarson Ka Saag & Makki Roti", "priceInr",
                240, "isWinterSpecial", true, "category", "Main Course")));

        // Seed Inventory
        inventory.add(
                new LinkedHashMap<>(Map.of("name", "Red Carrots", "available", 2.0, "unit", "kg", "lowStock", true)));
        inventory.add(
                new LinkedHashMap<>(Map.of("name", "Desi Ghee", "available", 1.5, "unit", "kg", "lowStock", false)));
        inventory.add(new LinkedHashMap<>(
                Map.of("name", "Jaggery (Gud)", "available", 3.0, "unit", "kg", "lowStock", false)));
        inventory.add(new LinkedHashMap<>(
                Map.of("name", "White Sesame Seeds (Til)", "available", 0.2, "unit", "kg", "lowStock", true)));

        // Seed separate elder cook voice channel (distinct from operator chat history)
        cookVoiceLog.add(new LinkedHashMap<>(Map.of(
                "speaker", "Nani",
                "text", "Pehle kadhai mein thoda sa ghee daalein, phir grated gajar bhunein jab tak rang badal jaye.",
                "timestamp", "09:15 AM")));
        editorChatHistory.add(new LinkedHashMap<>(Map.of(
                "sender", "ai",
                "text",
                "Namaste Nani! Speak or tell me how you want your video edited — e.g. \"Fast festive reel with neon captions\" or ask me for style advice first.")));
        hydrateFromDynamoIfEnabled();
    }
}

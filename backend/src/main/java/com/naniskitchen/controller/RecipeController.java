package com.naniskitchen.controller;

import com.naniskitchen.config.AppPaths;
import com.naniskitchen.store.DataStore;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.time.Instant;
import java.util.*;

@RestController
@RequestMapping("/api/v1/recipes")
public class RecipeController {

    private final DataStore store;
    private final AppPaths appPaths;

    public RecipeController(DataStore store, AppPaths appPaths) {
        this.store = store;
        this.appPaths = appPaths;
    }

    @GetMapping
    public ResponseEntity<List<Map<String, Object>>> listRecipes(@RequestParam(required = false) String season) {
        List<Map<String, Object>> list = new ArrayList<>(store.recipes.values());
        list.sort(Comparator.comparing(m -> String.valueOf(m.getOrDefault("createdAt", "")) + m.get("recipeId")));
        return ResponseEntity.ok(list);
    }

    @GetMapping("/{recipeId}")
    public ResponseEntity<Map<String, Object>> getRecipe(@PathVariable String recipeId) {
        Map<String, Object> recipe = store.recipes.get(recipeId);
        if (recipe == null) {
            return ResponseEntity.notFound().build();
        }
        return ResponseEntity.ok(recipe);
    }

    /**
     * Create a recipe. Accepts the app's form: title,
     * ingredients[{name,quantity,unit}] or text lines, steps[str].
     */
    @PostMapping
    public ResponseEntity<Map<String, Object>> createRecipe(@RequestBody Map<String, Object> body) {
        String title = String.valueOf(body.getOrDefault("title", "")).trim();
        if (title.isEmpty())
            return ResponseEntity.badRequest().body(Map.of("error", "title is required"));
        Map<String, Object> r = new LinkedHashMap<>();
        String id = "rec_" + System.currentTimeMillis();
        r.put("recipeId", id);
        r.put("title", title);
        r.put("cuisine", String.valueOf(body.getOrDefault("cuisine", "Home Style")));
        r.put("description", String.valueOf(body.getOrDefault("description", "")));
        r.put("prepTimeMinutes", num(body.get("prepTimeMinutes"), 15));
        r.put("cookTimeMinutes", num(body.get("cookTimeMinutes"), 30));
        r.put("servings", num(body.get("servings"), 4));
        r.put("verificationStatus", "SAVED");
        r.put("source", String.valueOf(body.getOrDefault("source", "manual")));
        r.put("isWinterSpecial", Boolean.parseBoolean(String.valueOf(body.getOrDefault("isWinterSpecial", false))));
        r.put("naniTips", body.get("naniTips") instanceof List<?> t ? t : List.of());
        r.put("createdAt", Instant.now().toString());

        List<Map<String, Object>> ings = new ArrayList<>();
        if (body.get("ingredients") instanceof List<?> li) {
            for (Object o : li) {
                if (o instanceof Map<?, ?> m) {
                    Map<String, Object> ing = new LinkedHashMap<>();
                    String name = String.valueOf(m.get("name") == null ? "" : m.get("name")).trim();
                    if (name.isEmpty())
                        continue;
                    ing.put("name", name);
                    ing.put("originalExpression",
                            String.valueOf(m.get("originalExpression") == null ? "" : m.get("originalExpression")));
                    Object q = m.get("estimatedQuantity");
                    ing.put("estimatedQuantity", q instanceof Number n ? n.doubleValue() : 0.0);
                    ing.put("unit", String.valueOf(m.get("unit") == null ? "" : m.get("unit")));
                    ing.put("needsUserConfirmation",
                            Boolean.parseBoolean(String.valueOf(m.get("needsUserConfirmation"))));
                    ings.add(ing);
                } else if (o != null && !String.valueOf(o).isBlank()) {
                    ings.add(new LinkedHashMap<>(Map.of("name", String.valueOf(o).trim(), "originalExpression", "",
                            "estimatedQuantity", 0.0, "unit", "", "needsUserConfirmation", false)));
                }
            }
        }
        r.put("ingredients", ings);

        List<Map<String, Object>> steps = new ArrayList<>();
        if (body.get("steps") instanceof List<?> ls) {
            int n = 1;
            for (Object o : ls) {
                String text = o instanceof Map<?, ?> m
                        ? String.valueOf(m.get("instruction") == null ? "" : m.get("instruction"))
                        : String.valueOf(o);
                String cue = o instanceof Map<?, ?> m2 && m2.get("visualCue") != null
                        ? String.valueOf(m2.get("visualCue"))
                        : "";
                if (text.isBlank())
                    continue;
                steps.add(new LinkedHashMap<>(Map.of("stepNumber", n++, "timestampStart", "", "timestampEnd", "",
                        "translatedInstruction", text.trim(), "visualCue", cue)));
            }
        }
        r.put("timeline", steps);
        store.recipes.put(id, r);
        store.saveRecipes();
        store.syncRecipeAsync(id);
        return ResponseEntity.ok(r);
    }

    /**
     * Same normalisation the app uses to match "Gajar Ka Halwa (250g)" with "Gajar
     * Ka Halwa".
     */
    public static String normDish(String s) {
        return s == null ? ""
                : s.toLowerCase().replaceAll("\\(.*?\\)", " ").replaceAll("[^a-z0-9 ]", " ").trim().replaceAll("\\s+",
                        " ");
    }

    private static final Set<String> DISH_STOP = Set.of("ka", "ki", "ke", "da", "di", "de", "the", "and", "aur", "with",
            "recipe",
            "nani", "s", "style", "homemade", "special", "a", "of");

    private static Set<String> dishTokens(String s) {
        Set<String> t = new HashSet<>();
        for (String w : normDish(s).split(" "))
            if (!w.isEmpty() && !DISH_STOP.contains(w))
                t.add(w);
        return t;
    }

    /**
     * "Gajar Halwa" == "Gajar ka Halwa" == "Gajar Ka Halwa (250g)"; "Gajar Halwa"
     * != "Gajar Kheer".
     */
    public static boolean sameDish(String a, String b) {
        String x = normDish(a), y = normDish(b);
        if (x.length() < 3 || y.length() < 3)
            return false;
        if (x.equals(y) || x.contains(y) || y.contains(x))
            return true;
        Set<String> ta = dishTokens(a), tb = dishTokens(b);
        return !ta.isEmpty() && !tb.isEmpty() && (ta.containsAll(tb) || tb.containsAll(ta));
    }

    @DeleteMapping("/{recipeId}")
    public ResponseEntity<Map<String, Object>> deleteRecipe(@PathVariable String recipeId) {
        if (store.recipes.remove(recipeId) == null)
            return ResponseEntity.notFound().build();
        store.saveRecipes();
        store.deleteRecipeCloudAsync(recipeId);
        return ResponseEntity.ok(Map.of("deleted", recipeId));
    }

    /**
     * Turn a dictated/typed free-text recipe (Hindi/Hinglish/Punjabi/English) into
     * a structured draft. Does not save.
     */
    @PostMapping("/structure")
    public ResponseEntity<Map<String, Object>> structure(@RequestBody Map<String, Object> body) throws Exception {
        String text = String.valueOf(body.getOrDefault("text", "")).trim();
        if (text.isEmpty())
            return ResponseEntity.badRequest().body(Map.of("error", "text is required"));
        String b64 = Base64.getEncoder().encodeToString(text.getBytes(java.nio.charset.StandardCharsets.UTF_8));
        Process p = new ProcessBuilder(appPaths.pythonBin(), appPaths.workerScript("recipe_structure.py"), "--text-b64", b64)
                .redirectErrorStream(true).start();
        String out = new String(p.getInputStream().readAllBytes(), java.nio.charset.StandardCharsets.UTF_8);
        p.waitFor();
        for (String line : out.split("\r?\n")) {
            if (line.startsWith("RECIPE_JSON:")) {
                Map<String, Object> m = new com.fasterxml.jackson.databind.ObjectMapper()
                        .readValue(line.substring("RECIPE_JSON:".length()),
                                new com.fasterxml.jackson.core.type.TypeReference<>() {
                                });
                if (!m.isEmpty())
                    return ResponseEntity.ok(m);
            }
        }
        return ResponseEntity.status(502).body(Map.of("error", "Could not structure the recipe right now"));
    }

    private static int num(Object o, int dflt) {
        try {
            return o == null ? dflt : (int) Math.round(Double.parseDouble(String.valueOf(o)));
        } catch (Exception e) {
            return dflt;
        }
    }

    @PutMapping("/{recipeId}/approve")
    public ResponseEntity<Map<String, Object>> approveRecipe(@PathVariable String recipeId,
            @RequestBody Map<String, Object> body) {
        Map<String, Object> recipe = store.recipes.get(recipeId);
        if (recipe == null) {
            return ResponseEntity.notFound().build();
        }
        recipe.put("verificationStatus", "APPROVED");
        recipe.put("updatedAt", Instant.now().toString());
        store.saveRecipes();
        store.syncRecipeAsync(recipeId);
        return ResponseEntity.ok(Map.of(
                "recipeId", recipeId,
                "verificationStatus", "APPROVED",
                "updatedAt", recipe.get("updatedAt")));
    }
}

package com.naniskitchen.service;

import com.naniskitchen.store.DataStore;
import org.springframework.stereotype.Service;

import java.util.*;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

@Service
public class KitchenAgentTools {

    private final DataStore store;

    public KitchenAgentTools(DataStore store) {
        this.store = store;
    }

    /**
     * Applies a verified structured tool call returned by conversational_agent.py
     * (never triggered blindly on negative/hypothetical statements).
     */
    public String applyStructuredMutation(Map<String, Object> m, List<Map<String, String>> cookVoiceLog) {
        String type = String.valueOf(m.getOrDefault("type", "")).toUpperCase();
        switch (type) {
            case "ADD_MENU" -> {
                String dishName = capitalizeWords(String.valueOf(m.getOrDefault("name", "")));
                int price = ((Number) m.getOrDefault("priceInr", 220)).intValue();
                String cat = String.valueOf(m.getOrDefault("category", "Winter Special"));
                if (dishName.isBlank()) return null;
                boolean exists = store.menuItems.stream()
                        .anyMatch(item -> String.valueOf(item.get("name")).trim().equalsIgnoreCase(dishName));
                if (!exists) {
                    Map<String, Object> item = new LinkedHashMap<>();
                    item.put("menuId", "menu_" + System.currentTimeMillis());
                    item.put("name", dishName);
                    item.put("priceInr", price);
                    item.put("isWinterSpecial", true);
                    item.put("category", cat);
                    store.menuItems.add(item);
                    return "Added \"" + dishName + "\" (₹" + price + ") to Menu";
                }
            }
            case "REMOVE_MENU" -> {
                String dish = String.valueOf(m.getOrDefault("name", "")).trim().toLowerCase();
                if (dish.isBlank()) return null;
                boolean removed = store.menuItems.removeIf(item -> {
                    String n = String.valueOf(item.get("name")).trim().toLowerCase();
                    return n.equals(dish) || n.contains(dish) || dish.contains(n);
                });
                if (removed) return "Removed \"" + capitalizeWords(dish) + "\" from Menu";
            }
            case "UPDATE_STOCK" -> {
                String ing = String.valueOf(m.getOrDefault("ingredient", "")).trim().toLowerCase();
                double qty = ((Number) m.getOrDefault("quantity", 1.0)).doubleValue();
                for (Map<String, Object> item : store.inventory) {
                    String itemName = String.valueOf(item.get("name"));
                    String low = itemName.toLowerCase();
                    if (low.equals(ing) || low.contains(ing) || ing.contains(low.split("\\s+")[0])) {
                        item.put("available", qty);
                        item.put("lowStock", qty < 1.0);
                        return "Updated " + itemName + " stock to " + qty + " " + item.get("unit");
                    }
                }
            }
            case "VOICE_BRIDGE" -> {
                String intent = String.valueOf(m.getOrDefault("intent", "ask"));
                String msg = String.valueOf(m.getOrDefault("message", "")).trim();
                if (!msg.isBlank()) {
                    cookVoiceLog.add(new LinkedHashMap<>(Map.of(
                            "speaker", "VoiceAgent->" + (intent.equals("ask") ? "Nani (Question)" : "Nani (Notice)"),
                            "text", msg,
                            "timestamp", java.time.LocalTime.now().toString().substring(0, 5)
                    )));
                    return "Voice Agent (" + intent + "): \"" + msg + "\"";
                }
            }
            default -> {}
        }
        return null;
    }

    /**
     * Executes concrete kitchen actions (adding dishes to menu, updating stock)
     * when requested in natural language, returning a human-readable summary of actions taken.
     */
    public List<String> executeDetectedActions(String rawQuery) {
        List<String> actionsTaken = new ArrayList<>();
        String q = rawQuery.toLowerCase();

        // Action 1: Add dish to menu (e.g., "add Plum Cake to menu at 350" or "add Til-Gud Laddoo at ₹220")
        if ((q.contains("add") || q.contains("put") || q.contains("include")) && q.contains("menu")) {
            Matcher priceMatcher = Pattern.compile("(?:₹|rs\\.?|at|for|price)\\s*(\\d{2,4})", Pattern.CASE_INSENSITIVE).matcher(rawQuery);
            int price = priceMatcher.find() ? Integer.parseInt(priceMatcher.group(1)) : 220;

            String dishName = extractDishName(rawQuery);
            if (!dishName.isBlank()) {
                boolean exists = store.menuItems.stream()
                        .anyMatch(m -> String.valueOf(m.get("name")).equalsIgnoreCase(dishName));
                if (!exists) {
                    Map<String, Object> item = new LinkedHashMap<>();
                    item.put("menuId", "menu_" + (store.menuItems.size() + 1));
                    item.put("name", dishName);
                    item.put("priceInr", price);
                    item.put("isWinterSpecial", true);
                    item.put("category", "Winter Special");
                    store.menuItems.add(item);
                    actionsTaken.add("Added \"" + dishName + "\" (₹" + price + ") to your Cloud Kitchen Menu");
                }
            }
        }

        // Action 2: Update / restock ingredient (e.g., "update Red Carrots to 5 kg" or "bought 3 kg sesame seeds")
        if (q.contains("update") || q.contains("restock") || q.contains("bought") || q.contains("set stock")) {
            Matcher qtyMatcher = Pattern.compile("(\\d+(?:\\.\\d+)?)\\s*(kg|g|l|ml|pcs)?", Pattern.CASE_INSENSITIVE).matcher(rawQuery);
            if (qtyMatcher.find()) {
                double newQty = Double.parseDouble(qtyMatcher.group(1));
                for (Map<String, Object> item : store.inventory) {
                    String ingName = String.valueOf(item.get("name"));
                    String firstWord = ingName.split("\\s+")[0].toLowerCase();
                    if (q.contains(ingName.toLowerCase()) || q.contains(firstWord) ||
                            (ingName.toLowerCase().contains("carrot") && q.contains("carrot")) ||
                            (ingName.toLowerCase().contains("sesame") && (q.contains("sesame") || q.contains("til"))) ||
                            (ingName.toLowerCase().contains("jaggery") && (q.contains("jaggery") || q.contains("gud"))) ||
                            (ingName.toLowerCase().contains("ghee") && q.contains("ghee"))) {
                        item.put("available", newQty);
                        item.put("lowStock", newQty < 1.0);
                        actionsTaken.add("Updated " + ingName + " stock to " + newQty + " " + item.get("unit"));
                    }
                }
            }
        }

        return actionsTaken;
    }

    private String extractDishName(String rawQuery) {
        Matcher m = Pattern.compile("(?:add|put|include)\\s+(.+?)\\s+(?:to|on|in)\\s+(?:my\\s+)?menu", Pattern.CASE_INSENSITIVE).matcher(rawQuery);
        if (m.find()) {
            String raw = m.group(1).replaceAll("(?i)\\b(?:at|for|price)\\b.*", "").trim();
            return capitalizeWords(raw);
        }
        if (rawQuery.toLowerCase().contains("plum cake")) return "Plum Cake";
        if (rawQuery.toLowerCase().contains("til-gud") || rawQuery.toLowerCase().contains("til gud")) return "Til-Gud Laddoo";
        if (rawQuery.toLowerCase().contains("halwa")) return "Gajar Ka Halwa";
        return "";
    }

    private String capitalizeWords(String s) {
        String[] parts = s.trim().split("\\s+");
        StringBuilder sb = new StringBuilder();
        for (String p : parts) {
            if (!p.isEmpty()) {
                sb.append(Character.toUpperCase(p.charAt(0))).append(p.substring(1)).append(" ");
            }
        }
        return sb.toString().trim();
    }
}


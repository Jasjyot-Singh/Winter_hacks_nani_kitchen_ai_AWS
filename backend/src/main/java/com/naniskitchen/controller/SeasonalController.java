package com.naniskitchen.controller;

import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;

@RestController
@RequestMapping("/api/v1/seasonal")
public class SeasonalController {

    @GetMapping("/recommendations")
    public ResponseEntity<Map<String, Object>> getRecommendations(
            @RequestParam(defaultValue = "Maharashtra") String region) {
        return ResponseEntity.ok(Map.of(
                "region", region,
                "upcomingFestivals", List.of(
                        Map.of("name", "Christmas", "date", "2026-12-25"),
                        Map.of("name", "Makar Sankranti", "date", "2027-01-14"),
                        Map.of("name", "Lohri", "date", "2027-01-13")
                ),
                "recommendations", List.of(
                        Map.of(
                                "dishName", "Til-Gud Laddoo",
                                "festival", "Makar Sankranti",
                                "reason", "High regional demand in " + region + " during Makar Sankranti.",
                                "ingredientsAlreadyInStock", List.of("Jaggery (Gud)"),
                                "missingIngredients", List.of("White Sesame Seeds (Til)", "Cardamom"),
                                "estimatedAdditionalCostInr", 450,
                                "suggestedSellingPriceInr", 220,
                                "complexity", "LOW"
                        ),
                        Map.of(
                                "dishName", "Gajar Ka Halwa",
                                "festival", "Winter Special",
                                "reason", "Top-selling winter dessert with high margin.",
                                "ingredientsAlreadyInStock", List.of("Red Carrots", "Desi Ghee"),
                                "missingIngredients", List.of("Khoya"),
                                "estimatedAdditionalCostInr", 300,
                                "suggestedSellingPriceInr", 180,
                                "complexity", "MEDIUM"
                        )
                )
        ));
    }
}


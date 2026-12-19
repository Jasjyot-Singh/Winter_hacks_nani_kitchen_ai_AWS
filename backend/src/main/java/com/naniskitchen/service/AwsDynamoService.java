package com.naniskitchen.service;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.stereotype.Service;
import software.amazon.awssdk.regions.Region;
import software.amazon.awssdk.services.dynamodb.DynamoDbClient;
import software.amazon.awssdk.services.dynamodb.model.*;

import java.time.Instant;
import java.util.*;
import java.util.concurrent.CompletableFuture;

/**
 * Optional Always-Free Amazon DynamoDB persistence for recipes, menu items, inventory, and edited reels.
 * Activated strictly when NANI_DYNAMO_TABLE is set; all local JSON persistence remains intact on any failure.
 */
@Service
public class AwsDynamoService {

    private final String tableName;
    private final String regionName;
    private final ObjectMapper mapper = new ObjectMapper();
    private volatile DynamoDbClient dynamoClient;

    public AwsDynamoService() {
        String t = System.getenv("NANI_DYNAMO_TABLE");
        String r = System.getenv("AWS_REGION");
        this.tableName = t == null ? "" : t.trim();
        this.regionName = (r == null || r.isBlank()) ? "ap-south-1" : r.trim();
    }

    public boolean isEnabled() {
        return !tableName.isEmpty();
    }

    public String getTableName() {
        return tableName;
    }

    private DynamoDbClient client() {
        if (dynamoClient == null) {
            synchronized (this) {
                if (dynamoClient == null) {
                    dynamoClient = DynamoDbClient.builder().region(Region.of(regionName)).build();
                }
            }
        }
        return dynamoClient;
    }

    public CompletableFuture<Boolean> putItemAsync(String pk, String sk, Map<String, Object> data) {
        if (!isEnabled() || pk == null || sk == null || data == null) {
            return CompletableFuture.completedFuture(false);
        }
        return CompletableFuture.supplyAsync(() -> {
            try {
                String json = mapper.writeValueAsString(data);
                Map<String, AttributeValue> item = new LinkedHashMap<>();
                item.put("pk", AttributeValue.fromS(pk));
                item.put("sk", AttributeValue.fromS(sk));
                item.put("payload", AttributeValue.fromS(json));
                item.put("updatedAt", AttributeValue.fromS(Instant.now().toString()));
                client().putItem(PutItemRequest.builder().tableName(tableName).item(item).build());
                return true;
            } catch (Exception e) {
                System.err.println("[AWS DynamoDB] Non-fatal put skipped (" + pk + "/" + sk + "): " + e.getMessage());
                return false;
            }
        });
    }

    public CompletableFuture<Boolean> deleteItemAsync(String pk, String sk) {
        if (!isEnabled() || pk == null || sk == null) {
            return CompletableFuture.completedFuture(false);
        }
        return CompletableFuture.supplyAsync(() -> {
            try {
                Map<String, AttributeValue> key = Map.of(
                        "pk", AttributeValue.fromS(pk),
                        "sk", AttributeValue.fromS(sk)
                );
                client().deleteItem(DeleteItemRequest.builder().tableName(tableName).key(key).build());
                return true;
            } catch (Exception e) {
                System.err.println("[AWS DynamoDB] Non-fatal delete skipped (" + pk + "/" + sk + "): " + e.getMessage());
                return false;
            }
        });
    }

    public List<Map<String, Object>> loadCategory(String pk) {
        if (!isEnabled()) return List.of();
        try {
            QueryRequest req = QueryRequest.builder()
                    .tableName(tableName)
                    .keyConditionExpression("pk = :pk")
                    .expressionAttributeValues(Map.of(":pk", AttributeValue.fromS(pk)))
                    .build();
            QueryResponse resp = client().query(req);
            List<Map<String, Object>> out = new ArrayList<>();
            for (Map<String, AttributeValue> row : resp.items()) {
                AttributeValue p = row.get("payload");
                if (p != null && p.s() != null && !p.s().isBlank()) {
                    out.add(mapper.readValue(p.s(), new TypeReference<>() {}));
                }
            }
            return out;
        } catch (Exception e) {
            System.err.println("[AWS DynamoDB] Startup load fallback (" + pk + "): " + e.getMessage());
            return List.of();
        }
    }

    public Map<String, Object> healthStatus() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("enabled", isEnabled());
        out.put("tableName", tableName);
        out.put("region", regionName);
        if (!isEnabled()) {
            out.put("status", "LOCAL_FALLBACK");
            out.put("message", "Set NANI_DYNAMO_TABLE to activate Always-Free Amazon DynamoDB persistence.");
            return out;
        }
        try {
            TableDescription td = client().describeTable(DescribeTableRequest.builder().tableName(tableName).build()).table();
            out.put("status", "CONNECTED");
            out.put("tableStatus", td.tableStatusAsString());
            out.put("itemCount", td.itemCount());
        } catch (Exception e) {
            out.put("status", "FALLBACK_LOCAL");
            out.put("error", e.getMessage());
        }
        return out;
    }
}


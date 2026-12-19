package com.naniskitchen.service;

import org.springframework.stereotype.Service;
import software.amazon.awssdk.regions.Region;
import software.amazon.awssdk.services.sns.SnsClient;
import software.amazon.awssdk.services.sns.model.GetTopicAttributesRequest;
import software.amazon.awssdk.services.sns.model.GetTopicAttributesResponse;
import software.amazon.awssdk.services.sns.model.PublishRequest;
import software.amazon.awssdk.services.sns.model.PublishResponse;

import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.CompletableFuture;

/**
 * Optional Amazon SNS service for instant family & operator kitchen alerts
 * (reel completion, Voice Bridge replies, and ingredient shortages).
 * Activated strictly via NANI_SNS_TOPIC_ARN.
 */
@Service
public class AwsSnsService {

    private final String topicArn;
    private final String regionName;
    private final boolean enabled;
    private volatile SnsClient snsClient;

    public AwsSnsService() {
        String arn = System.getenv("NANI_SNS_TOPIC_ARN");
        this.topicArn = arn == null ? "" : arn.trim();
        this.enabled = !this.topicArn.isEmpty();
        String r = System.getenv("AWS_REGION");
        this.regionName = (r == null || r.isBlank()) ? "ap-south-1" : r.trim();
    }

    public boolean isEnabled() {
        return enabled;
    }

    private SnsClient client() {
        if (snsClient == null) {
            synchronized (this) {
                if (snsClient == null) {
                    snsClient = SnsClient.builder().region(Region.of(regionName)).build();
                }
            }
        }
        return snsClient;
    }

    private static String safeSubject(String subject) {
        String s = (subject == null || subject.isBlank()) ? "Nani's Kitchen Alert" : subject.replaceAll("\\s+", " ").trim();
        return s.length() > 95 ? s.substring(0, 95) : s;
    }

    public void publishAlertAsync(String subject, String message) {
        if (!enabled || message == null || message.isBlank()) {
            return;
        }
        CompletableFuture.runAsync(() -> publishAlertSync(subject, message));
    }

    public Map<String, Object> publishAlertSync(String subject, String message) {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("enabled", enabled);
        if (!enabled) {
            out.put("sent", false);
            out.put("status", "LOCAL_FALLBACK");
            out.put("message", "Set NANI_SNS_TOPIC_ARN to deliver live Amazon SNS notifications.");
            return out;
        }
        try {
            PublishResponse resp = client().publish(PublishRequest.builder()
                    .topicArn(topicArn)
                    .subject(safeSubject(subject))
                    .message(message)
                    .build());
            out.put("sent", true);
            out.put("status", "SENT");
            out.put("messageId", resp.messageId());
        } catch (Exception e) {
            System.err.println("[AWS SNS] Non-fatal publish skipped: " + e.getMessage());
            out.put("sent", false);
            out.put("status", "FALLBACK_LOCAL");
            out.put("error", e.getMessage());
        }
        return out;
    }

    private static String maskTopicArn(String arn) {
        if (arn == null || arn.isBlank()) return "";
        return arn.replaceAll(":(\\d{12}):", ":****:");
    }

    private static String extractTopicName(String arn) {
        if (arn == null || !arn.contains(":")) return arn == null ? "" : arn;
        return arn.substring(arn.lastIndexOf(':') + 1);
    }

    public Map<String, Object> healthStatus() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("enabled", enabled);
        out.put("region", regionName);
        if (!enabled) {
            out.put("status", "LOCAL_FALLBACK");
            out.put("message", "Set NANI_SNS_TOPIC_ARN to enable Amazon SNS kitchen notifications.");
            return out;
        }
        out.put("topicName", extractTopicName(topicArn));
        out.put("topicArn", maskTopicArn(topicArn));
        try {
            GetTopicAttributesResponse resp = client().getTopicAttributes(
                    GetTopicAttributesRequest.builder().topicArn(topicArn).build());
            Map<String, String> attrs = resp.attributes();
            out.put("status", "CONNECTED");
            out.put("subscriptionsConfirmed", attrs.getOrDefault("SubscriptionsConfirmed", "0"));
            out.put("subscriptionsPending", attrs.getOrDefault("SubscriptionsPending", "0"));
        } catch (Exception e) {
            out.put("status", "FALLBACK_LOCAL");
            out.put("error", e.getMessage());
        }
        return out;
    }
}

package com.naniskitchen.service;

import org.springframework.stereotype.Service;
import software.amazon.awssdk.core.sync.RequestBody;
import software.amazon.awssdk.regions.Region;
import software.amazon.awssdk.services.s3.S3Client;
import software.amazon.awssdk.services.s3.model.GetObjectRequest;
import software.amazon.awssdk.services.s3.model.HeadBucketRequest;
import software.amazon.awssdk.services.s3.model.PutObjectRequest;
import software.amazon.awssdk.services.s3.presigner.S3Presigner;
import software.amazon.awssdk.services.s3.presigner.model.GetObjectPresignRequest;
import software.amazon.awssdk.services.s3.presigner.model.PutObjectPresignRequest;

import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.CompletableFuture;

/**
 * Optional Amazon S3 integration for raw clip presigning and background mirroring.
 * Activated only when NANI_S3_BUCKET is set; local flows keep working on any error.
 */
@Service
public class AwsS3Service {

    private final String bucketName;
    private final String regionName;
    private volatile S3Client s3Client;
    private volatile S3Presigner presigner;

    public AwsS3Service() {
        String b = System.getenv("NANI_S3_BUCKET");
        String r = System.getenv("AWS_REGION");
        this.bucketName = b == null ? "" : b.trim();
        this.regionName = (r == null || r.isBlank()) ? "ap-south-1" : r.trim();
    }

    public boolean isEnabled() {
        return !bucketName.isEmpty();
    }

    public String getBucketName() {
        return bucketName;
    }

    public String getRegionName() {
        return regionName;
    }

    public String toS3Uri(String s3Key) {
        return isEnabled() ? "s3://" + bucketName + "/" + s3Key : "";
    }

    private S3Client client() {
        if (s3Client == null) {
            synchronized (this) {
                if (s3Client == null) {
                    s3Client = S3Client.builder().region(Region.of(regionName)).build();
                }
            }
        }
        return s3Client;
    }

    private S3Presigner getPresigner() {
        if (presigner == null) {
            synchronized (this) {
                if (presigner == null) {
                    presigner = S3Presigner.builder().region(Region.of(regionName)).build();
                }
            }
        }
        return presigner;
    }

    public Optional<String> presignPutUrl(String s3Key, Duration ttl, String contentType) {
        if (!isEnabled()) return Optional.empty();
        try {
            PutObjectRequest putReq = PutObjectRequest.builder()
                    .bucket(bucketName)
                    .key(s3Key)
                    .contentType(contentType)
                    .build();
            PutObjectPresignRequest presignReq = PutObjectPresignRequest.builder()
                    .signatureDuration(ttl)
                    .putObjectRequest(putReq)
                    .build();
            return Optional.of(getPresigner().presignPutObject(presignReq).url().toString());
        } catch (Exception e) {
            System.err.println("[AWS S3] Presign PUT skipped: " + e.getMessage());
            return Optional.empty();
        }
    }

    public Optional<String> presignGetUrl(String s3Key, Duration ttl) {
        if (!isEnabled()) return Optional.empty();
        try {
            GetObjectRequest getReq = GetObjectRequest.builder()
                    .bucket(bucketName)
                    .key(s3Key)
                    .build();
            GetObjectPresignRequest presignReq = GetObjectPresignRequest.builder()
                    .signatureDuration(ttl)
                    .getObjectRequest(getReq)
                    .build();
            return Optional.of(getPresigner().presignGetObject(presignReq).url().toString());
        } catch (Exception e) {
            System.err.println("[AWS S3] Presign GET skipped: " + e.getMessage());
            return Optional.empty();
        }
    }

    public CompletableFuture<Boolean> mirrorFileAsync(Path localFile, String s3Key, String contentType) {
        if (!isEnabled() || localFile == null || !Files.exists(localFile)) {
            return CompletableFuture.completedFuture(false);
        }
        return CompletableFuture.supplyAsync(() -> {
            try {
                PutObjectRequest req = PutObjectRequest.builder()
                        .bucket(bucketName)
                        .key(s3Key)
                        .contentType(contentType)
                        .build();
                client().putObject(req, RequestBody.fromFile(localFile));
                System.out.println("[AWS S3] Mirrored " + localFile.getFileName() + " -> s3://" + bucketName + "/" + s3Key);
                return true;
            } catch (Exception e) {
                System.err.println("[AWS S3] Non-fatal async mirror failed (" + s3Key + "): " + e.getMessage());
                return false;
            }
        });
    }

    public Map<String, Object> healthStatus() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("enabled", isEnabled());
        out.put("bucket", bucketName);
        out.put("region", regionName);
        out.put("bedrockEnabled", "true".equalsIgnoreCase(System.getenv("NANI_USE_BEDROCK")));
        String bModel = System.getenv("BEDROCK_MODEL_ID");
        out.put("bedrockModelId", (bModel == null || bModel.isBlank()) ? "global.amazon.nova-2-lite-v1:0" : bModel.trim());
        out.put("transcribeEnabled", "true".equalsIgnoreCase(System.getenv("NANI_USE_AWS_TRANSCRIBE")));
        if (!isEnabled()) {
            out.put("status", "LOCAL_FALLBACK");
            out.put("message", "Set NANI_S3_BUCKET to activate live Amazon S3 mirroring.");
            return out;
        }
        try {
            client().headBucket(HeadBucketRequest.builder().bucket(bucketName).build());
            out.put("status", "CONNECTED");
        } catch (Exception e) {
            out.put("status", "FALLBACK_LOCAL");
            out.put("error", e.getMessage());
        }
        return out;
    }
}


package com.naniskitchen.service;

import org.springframework.stereotype.Service;
import software.amazon.awssdk.core.ResponseInputStream;
import software.amazon.awssdk.regions.Region;
import software.amazon.awssdk.services.polly.PollyClient;
import software.amazon.awssdk.services.polly.model.*;

import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Optional;

/**
 * Optional Amazon Polly TTS service using bilingual Indian voice Kajal (Neural, hi-IN & en-IN),
 * with Aditi (Standard) fallback. Activated strictly via NANI_USE_POLLY=true.
 */
@Service
public class AwsPollyService {

    private static final int MAX_CHARS = 550;
    private final boolean enabled;
    private final String regionName;
    private volatile PollyClient pollyClient;

    public AwsPollyService() {
        this.enabled = "true".equalsIgnoreCase(System.getenv("NANI_USE_POLLY"));
        String r = System.getenv("AWS_REGION");
        this.regionName = (r == null || r.isBlank()) ? "ap-south-1" : r.trim();
    }

    public boolean isEnabled() {
        return enabled;
    }

    private PollyClient client() {
        if (pollyClient == null) {
            synchronized (this) {
                if (pollyClient == null) {
                    pollyClient = PollyClient.builder().region(Region.of(regionName)).build();
                }
            }
        }
        return pollyClient;
    }

    public Optional<byte[]> synthesizeSpeech(String rawText, String langHint) {
        if (!enabled || rawText == null || rawText.isBlank()) {
            return Optional.empty();
        }
        String text = rawText.replaceAll("\\s+", " ").trim();
        if (text.length() > MAX_CHARS) {
            text = text.substring(0, MAX_CHARS);
        }
        LanguageCode lang = (langHint != null && langHint.toLowerCase().startsWith("hi"))
                ? LanguageCode.HI_IN : LanguageCode.EN_IN;

        Optional<byte[]> neural = callPolly(text, VoiceId.KAJAL, Engine.NEURAL, lang);
        if (neural.isPresent()) return neural;
        return callPolly(text, VoiceId.ADITI, Engine.STANDARD, LanguageCode.HI_IN);
    }

    private Optional<byte[]> callPolly(String text, VoiceId voice, Engine engine, LanguageCode lang) {
        try {
            SynthesizeSpeechRequest req = SynthesizeSpeechRequest.builder()
                    .text(text)
                    .voiceId(voice)
                    .engine(engine)
                    .languageCode(lang)
                    .outputFormat(OutputFormat.MP3)
                    .build();
            try (ResponseInputStream<SynthesizeSpeechResponse> in = client().synthesizeSpeech(req)) {
                return Optional.of(in.readAllBytes());
            }
        } catch (Exception e) {
            System.err.println("[AWS Polly] Non-fatal fallback (" + voice + "): " + e.getMessage());
            return Optional.empty();
        }
    }

    public Map<String, Object> healthStatus() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("enabled", enabled);
        out.put("voice", "Kajal (Neural, hi-IN/en-IN)");
        out.put("region", regionName);
        if (!enabled) {
            out.put("status", "LOCAL_FALLBACK");
            out.put("message", "Set NANI_USE_POLLY=true to synthesize neural Hindi/English replies with Amazon Polly.");
            return out;
        }
        try {
            DescribeVoicesResponse resp = client().describeVoices(DescribeVoicesRequest.builder().languageCode(LanguageCode.EN_IN).build());
            out.put("status", "CONNECTED");
            out.put("availableVoices", resp.voices().size());
        } catch (Exception e) {
            out.put("status", "FALLBACK_LOCAL");
            out.put("error", e.getMessage());
        }
        return out;
    }
}


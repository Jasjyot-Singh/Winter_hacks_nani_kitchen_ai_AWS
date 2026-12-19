package com.naniskitchen.service;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.naniskitchen.config.AppPaths;
import org.springframework.stereotype.Service;

import java.nio.charset.StandardCharsets;
import java.util.*;

@Service
public class ConversationalAgentClient {

    private final ObjectMapper mapper = new ObjectMapper();
    private final AppPaths appPaths;

    public ConversationalAgentClient(AppPaths appPaths) {
        this.appPaths = appPaths;
    }

    public Map<String, Object> invokeAgent(Map<String, Object> payload) {
        try {
            String b64 = Base64.getEncoder().encodeToString(
                    mapper.writeValueAsString(payload).getBytes(StandardCharsets.UTF_8));
            Process p = new ProcessBuilder(
                    appPaths.pythonBin(), appPaths.workerScript("conversational_agent.py"),
                    "--input-b64", b64
            ).redirectErrorStream(true).start();
            String output = new String(p.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
            p.waitFor();

            for (String line : output.split("\r?\n")) {
                if (line.startsWith("AGENT_RESULT_JSON:")) {
                    return mapper.readValue(line.substring("AGENT_RESULT_JSON:".length()), new TypeReference<>() {});
                }
            }
            System.err.println("[agent] no AGENT_RESULT_JSON; output tail: " + output.substring(Math.max(0, output.length() - 600)));
        } catch (Exception e) {
            System.err.println("[agent] invoke failed: " + e);
        }
        return Map.of();
    }
}


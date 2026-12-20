# Multi-stage Dockerfile for Nani's Kitchen AI (Spring Boot Corretto 21 + Python AI Worker + FFmpeg)

# Stage 1: Build Spring Boot fat JAR with Amazon Corretto 21
FROM maven:3.9-amazoncorretto-21 AS backend-builder
WORKDIR /build
COPY backend/pom.xml backend/pom.xml
RUN mvn -f backend/pom.xml -B -q dependency:go-offline
COPY backend/src backend/src
RUN mvn -f backend/pom.xml -B -DskipTests package

# Stage 2: Runtime image with Java 21, Python AI worker, FFmpeg, and Node.js
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    ffmpeg \
    nodejs \
    npm \
    openjdk-21-jre-headless \
    python3 \
    python3-pip \
    python3-venv \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/nanis-kitchen

# Python virtual environment for AI video editing, audio processing, and AWS Strands Agents
RUN python3 -m venv /opt/nanis-kitchen/venv \
 && /opt/nanis-kitchen/venv/bin/pip install --no-cache-dir --upgrade pip \
 && /opt/nanis-kitchen/venv/bin/pip install --no-cache-dir \
      boto3 \
      strands-agents \
      strands-agents-tools \
      numpy \
      opencv-python-headless \
      scipy \
      scenedetect \
      imageio-ffmpeg

# Copy backend artifact, Python AI worker, Remotion studio, and seed data
COPY --from=backend-builder /build/backend/target/*.jar /opt/nanis-kitchen/backend/nanis-kitchen-backend.jar
COPY ai-worker /opt/nanis-kitchen/ai-worker
COPY remotion-studio /opt/nanis-kitchen/remotion-studio
COPY backend/src/main/resources/seed_recipes.json /opt/nanis-kitchen/backend/src/main/resources/seed_recipes.json

# Create runtime directories for local fallback storage
RUN mkdir -p /opt/nanis-kitchen/local-storage/clips \
             /opt/nanis-kitchen/local-storage/edited \
             /opt/nanis-kitchen/local-storage/data \
             /opt/nanis-kitchen/local-storage/tmp

# Default runtime configuration (override secrets & AWS settings at `docker run` time)
ENV SERVER_PORT=8080 \
    AWS_REGION=ap-south-1 \
    NANI_BASE_DIR=/opt/nanis-kitchen \
    NANI_PYTHON_BIN=/opt/nanis-kitchen/venv/bin/python \
    NANI_USE_POLLY=false \
    NANI_USE_BEDROCK=false \
    NANI_USE_AWS_TRANSCRIBE=false \
    PUBLIC_BASE_URL=http://localhost:8080 \
    JAVA_OPTS="-Xmx512m"

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8080/api/v1/sessions/aws-health || exit 1

ENTRYPOINT ["sh", "-c", "exec java ${JAVA_OPTS} -jar /opt/nanis-kitchen/backend/nanis-kitchen-backend.jar"]

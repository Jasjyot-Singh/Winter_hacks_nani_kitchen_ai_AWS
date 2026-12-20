# Nani's Kitchen AI

**Hands-free wearable hardware, AI social-reel studio, automatic recipe extractor, and AWS-powered cloud kitchen assistant built for independent home chefs and elder cloud-kitchen founders.**

---

## Project Links & Live Demos

| Resource | Link |
| :--- | :--- |
| **Official Demo & Pitch Video (YouTube)** | [Watch on YouTube](https://www.youtube.com/watch?v=9KK-sTjFaOs) |
| **Showcase Web Portal (Live)** | [awswinterhacksshowcasewebapp.vercel.app](https://awswinterhacksshowcasewebapp.vercel.app/) ([GitHub Repo](https://github.com/Jasjyot-Singh/aws_winter_hacks_showcase_web_app)) |
| **App Features & APK Distribution Web App (Live)** | [awswinterhacksfeaturesapkdistributi.vercel.app](https://awswinterhacksfeaturesapkdistributi.vercel.app/) ([GitHub Repo](https://github.com/Jasjyot-Singh/AWS_winter_hacks_features_apk_distribution_web_app)) |
| **Hardware Prototype AI-Edited Video (ESP32-CAM + INMP441)** | [Watch Short on YouTube](https://youtube.com/shorts/CNLo8TOI3CQ) |
| **Android Camera Footage AI-Edited Video** | [Watch on YouTube](https://www.youtube.com/watch?v=gqebjeOVgSc) |
| **Live AWS Backend Health Check** | [52-66-245-210.sslip.io/api/v1/sessions/aws-health](https://52-66-245-210.sslip.io/api/v1/sessions/aws-health) |

---

## Problem & Motivation

Inspired by my grandmother (**Nani**), who runs her own self-managed cloud kitchen serving clean, fresh, nutritious homemade food on **Zomato** and **Swiggy**—she wants to grow her kitchen brand on social media and streamline daily prep, but handles everything alone.

Setting up camera tripods while cooking, editing raw videos into engaging reels, documenting spoken Hindi recipes with intuitive Indian estimates (*"thoda sa"*, *"chutki"*, *"katori"*), checking ingredient shortages before batch prep, and deciding seasonal menu additions takes hours of technical work she shouldn't have to do alone.

**Nani's Kitchen AI** pairs a **hands-free wearable pendant** with a **Kotlin Android app**, **React web companion**, **Python + Remotion AI video editor**, and **AWS cloud backend** so she can just cook while AI handles filming, editing, recipe structuring, menu/stock operations, and voice guidance.

---

## Companion App Screenshots

| Home Dashboard | AI Reel Studio (`Create`) | Kitchen Menu & Recipes | Video Library | AI Kitchen Assistant |
| :---: | :---: | :---: | :---: | :---: |
| <img src="docs/images/app_home_dashboard.jpg" width="180" alt="Home Dashboard" /> | <img src="docs/images/app_create_reel_studio.jpg" width="180" alt="Create Reel Studio" /> | <img src="docs/images/app_kitchen_menu.jpg" width="180" alt="Kitchen Menu" /> | <img src="docs/images/app_video_library.jpg" width="180" alt="Video Library" /> | <img src="docs/images/app_ai_kitchen_assistant.jpg" width="180" alt="AI Kitchen Assistant" /> |

---

## Wearable Hardware Prototype (ESP32-CAM + ESP32 + INMP441 + MPU-6050)

The wearable pendant prototype captures first-person cooking footage and synced I2S digital audio without tripods or phone handling, streaming raw clips to the studio/app for automatic AI editing.

| INMP441 I2S Digital Mic | Breadboard Circuit (ESP32 + MPU-6050 + ESP32-CAM + Mic) | Full Prototype Wiring |
| :---: | :---: | :---: |
| <img src="docs/images/hardware_inmp441_mic.jpg" width="240" alt="INMP441 I2S Microphone" /> | <img src="docs/images/hardware_pendant_circuit_1.jpg" width="240" alt="Pendant Circuit Prototype 1" /> | <img src="docs/images/hardware_pendant_circuit_2.jpg" width="240" alt="Pendant Circuit Prototype 2" /> |

---

## System Architecture

```mermaid
flowchart LR
  subgraph Clients["Clients & Hardware Capture"]
    P["ESP32-CAM & INMP441 Pendant"]
    A["Android App (Kotlin Compose)"]
    W["Web Companion (React + Vite)"]
  end

  subgraph AWS["AWS Cloud (ap-south-1)"]
    IAM["AWS IAM Role (Keyless Instance Auth)"]
    subgraph EC2["Amazon EC2 (t3.micro)"]
      N["Nginx HTTPS (TLS)"]
      SB["Spring Boot (Amazon Corretto 21)"]
      PY["Python AI Video Pipeline + AWS Strands Agents"]
    end
    S3["Amazon S3 (Presigned Media)"]
    DDB["Amazon DynamoDB (Recipes, Menu, Stock, Reels)"]
    POLLY["Amazon Polly (Kajal Neural TTS)"]
    SNS["Amazon SNS (Kitchen & Shortage Alerts)"]
  end

  AI["Gemini & Groq Inference"]

  P -->|Synced AV Clips| SB
  A -->|HTTPS REST API| N
  W -->|HTTPS REST API| N
  N --> SB
  EC2 -.-> IAM
  IAM -.-> S3 & DDB & POLLY & SNS
  SB --> PY
  PY --> AI
  SB <--> DDB
  SB --> POLLY
  SB --> SNS
  SB --> S3
  PY --> S3
  S3 -.->|Expiring Presigned URLs| A & W
```

---

## How AWS Is Used

### AWS Open Source
- **AWS Strands Agents SDK (`strands-agents`)**: Runs tool-using agent loops (`@tool` tools including `convert_indian_measure`, `find_in_transcript`, `get_recipe_draft`, and `get_visual_cues`) in `ai-worker/strands_andaaz_agent.py` to align messy cooking transcripts and convert Hindi *andaaz* quantities (*"thoda sa"*, *"chutki"*, *"katori"*) into structured measurements.
- **Amazon Corretto 21**: Production JVM powering the Spring Boot backend API and job orchestration layer.

### AWS Cloud Services (`ap-south-1`)
- **Amazon EC2 (`t3.micro`) + Nginx HTTPS**: Runs the 24/7 Spring Boot API, Python + FFmpeg AI video pipeline, and Strands Agents behind a Certbot/Let's Encrypt TLS reverse proxy.
- **AWS IAM (`NanisKitchenEc2Role`)**: Keyless EC2 instance-profile authentication so zero static AWS access keys are stored in code or configuration.
- **Amazon S3**: Private storage (`BlockPublicAcls`, `BlockPublicPolicy`, `IgnorePublicAcls`, `RestrictPublicBuckets` enabled) for raw clips and final reels served strictly via expiring presigned URLs.
- **Amazon DynamoDB**: Stores cloud kitchen recipes, active menu items, ingredient inventory, and edited reel records.
- **Amazon Polly (`Kajal` Neural, `hi-IN` / `en-IN`)**: Synthesizes natural bilingual Hindi and Indian-English voice replies for Nani's AI Kitchen Assistant.
- **Amazon SNS**: Sends real-time family/operator email notifications on reel completion, Elder Voice Bridge replies, and batch ingredient shortages.
- **Opt-In Cloud Hooks (`NANI_USE_BEDROCK` / `NANI_USE_AWS_TRANSCRIBE`)**: Feature-flagged Amazon Bedrock Converse API and Amazon Transcribe (culinary vocabulary) integrations with automatic fallback to Strands/Groq/Gemini/Whisper when disabled.

---

## Key Features

1. **Hands-Free Capture & Sync**: Record via **ESP32-CAM + INMP441 pendant** or smartphone camera; clips sync cleanly to the Create studio.
2. **AI Reel Studio & Conversational Video Editor**: Long-press multi-select clips for one-tap AI editing (smart cuts, captions, music, speech/beat sync, background render jobs via `/api/v1/editor/jobs`), or chat with the **AI Video Director** (*"make captions gold"*, *"shorter 30s cut"*, *"festive music"*) and customize presets visually.
3. **Auto Recipe Extraction & Hindi Slang Alignment**: Extracts ingredients and step-by-step methods from edited videos while translating colloquial Hindi *andaaz* cues into exact units.
4. **Menu, Stock & Batch Prep Calculator**: Manage active Zomato/Swiggy menu items, pricing, low-stock warnings, batch shortage calculations for *N* servings, and winter/festival seasonal recommendations.
5. **Multilingual Voice Kitchen Assistant**: Voice-first AI chat supporting English, Hindi, Hinglish, Punjabi, and Marathi with live trend lookup and **Amazon Polly** voice playback.

---

## Repository Structure

```text
.
├── android-app/        # Native Android app (Kotlin + Jetpack Compose)
├── web-app/            # Synchronized React + Vite + Tailwind web companion
├── backend/            # Spring Boot REST API (Java 21 / Amazon Corretto 21)
├── ai-worker/          # Python AI video editing, ASR, Strands Agents & assistant
├── remotion-studio/    # Remotion animated caption & overlay renderer
├── pendant-esp32cam/   # ESP32-CAM + INMP441 Arduino firmware & USB capture hub
├── esp-recorder/       # Dual-stream clock-synced hardware recording UI
├── deploy/             # EC2 bootstrap script & systemd service unit
├── docs/images/        # App screenshots & hardware prototype photos
├── Dockerfile          # Multi-stage container build (Corretto 21 + Python + FFmpeg)
└── .env.example        # Environment template (no secrets)
```

---

## Running Locally or with Docker

### Option 1: Docker (Backend + AI Worker)
```bash
docker build -t nanis-kitchen-ai .
docker run -d --name nanis-kitchen-ai -p 8080:8080 \
  -e AWS_REGION=ap-south-1 \
  -e GEMINI_API_KEY=your_gemini_key \
  -e GROQ_API_KEY=your_groq_key \
  -e PUBLIC_BASE_URL=http://localhost:8080 \
  nanis-kitchen-ai
```
Verify health:
```bash
curl http://localhost:8080/api/v1/sessions/aws-health
```

### Option 2: Run Services Manually

**1. Backend (Java 21 + Maven):**
```bash
cd backend
mvn -DskipTests spring-boot:run
```

**2. Web App (React + Vite):**
```bash
cd web-app
npm install
cp .env.example .env.local   # Set VITE_API_URL=http://localhost:8080 for local backend
npm run dev
```

**3. Android App:** Open `android-app/` in Android Studio (or run `./gradlew assembleDebug`) and point the server URL to your local backend or live HTTPS endpoint.

---

## License / Team

Built solo by **Jasjyot Singh** for the **AWS Winter Hacks** hackathon.

/*
 * Nani's Kitchen AI - Hardware MIC firmware (ESP32 + I2S MEMS mic, e.g. INMP441)
 * ---------------------------------------------------------------------------
 * Board        : any classic ESP32 dev board ("ESP32 Dev Module").
 *                (Works on the AI-Thinker ESP32-CAM too - see PIN NOTES.)
 * Arduino core : esp32 by Espressif 3.x  (uses <ESP_I2S.h>)
 * Serial       : 921600 baud  (set the Serial Monitor to 921600 to read the text lines)
 *
 * TODAY (laptop mode): mic ESP --USB cable--> laptop --> hardware_hub.py --> backend --> phone app
 * FUTURE (Wi-Fi mode): set ENABLE_WIFI 1 + create secrets.h; the ESP joins the same Wi-Fi as the
 *                      deployed backend, registers itself, polls for start/stop and uploads audio.
 *
 * USB protocol (binary audio + text lines, all little-endian):
 *   audio packet : "NMIC" | u32 seq | u32 espMillis | u16 nSamples | u16 flags | int16 pcm[nSamples] | u16 sum
 *                  16 kHz, mono, signed 16-bit. sum = (sum of payload bytes) & 0xFFFF. flags bit0 = clipped.
 *   text line    : starts with '#', ends with '\n'
 *   commands in  : 'P' ping/info   'R' start streaming   'X' stop streaming
 *                  'G' + '0'..'8'  digital gain (default 3)   'D' 1-second diagnostic
 */

#include <Arduino.h>
#include <ESP_I2S.h>

// ============================ MIC PINS - CHANGE TO YOUR WIRING ============================
// INMP441:  VDD -> 3.3V   GND -> GND   L/R -> GND   SCK -> MIC_SCK_PIN   WS -> MIC_WS_PIN   SD -> MIC_SD_PIN
#define MIC_SCK_PIN   14   // a.k.a. BCLK
#define MIC_WS_PIN    15   // a.k.a. LRCL / LRCLK
#define MIC_SD_PIN    32   // a.k.a. DOUT (data from mic). On ESP32-CAM use 13 (GPIO 32 is camera power there)
// PIN NOTES: never use GPIO 12 for SD (boot strapping pin - board may not boot). GPIO 34-39 are input-only
// (fine for SD, not for SCK/WS). On the ESP32-CAM, free pins without SD card: 2, 13, 14, 15.
// ===========================================================================================

#define STATUS_LED_PIN 2    // onboard blue LED on most dev boards (ESP32-CAM: 33, active-LOW)
#define ENABLE_WIFI    0    // FUTURE: 1 = also join Wi-Fi + talk to the deployed backend (needs secrets.h)

static const char*    FW_VERSION   = "1.0.0";
static const uint32_t SAMPLE_RATE  = 16000;
static const uint16_t PKT_SAMPLES  = 512;          // 32 ms of audio per packet
static const uint32_t SERIAL_BAUD  = 921600;

I2SClass i2s;
volatile bool streaming = false;
volatile int  gainLevel = 3;                       // 0..8 ; x2 per step (3 = x8)
int           micChannel = -1;                     // -1 = auto-detect (0 = left slot, 1 = right slot)
uint32_t      seqNo = 0;
bool          i2sOk = false;

int32_t  rawBuf[PKT_SAMPLES * 2];                  // stereo 32-bit slots straight from I2S
int16_t  pcmBuf[PKT_SAMPLES];
int32_t  dcAcc = 0;                                // DC-blocker state (Q4)

static void infoLine() {
  Serial.printf("#NANI-MIC fw=%s rate=%lu bits=16 ch=1 pkt=%u sck=%d ws=%d sd=%d i2s=%s chan=%s gain=%d wifi=%d\n",
                FW_VERSION, (unsigned long)SAMPLE_RATE, PKT_SAMPLES, MIC_SCK_PIN, MIC_WS_PIN, MIC_SD_PIN,
                i2sOk ? "ok" : "fail", micChannel < 0 ? "auto" : (micChannel == 0 ? "L" : "R"),
                gainLevel, ENABLE_WIFI);
}

// Reads one packet worth of stereo frames. Returns frames read.
static size_t readFrames() {
  size_t want = sizeof(rawBuf);
  size_t got = i2s.readBytes((char*)rawBuf, want);
  return got / (sizeof(int32_t) * 2);
}

// Picks the slot (L/R) that actually carries the mic signal - so a wrong L/R strap still works.
static void autoDetectChannel() {
  int64_t e[2] = {0, 0};
  for (int k = 0; k < 20; k++) {                  // ~0.6 s
    size_t n = readFrames();
    for (size_t i = 0; i < n; i++) {
      int32_t l = rawBuf[2 * i] >> 14, r = rawBuf[2 * i + 1] >> 14;
      e[0] += (int64_t)l * l; e[1] += (int64_t)r * r;
    }
  }
  micChannel = (e[1] > e[0] * 2) ? 1 : 0;
  Serial.printf("#INFO channel auto-detect L=%lld R=%lld -> using %s\n", (long long)e[0], (long long)e[1],
                micChannel == 0 ? "LEFT" : "RIGHT");
  if (e[0] == 0 && e[1] == 0) Serial.println("#WARN mic returns all zeros - check SD/SCK/WS wiring and 3.3V power");
}

// Converts the chosen slot to clean 16-bit PCM. Returns true if any sample clipped.
static bool convert(size_t frames) {
  bool clipped = false;
  int shift = 16 - gainLevel;
  for (size_t i = 0; i < frames; i++) {
    int32_t s = rawBuf[2 * i + micChannel] >> 8;    // 24-bit signed sample
    dcAcc += ((s << 4) - dcAcc) >> 10;              // slow DC tracker (Q4, no overflow)
    int32_t v = (s - (dcAcc >> 4)) >> (shift - 8);
    if (v > 32767)  { v = 32767;  clipped = true; }
    if (v < -32768) { v = -32768; clipped = true; }
    pcmBuf[i] = (int16_t)v;
  }
  return clipped;
}

static void sendPacket(uint16_t n, bool clipped) {
  uint8_t hdr[16];
  uint32_t ms = millis();
  memcpy(hdr, "NMIC", 4);
  memcpy(hdr + 4, &seqNo, 4);
  memcpy(hdr + 8, &ms, 4);
  memcpy(hdr + 12, &n, 2);
  uint16_t flags = clipped ? 1 : 0;
  memcpy(hdr + 14, &flags, 2);
  const uint8_t* p = (const uint8_t*)pcmBuf;
  uint16_t sum = 0;
  for (size_t i = 0; i < (size_t)n * 2; i++) sum += p[i];
  Serial.write(hdr, 16);
  Serial.write(p, (size_t)n * 2);
  Serial.write((uint8_t*)&sum, 2);
  seqNo++;
}

static void diagnostic() {
  int32_t mn = INT32_MAX, mx = INT32_MIN; int64_t acc = 0; size_t total = 0;
  for (int k = 0; k < 31; k++) {                  // ~1 s
    size_t n = readFrames();
    convert(n);
    for (size_t i = 0; i < n; i++) { int32_t v = pcmBuf[i]; mn = min(mn, v); mx = max(mx, v); acc += (int64_t)v * v; }
    total += n;
  }
  float rms = total ? sqrtf((float)acc / total) : 0;
  float dbfs = rms > 0 ? 20.0f * log10f(rms / 32768.0f) : -120.0f;
  Serial.printf("#DIAG samples=%u min=%ld max=%ld rms=%.1f dbfs=%.1f %s\n", (unsigned)total, (long)mn, (long)mx, rms, dbfs,
                (mx - mn) < 4 ? "SILENT(check wiring)" : (dbfs > -3 ? "CLIPPING(lower gain)" : "OK"));
}

static void handleCommands() {
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == 'P') infoLine();
    else if (c == 'R') { streaming = true;  Serial.println("#STREAM on"); }
    else if (c == 'X') { streaming = false; Serial.println("#STREAM off"); }
    else if (c == 'D') { bool was = streaming; streaming = false; diagnostic(); streaming = was; }
    else if (c == 'G') {
      unsigned long t0 = millis();
      while (!Serial.available() && millis() - t0 < 50) {}
      int d = Serial.read() - '0';
      if (d >= 0 && d <= 8) { gainLevel = d; Serial.printf("#GAIN %d\n", gainLevel); }
    }
  }
}

#if ENABLE_WIFI
// ------------------------------- FUTURE: Wi-Fi + deployed backend -------------------------------
// Create secrets.h next to this file (copy secrets.example.h). It is git-ignored - never commit it.
#include <WiFi.h>
#include <HTTPClient.h>
#include "secrets.h"   // WIFI_SSID, WIFI_PASS, BACKEND_BASE (e.g. "https://api.example.com/api/v1"), DEVICE_KEY

String deviceId;
String wifiSession = "";
unsigned long lastBeat = 0, lastPoll = 0;
static uint8_t wifiChunk[32000 + 64];
static size_t  wifiChunkLen = 0;

static bool backendPost(const String& path, const String& ctype, const uint8_t* body, size_t len, String* out = nullptr) {
  if (WiFi.status() != WL_CONNECTED) return false;
  HTTPClient http;
  http.begin(String(BACKEND_BASE) + path);
  http.addHeader("Content-Type", ctype);
  http.addHeader("X-Device-Key", DEVICE_KEY);
  int code = http.POST((uint8_t*)body, len);
  if (out && code > 0) *out = http.getString();
  http.end();
  return code >= 200 && code < 300;
}

static void wifiSetup() {
  deviceId = "nani-mic-" + String((uint32_t)(ESP.getEfuseMac() & 0xFFFFFF), HEX);
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.printf("#WIFI joining %s as %s\n", WIFI_SSID, deviceId.c_str());
}

static void wifiLoop() {
  if (WiFi.status() != WL_CONNECTED) return;
  unsigned long now = millis();
  if (now - lastBeat > 10000 || lastBeat == 0) {
    String b = "{\"deviceId\":\"" + deviceId + "\",\"type\":\"mic\",\"firmware\":\"" + FW_VERSION +
               "\",\"ip\":\"" + WiFi.localIP().toString() + "\",\"sampleRate\":16000,\"transport\":\"wifi\"}";
    backendPost("/devices/register", "application/json", (const uint8_t*)b.c_str(), b.length());
    lastBeat = now;
  }
  if (now - lastPoll > 700) {                       // poll commands: {"command":"start|stop|none","sessionId":"..."}
    String out;
    if (backendPost("/devices/" + deviceId + "/commands/next", "application/json", (const uint8_t*)"{}", 2, &out)) {
      int si = out.indexOf("\"sessionId\":\"");
      String sid = si >= 0 ? out.substring(si + 13, out.indexOf('"', si + 13)) : "";
      if (out.indexOf("\"start\"") >= 0) { wifiSession = sid; wifiChunkLen = 0; streaming = true; }
      if (out.indexOf("\"stop\"")  >= 0) { streaming = false; wifiSession = ""; }
    }
    lastPoll = now;
  }
}

// Collects ~1 s of PCM, then uploads it as one chunk (seq keeps ordering + gap detection on the server).
static void wifiAudio(uint16_t n) {
  if (wifiSession.length() == 0) return;
  memcpy(wifiChunk + wifiChunkLen, pcmBuf, n * 2);
  wifiChunkLen += n * 2;
  if (wifiChunkLen >= 32000) {
    String path = "/devices/" + deviceId + "/audio?sessionId=" + wifiSession + "&seq=" + String(seqNo) +
                  "&espMs=" + String(millis()) + "&rate=16000";
    backendPost(path, "application/octet-stream", wifiChunk, wifiChunkLen);
    wifiChunkLen = 0;
  }
}
#endif

void setup() {
  Serial.setTxBufferSize(8192);                // must be set BEFORE begin() on ESP32
  Serial.begin(SERIAL_BAUD);
  pinMode(STATUS_LED_PIN, OUTPUT);
  digitalWrite(STATUS_LED_PIN, LOW);
  delay(300);
  for (int i = 0; i < 3; i++) { Serial.println("\n#BOOT Nani's Kitchen MIC - send P for info"); delay(200); }

  i2s.setPins(MIC_SCK_PIN, MIC_WS_PIN, -1 /*dout*/, MIC_SD_PIN /*din*/);
  i2s.setTimeout(100);
  i2sOk = i2s.begin(I2S_MODE_STD, SAMPLE_RATE, I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_STEREO, I2S_STD_SLOT_BOTH);
  if (!i2sOk) {
    Serial.println("#FAIL I2S init failed - check pins / board selection");
  } else {
    for (int k = 0; k < 10; k++) readFrames();    // let the mic settle (INMP441 needs ~85 ms after clock start)
    autoDetectChannel();
  }
  infoLine();
#if ENABLE_WIFI
  wifiSetup();
#endif
}

void loop() {
  handleCommands();
#if ENABLE_WIFI
  wifiLoop();
#endif
  if (!i2sOk) { delay(200); return; }
  if (!streaming) {
    digitalWrite(STATUS_LED_PIN, (millis() / 1000) % 2);   // slow blink = idle
    readFrames();                                           // keep DMA drained so streaming starts clean
    return;
  }
  digitalWrite(STATUS_LED_PIN, HIGH);                       // solid = streaming
  size_t n = readFrames();
  if (n == 0) return;
  bool clipped = convert(n);
#if ENABLE_WIFI
  if (wifiSession.length()) { wifiAudio((uint16_t)n); return; }
#endif
  sendPacket((uint16_t)n, clipped);
}

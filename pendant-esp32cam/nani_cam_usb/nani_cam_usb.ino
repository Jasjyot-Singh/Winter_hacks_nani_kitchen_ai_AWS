/*
 * Nani's Kitchen AI - Hardware CAMERA firmware (AI-Thinker ESP32-CAM, OV2640 or GC2145)
 * ---------------------------------------------------------------------------------------
 * Arduino IDE : Board "AI Thinker ESP32-CAM"  (esp32 core 3.x)
 *               Partition Scheme "Huge APP (3MB No OTA/1MB SPIFFS)"   PSRAM: Enabled (default on this board)
 * Upload      : ESP32-CAM-MB USB board -> just press Upload. (Plain FTDI: GPIO0 to GND while resetting.)
 * Serial      : 921600 baud  (Serial Monitor must be 921600 to read the text lines)
 *
 * TODAY  : ESP32-CAM --USB--> laptop hardware_hub.py (auto-detects this board) --> backend --> phone app
 * FUTURE : set ENABLE_WIFI 1 + secrets.h -> joins Wi-Fi, registers at the deployed backend and uploads frames.
 *
 * USB protocol (same frame format as the earlier firmware):
 *   frame      : "NANI" | u32 jpegLength (little-endian) | JPEG bytes
 *   text line  : starts with '#', ends with '\n'
 *   commands   : 'P' info      'R' start streaming   'X' stop streaming   'S' one snapshot frame
 *                'F' flash LED toggle                'Q'+'0'..'9' JPEG quality (0 = best, 9 = smallest)
 *                'Z'+'0'..'2' frame size: 0 = QVGA 320x240 (fastest over USB), 1 = HVGA 480x320, 2 = VGA 640x480
 *                'V'+'0'/'1' vertical flip      'M'+'0'/'1' mirror
 */

#include "esp_camera.h"
#include "img_converters.h"
#include <Arduino.h>
#include <stdarg.h>

#define ENABLE_WIFI 0   // FUTURE: 1 = Wi-Fi + deployed backend (needs secrets.h, see secrets.example.h)

// AI-Thinker ESP32-CAM pins (same as your previous firmware)
#define PWDN_GPIO_NUM     32
#define RESET_GPIO_NUM    -1
#define XCLK_GPIO_NUM      0
#define SIOD_GPIO_NUM     26
#define SIOC_GPIO_NUM     27
#define Y9_GPIO_NUM       35
#define Y8_GPIO_NUM       34
#define Y7_GPIO_NUM       39
#define Y6_GPIO_NUM       36
#define Y5_GPIO_NUM       21
#define Y4_GPIO_NUM       19
#define Y3_GPIO_NUM       18
#define Y2_GPIO_NUM        5
#define VSYNC_GPIO_NUM    25
#define HREF_GPIO_NUM     23
#define PCLK_GPIO_NUM     22
#define FLASH_LED_PIN      4
#define STATUS_LED_PIN    33   // active LOW

static const char*    FW_VERSION  = "1.0.0";
static const uint32_t SERIAL_BAUD = 921600;

struct JpgPacket { uint8_t* buf; size_t len; };

// One lock for ALL serial output, so a text reply can never land in the middle of a JPEG frame.
static SemaphoreHandle_t serialLock = NULL;
static void say(const char* fmt, ...) {
  char buf[256];
  va_list ap; va_start(ap, fmt); vsnprintf(buf, sizeof(buf), fmt, ap); va_end(ap);
  if (serialLock) xSemaphoreTake(serialLock, portMAX_DELAY);
  Serial.print(buf);
  if (serialLock) xSemaphoreGive(serialLock);
}

QueueHandle_t txQueue = NULL;
volatile bool streaming = false;
volatile bool flashOn = false;
bool camReady = false;
bool nativeJpeg = false;
int  jpegQuality = 12;              // sensor JPEG quality (lower = better/larger)
int  swJpegQuality = 60;            // software JPEG quality for RGB565 sensors (GC2145)
uint16_t sensorPid = 0;
uint32_t framesSent = 0;

static const char* sizeName(framesize_t f) {
  switch (f) { case FRAMESIZE_QVGA: return "320x240"; case FRAMESIZE_HVGA: return "480x320";
               case FRAMESIZE_VGA: return "640x480"; default: return "other"; }
}

static void infoLine() {
  sensor_t* s = esp_camera_sensor_get();
  framesize_t fs = s ? (framesize_t)s->status.framesize : FRAMESIZE_QVGA;
  say("#NANI-CAM fw=%s cam=%s sensor=0x%04X fmt=%s size=%s q=%d psram=%d flash=%d frames=%lu wifi=%d\n",
                FW_VERSION, camReady ? "ok" : "fail", sensorPid, nativeJpeg ? "JPEG" : "RGB565->JPEG",
                sizeName(fs), nativeJpeg ? jpegQuality : swJpegQuality, psramFound() ? 1 : 0, flashOn ? 1 : 0,
                (unsigned long)framesSent, ENABLE_WIFI);
}

static bool grabJpeg(uint8_t** out, size_t* len) {
  camera_fb_t* fb = esp_camera_fb_get();
  if (!fb) return false;
  bool ok;
  if (fb->format == PIXFORMAT_JPEG) {
    *out = (uint8_t*)(psramFound() ? ps_malloc(fb->len) : malloc(fb->len));
    ok = *out != NULL;
    if (ok) { memcpy(*out, fb->buf, fb->len); *len = fb->len; }
  } else {
    ok = frame2jpg(fb, swJpegQuality, out, len);
  }
  esp_camera_fb_return(fb);
  return ok;
}

// Core 0: writes finished JPEGs to USB while core 1 captures the next frame.
static void usbTxTask(void*) {
  JpgPacket pkt;
  for (;;) {
    if (xQueueReceive(txQueue, &pkt, portMAX_DELAY) == pdTRUE) {
      if (pkt.buf && pkt.len > 0) {
        uint32_t n = (uint32_t)pkt.len;
        uint8_t hdr[8] = {'N', 'A', 'N', 'I', (uint8_t)(n & 0xFF), (uint8_t)((n >> 8) & 0xFF),
                          (uint8_t)((n >> 16) & 0xFF), (uint8_t)((n >> 24) & 0xFF)};
        xSemaphoreTake(serialLock, portMAX_DELAY);
        Serial.write(hdr, 8);
        Serial.write(pkt.buf, pkt.len);
        xSemaphoreGive(serialLock);
        framesSent++;
      }
      free(pkt.buf);
    }
  }
}

static camera_config_t baseConfig(pixformat_t pix, framesize_t size) {
  camera_config_t c = {};
  c.ledc_channel = LEDC_CHANNEL_0; c.ledc_timer = LEDC_TIMER_0;
  c.pin_d0 = Y2_GPIO_NUM; c.pin_d1 = Y3_GPIO_NUM; c.pin_d2 = Y4_GPIO_NUM; c.pin_d3 = Y5_GPIO_NUM;
  c.pin_d4 = Y6_GPIO_NUM; c.pin_d5 = Y7_GPIO_NUM; c.pin_d6 = Y8_GPIO_NUM; c.pin_d7 = Y9_GPIO_NUM;
  c.pin_xclk = XCLK_GPIO_NUM; c.pin_pclk = PCLK_GPIO_NUM; c.pin_vsync = VSYNC_GPIO_NUM; c.pin_href = HREF_GPIO_NUM;
  c.pin_sccb_sda = SIOD_GPIO_NUM; c.pin_sccb_scl = SIOC_GPIO_NUM;
  c.pin_pwdn = PWDN_GPIO_NUM; c.pin_reset = RESET_GPIO_NUM;
  c.xclk_freq_hz = 20000000;
  c.pixel_format = pix;
  c.frame_size = size;
  c.jpeg_quality = jpegQuality;
  c.grab_mode = CAMERA_GRAB_LATEST;
  c.fb_count = psramFound() ? 2 : 1;
  c.fb_location = psramFound() ? CAMERA_FB_IN_PSRAM : CAMERA_FB_IN_DRAM;
  return c;
}

static void initCamera() {
  // 1) native JPEG (OV2640): init at VGA so we can switch sizes later, then drop to QVGA for USB speed
  camera_config_t cfg = baseConfig(PIXFORMAT_JPEG, psramFound() ? FRAMESIZE_VGA : FRAMESIZE_QVGA);
  esp_err_t err = esp_camera_init(&cfg);
  if (err == ESP_OK) {
    nativeJpeg = true;
  } else {
    // 2) GC2145 and others without JPEG: RGB565 + software JPEG
    esp_camera_deinit();
    delay(60);
    cfg = baseConfig(PIXFORMAT_RGB565, FRAMESIZE_QVGA);
    err = esp_camera_init(&cfg);
    nativeJpeg = false;
  }
  if (err != ESP_OK) {
    say("#FAIL camera init error 0x%x - check the ribbon cable and board selection\n", err);
    return;
  }
  sensor_t* s = esp_camera_sensor_get();
  if (s) {
    sensorPid = s->id.PID;
    if (nativeJpeg) s->set_framesize(s, FRAMESIZE_QVGA);
    s->set_whitebal(s, 1);
    s->set_awb_gain(s, 1);
    s->set_ae_level(s, 1);
    s->set_gainceiling(s, (gainceiling_t)2);
  }
  uint8_t* b = NULL; size_t n = 0;
  if (grabJpeg(&b, &n)) { free(b); camReady = true; say("#PASS test frame %u bytes\n", (unsigned)n); }
  else say("#FAIL could not grab a test frame\n");
}

static int readDigit() {
  unsigned long t0 = millis();
  while (!Serial.available() && millis() - t0 < 50) {}
  int d = Serial.read() - '0';
  return (d >= 0 && d <= 9) ? d : -1;
}

static void sendOneFrame() {
  JpgPacket pkt;
  if (camReady && grabJpeg(&pkt.buf, &pkt.len)) {
    if (xQueueSend(txQueue, &pkt, pdMS_TO_TICKS(20)) != pdTRUE) free(pkt.buf);
  }
}

static void handleCommands() {
  while (Serial.available()) {
    char c = (char)Serial.read();
    sensor_t* s = esp_camera_sensor_get();
    if (c == 'P') infoLine();
    else if (c == 'R') { streaming = true;  say("#STREAM on\n"); }
    else if (c == 'X') { streaming = false; say("#STREAM off\n"); }
    else if (c == 'S') sendOneFrame();
    else if (c == 'F') { flashOn = !flashOn; digitalWrite(FLASH_LED_PIN, flashOn ? HIGH : LOW); say("#FLASH %d\n", flashOn); }
    else if (c == 'Q') {
      int d = readDigit();
      if (d >= 0) {
        jpegQuality = 8 + d * 2;            // 8..26 for sensor JPEG
        swJpegQuality = 80 - d * 6;         // 80..26 for software JPEG
        if (s && nativeJpeg) s->set_quality(s, jpegQuality);
        say("#QUALITY %d\n", d);
      }
    } else if (c == 'Z') {
      int d = readDigit();
      if (d >= 0 && d <= 2) {
        if (!nativeJpeg) say("#WARN this sensor has no JPEG - size stays 320x240\n");
        else if (s) {
          framesize_t f = d == 0 ? FRAMESIZE_QVGA : (d == 1 ? FRAMESIZE_HVGA : FRAMESIZE_VGA);
          s->set_framesize(s, f);
          say("#SIZE %s\n", sizeName(f));
        }
      }
    } else if (c == 'V') { int d = readDigit(); if (s && d >= 0) { s->set_vflip(s, d); say("#VFLIP %d\n", d); } }
    else if (c == 'M') { int d = readDigit(); if (s && d >= 0) { s->set_hmirror(s, d); say("#MIRROR %d\n", d); } }
  }
}

#if ENABLE_WIFI
// ------------------------------- FUTURE: Wi-Fi + deployed backend -------------------------------
#include <WiFi.h>
#include <HTTPClient.h>
#include "secrets.h"   // WIFI_SSID, WIFI_PASS, BACKEND_BASE, DEVICE_KEY  (git-ignored)
String deviceId, wifiSession;
unsigned long lastBeat = 0, lastPoll = 0;
static bool post(const String& path, const char* ctype, const uint8_t* body, size_t len, String* out = nullptr) {
  if (WiFi.status() != WL_CONNECTED) return false;
  HTTPClient http; http.begin(String(BACKEND_BASE) + path);
  http.addHeader("Content-Type", ctype); http.addHeader("X-Device-Key", DEVICE_KEY);
  int code = http.POST((uint8_t*)body, len);
  if (out && code > 0) *out = http.getString();
  http.end(); return code >= 200 && code < 300;
}
static void wifiSetup() {
  deviceId = "nani-cam-" + String((uint32_t)(ESP.getEfuseMac() & 0xFFFFFF), HEX);
  WiFi.mode(WIFI_STA); WiFi.begin(WIFI_SSID, WIFI_PASS);
}
static void wifiLoop() {
  if (WiFi.status() != WL_CONNECTED) return;
  unsigned long now = millis();
  if (now - lastBeat > 10000 || lastBeat == 0) {
    String b = "{\"deviceId\":\"" + deviceId + "\",\"type\":\"camera\",\"firmware\":\"" + FW_VERSION + "\",\"ip\":\"" + WiFi.localIP().toString() + "\"}";
    post("/devices/register", "application/json", (const uint8_t*)b.c_str(), b.length()); lastBeat = now;
  }
  if (now - lastPoll > 700) {
    String out;
    if (post("/devices/" + deviceId + "/commands/next", "application/json", (const uint8_t*)"{}", 2, &out)) {
      int si = out.indexOf("\"sessionId\":\"");
      String sid = si >= 0 ? out.substring(si + 13, out.indexOf('"', si + 13)) : "";
      if (out.indexOf("\"start\"") >= 0) wifiSession = sid;
      if (out.indexOf("\"stop\"") >= 0) wifiSession = "";
    }
    lastPoll = now;
  }
  if (wifiSession.length()) {
    uint8_t* b = NULL; size_t n = 0;
    if (grabJpeg(&b, &n)) { post("/devices/" + deviceId + "/frame?sessionId=" + wifiSession, "image/jpeg", b, n); free(b); }
  }
}
#endif

void setup() {
  serialLock = xSemaphoreCreateMutex();
  Serial.setTxBufferSize(16384);            // must be set BEFORE begin()
  Serial.begin(SERIAL_BAUD);
  pinMode(FLASH_LED_PIN, OUTPUT); digitalWrite(FLASH_LED_PIN, LOW);
  pinMode(STATUS_LED_PIN, OUTPUT); digitalWrite(STATUS_LED_PIN, HIGH);
  delay(400);
  for (int i = 0; i < 3; i++) { say("\n#BOOT Nani's Kitchen CAMERA - send P for info\n"); delay(150); }
  initCamera();
  txQueue = xQueueCreate(2, sizeof(JpgPacket));
  xTaskCreatePinnedToCore(usbTxTask, "usb_tx", 4096, NULL, 2, NULL, 0);
  infoLine();
  digitalWrite(STATUS_LED_PIN, LOW);         // LED on = ready
#if ENABLE_WIFI
  wifiSetup();
#endif
}

void loop() {
  handleCommands();
#if ENABLE_WIFI
  wifiLoop();
#endif
  if (streaming && camReady) {
    JpgPacket pkt;
    if (grabJpeg(&pkt.buf, &pkt.len)) {
      if (xQueueSend(txQueue, &pkt, pdMS_TO_TICKS(5)) != pdTRUE) free(pkt.buf);   // drop stale frame, never block capture
    }
    taskYIELD();
  } else {
    delay(10);
  }
}

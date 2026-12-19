/*
 * Nani's Kitchen AI — Max-FPS Dual-Core ESP32-CAM Firmware (GC2145 / OV2640)
 * Board: AI Thinker ESP32-CAM
 * Partition Scheme: Huge APP (3MB No OTA/1MB SPIFFS)
 *
 * Optimizations (~2x faster than single-core RGB565):
 *   1) Prefers YUV422 @ 24MHz (skips RGB->YCbCr conversion in frame2jpg!) with 20MHz & RGB565 fallbacks.
 *   2) Dual-Core FreeRTOS pipeline: Core 1 captures & JPEG-encodes while Core 0 writes USB Serial in parallel.
 *   3) 16 KB UART TX buffer + 921600 baud + disables Wi-Fi interrupts when USB streaming ('H') is active.
 */

#include "esp_camera.h"
#include "esp_http_server.h"
#include "img_converters.h"
#include <WiFi.h>

const char* AP_SSID = "NaniCam-Local";
const char* AP_PASS = "12345678";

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
#define STATUS_LED_PIN    33

struct JpgPacket {
  uint8_t* buf;
  size_t len;
};

QueueHandle_t txQueue = NULL;
httpd_handle_t ui_httpd = NULL;
httpd_handle_t stream_httpd = NULL;
volatile bool flash_on = false;
volatile bool usb_stream_active = false;
bool cam_ready = false;

static void blinkFlash(int times, int ms) {
  for (int i = 0; i < times; i++) {
    digitalWrite(FLASH_LED_PIN, HIGH);
    delay(ms);
    digitalWrite(FLASH_LED_PIN, LOW);
    delay(ms);
  }
}

static bool grabJpegOwned(uint8_t** out_buf, size_t* out_len) {
  camera_fb_t* fb = esp_camera_fb_get();
  if (!fb) return false;
  if (fb->format == PIXFORMAT_JPEG) {
    uint8_t* copy = (uint8_t*)malloc(fb->len);
    if (!copy) { esp_camera_fb_return(fb); return false; }
    memcpy(copy, fb->buf, fb->len);
    *out_buf = copy;
    *out_len = fb->len;
    esp_camera_fb_return(fb);
    return true;
  }
  bool ok = frame2jpg(fb, 55, out_buf, out_len);
  esp_camera_fb_return(fb);
  return ok;
}

// Core 0 task: Drains JPEG queue over USB Serial while Core 1 encodes the next frame
static void usbSerialTxTask(void* param) {
  JpgPacket pkt;
  for (;;) {
    if (xQueueReceive(txQueue, &pkt, portMAX_DELAY) == pdTRUE) {
      if (pkt.buf && pkt.len > 0) {
        uint32_t ulen = (uint32_t)pkt.len;
        uint8_t hdr[8] = {
          'N', 'A', 'N', 'I',
          (uint8_t)(ulen & 0xFF),
          (uint8_t)((ulen >> 8) & 0xFF),
          (uint8_t)((ulen >> 16) & 0xFF),
          (uint8_t)((ulen >> 24) & 0xFF)
        };
        Serial.write(hdr, 8);
        Serial.write(pkt.buf, pkt.len);
        free(pkt.buf);
      }
    }
  }
}

static esp_err_t index_handler(httpd_req_t *req) {
  String ip = WiFi.softAPIP().toString();
  String html =
    "<!DOCTYPE html><html><head><meta name='viewport' content='width=device-width,initial-scale=1'>"
    "<title>Nani ESP32-CAM Stream</title></head><body style='font-family:sans-serif;text-align:center;background:#FFFBF5'>"
    "<h2>Nani ESP32-CAM (Wi-Fi Stream)</h2>"
    "<img style='width:100%;max-width:480px;border-radius:12px' src='http://" + ip + ":81/stream' />"
    "</body></html>";
  httpd_resp_set_type(req, "text/html");
  return httpd_resp_send(req, html.c_str(), html.length());
}

static esp_err_t capture_handler(httpd_req_t *req) {
  uint8_t* buf = NULL; size_t len = 0;
  if (!grabJpegOwned(&buf, &len)) { httpd_resp_send_500(req); return ESP_FAIL; }
  httpd_resp_set_type(req, "image/jpeg");
  esp_err_t res = httpd_resp_send(req, (const char *)buf, len);
  free(buf);
  return res;
}

#define PART_BOUNDARY "123456789000000000000987654321"
static esp_err_t stream_handler(httpd_req_t *req) {
  esp_err_t res = ESP_OK;
  char part_buf[64];
  httpd_resp_set_type(req, "multipart/x-mixed-replace;boundary=" PART_BOUNDARY);
  httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
  while (true) {
    uint8_t* buf = NULL; size_t len = 0;
    if (!grabJpegOwned(&buf, &len)) { res = ESP_FAIL; break; }
    size_t hlen = snprintf(part_buf, sizeof(part_buf),
      "\r\n--" PART_BOUNDARY "\r\nContent-Type: image/jpeg\r\nContent-Length: %u\r\n\r\n",
      (unsigned int)len);
    res = httpd_resp_send_chunk(req, part_buf, hlen);
    if (res == ESP_OK) res = httpd_resp_send_chunk(req, (const char *)buf, len);
    free(buf);
    if (res != ESP_OK) break;
  }
  return res;
}

static void startCameraServers() {
  httpd_config_t cfg = HTTPD_DEFAULT_CONFIG();
  cfg.server_port = 80;
  if (httpd_start(&ui_httpd, &cfg) == ESP_OK) {
    httpd_uri_t idx = { "/", HTTP_GET, index_handler, NULL };
    httpd_uri_t cap = { "/capture", HTTP_GET, capture_handler, NULL };
    httpd_register_uri_handler(ui_httpd, &idx);
    httpd_register_uri_handler(ui_httpd, &cap);
  }
  httpd_config_t scfg = HTTPD_DEFAULT_CONFIG();
  scfg.server_port = 81;
  scfg.ctrl_port = 32769;
  if (httpd_start(&stream_httpd, &scfg) == ESP_OK) {
    httpd_uri_t stm = { "/stream", HTTP_GET, stream_handler, NULL };
    httpd_register_uri_handler(stream_httpd, &stm);
  }
}

static camera_config_t makeBaseConfig(pixformat_t pix, framesize_t fsize, int xclk_hz) {
  camera_config_t config;
  config.ledc_channel = LEDC_CHANNEL_0;
  config.ledc_timer   = LEDC_TIMER_0;
  config.pin_d0       = Y2_GPIO_NUM;
  config.pin_d1       = Y3_GPIO_NUM;
  config.pin_d2       = Y4_GPIO_NUM;
  config.pin_d3       = Y5_GPIO_NUM;
  config.pin_d4       = Y6_GPIO_NUM;
  config.pin_d5       = Y7_GPIO_NUM;
  config.pin_d6       = Y8_GPIO_NUM;
  config.pin_d7       = Y9_GPIO_NUM;
  config.pin_xclk     = XCLK_GPIO_NUM;
  config.pin_pclk     = PCLK_GPIO_NUM;
  config.pin_vsync    = VSYNC_GPIO_NUM;
  config.pin_href     = HREF_GPIO_NUM;
  config.pin_sccb_sda = SIOD_GPIO_NUM;
  config.pin_sccb_scl = SIOC_GPIO_NUM;
  config.pin_pwdn     = PWDN_GPIO_NUM;
  config.pin_reset    = RESET_GPIO_NUM;
  config.xclk_freq_hz = xclk_hz;
  config.pixel_format = pix;
  config.frame_size   = fsize;
  config.jpeg_quality = 14;
  config.grab_mode    = CAMERA_GRAB_LATEST;
  config.fb_count     = psramFound() ? 3 : 1;
  config.fb_location  = psramFound() ? CAMERA_FB_IN_PSRAM : CAMERA_FB_IN_DRAM;
  return config;
}

void setup() {
  Serial.begin(115200);
  Serial.setTxBufferSize(16384);
  delay(600);
  Serial.println("\n=== Nani's Kitchen ESP32-CAM Max-FPS Dual-Core ===");

  pinMode(FLASH_LED_PIN, OUTPUT);
  digitalWrite(FLASH_LED_PIN, LOW);
  pinMode(STATUS_LED_PIN, OUTPUT);
  digitalWrite(STATUS_LED_PIN, HIGH);

  struct InitTry { pixformat_t fmt; framesize_t sz; int xclk; const char* label; };
  InitTry tries[] = {
    { PIXFORMAT_JPEG,   psramFound() ? FRAMESIZE_VGA : FRAMESIZE_QVGA, 20000000, "Native JPEG VGA" },
    { PIXFORMAT_RGB565, FRAMESIZE_QVGA,                                20000000, "RGB565 QVGA 20MHz (Normal Color)" }
  };

  esp_err_t err = ESP_FAIL;
  for (int i = 0; i < 2; i++) {
    camera_config_t cfg = makeBaseConfig(tries[i].fmt, tries[i].sz, tries[i].xclk);
    err = esp_camera_init(&cfg);
    if (err == ESP_OK) {
      Serial.printf("[PASS] Camera init OK via %s!\n", tries[i].label);
      break;
    }
    esp_camera_deinit();
    delay(60);
  }

  if (err != ESP_OK) {
    Serial.printf("[FAIL] Camera error 0x%x\n", err);
    return;
  }

  // Indoor kitchen natural-color + FPS tuning
  sensor_t *s = esp_camera_sensor_get();
  if (s) {
    s->set_gainceiling(s, (gainceiling_t)2); // 8x gain ceiling -> shorter shutter -> higher FPS
    s->set_ae_level(s, 1);
    s->set_whitebal(s, 1);
    s->set_awb_gain(s, 1);
    s->set_saturation(s, 0);
  }

  uint8_t* tbuf = NULL; size_t tlen = 0;
  if (grabJpegOwned(&tbuf, &tlen)) {
    Serial.printf("[PASS] Test frame ready: %u bytes\n", (unsigned int)tlen);
    free(tbuf);
    cam_ready = true;
  } else {
    Serial.println("[FAIL] Frame grab failed");
    return;
  }

  txQueue = xQueueCreate(2, sizeof(JpgPacket));
  xTaskCreatePinnedToCore(usbSerialTxTask, "usb_tx", 4096, NULL, 2, NULL, 0);

  WiFi.mode(WIFI_AP);
  WiFi.softAP(AP_SSID, AP_PASS);
  Serial.print("[PASS] Local Hotspot: http://"); Serial.print(WiFi.softAPIP()); Serial.println(":81/stream");
  Serial.println("[INFO] Dual-Core USB Ready ('H' = 921600 baud + Wi-Fi off for max FPS)");

  digitalWrite(STATUS_LED_PIN, LOW);
  blinkFlash(2, 60);
  startCameraServers();
}

void loop() {
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == 'H') {
      Serial.flush();
      Serial.updateBaudRate(921600);
      WiFi.softAPdisconnect(true);
      WiFi.mode(WIFI_OFF); // Free Core 0 & DMA from Wi-Fi interrupts
      usb_stream_active = true;
    } else if (c == 'V') {
      usb_stream_active = true;
    } else if (c == 'X') {
      usb_stream_active = false;
    } else if (c == 'F') {
      flash_on = !flash_on;
      digitalWrite(FLASH_LED_PIN, flash_on ? HIGH : LOW);
    } else if (c == 'S' && cam_ready) {
      JpgPacket pkt;
      if (grabJpegOwned(&pkt.buf, &pkt.len)) {
        if (xQueueSend(txQueue, &pkt, 0) != pdTRUE) free(pkt.buf);
      }
    }
  }

  if (usb_stream_active && cam_ready) {
    JpgPacket pkt;
    if (grabJpegOwned(&pkt.buf, &pkt.len)) {
      if (xQueueSend(txQueue, &pkt, pdMS_TO_TICKS(5)) != pdTRUE) {
        free(pkt.buf); // Drop stale frame cleanly instead of blocking capture
      }
    }
    taskYIELD();
  } else {
    delay(10);
  }
}

# Nani hardware setup (mic first, camera next)

## How it connects today (laptop mode)

```
Mic ESP32 --USB--> laptop: hardware_hub.py (:8095) --> backend (:8080) --USB/adb--> phone app
Camera ESP32-CAM --USB--> laptop: usb_cam_localhost.py (:8090) --> hardware_hub.py reads its stream
```
The hub stamps mic audio and camera frames with one laptop clock, so they line up.

## 1. Wire the INMP441 mic to the ESP32

| INMP441 | ESP32 dev board |
|---|---|
| VDD | 3.3V (not 5V) |
| GND | GND |
| L/R | GND |
| SCK | GPIO 14 |
| WS  | GPIO 15 |
| SD  | GPIO 32 |

Different pins? Change `MIC_SCK_PIN`, `MIC_WS_PIN` and `MIC_SD_PIN` at the top of `nani_mic_usb/nani_mic_usb.ino`.
Do not use GPIO 12 for SD.

## 2. Flash it
1. Arduino IDE: open `nani_mic_usb/nani_mic_usb.ino`.
2. Board: **ESP32 Dev Module** (esp32 core 3.x). Pick the mic's COM port.
3. Upload. Then **close the Serial Monitor** (the hub needs the port).
   To read the device yourself, set the Serial Monitor to **921600** and send `P`: you should see `#NANI-MIC fw=1.0.0 ... i2s=ok`.

## 3. Run the laptop side
```
python pendant-esp32cam/hardware_hub.py            # finds the mic automatically
python pendant-esp32cam/hardware_hub.py --mic-port COM5 --skip-ports COM4   # fixed port, never touch COM4 (camera)
python pendant-esp32cam/hardware_hub.py --simulate-mic                      # no hardware: test tone
```
The backend also starts the hub by itself when the app asks (Record sheet > "Laptop hub: Start").
Backend needs `python` on PATH.

## 4. Test from the app
Create tab > **Record** > pick **Phone camera + Nani mic**:
- Nani mic dot turns green and the level bar moves when you speak.
- **Record a 5-second mic test**, then press Play to hear it on the phone.
- **Mic check** prints min/max/level in the device log (`SILENT` = wiring problem, `CLIPPING` = lower the gain).

## The 3 recording modes
1. **Phone camera + phone mic**: same as before.
2. **Phone camera + Nani mic**: the mic records on the laptop while the phone films. The backend finds the exact offset by matching the phone's own audio against the Nani mic audio, then swaps in the Nani audio.
3. **Nani camera + Nani mic**: both from the hardware, on one clock. Needs the camera stream (usb_cam_localhost.py on :8090).

## Later: Wi-Fi + deployed backend (already built, not switched on)
- Firmware: set `ENABLE_WIFI 1` and copy `secrets.example.h` to `secrets.h` (git-ignored).
- Server: set env var `NANI_DEVICE_KEY` (same value as `DEVICE_KEY` in secrets.h). With no key set, only LAN devices are accepted.
- Devices call `/api/v1/devices/register`, `/devices/{id}/commands/next`, `/devices/{id}/audio`, `/devices/{id}/frame`.
- App: Record sheet > Server > Change > enter the deployed URL. `nani.hardware.transport: auto` switches to Wi-Fi devices when no laptop hub is present.

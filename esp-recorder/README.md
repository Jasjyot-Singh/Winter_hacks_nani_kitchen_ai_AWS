# Nani's Recording Studio (local)

A small web app on this laptop that records the **ESP32-CAM** and the **INMP441 mic ESP** together
over USB, then saves and merges every take automatically. Nothing goes online; the server only
listens on `127.0.0.1`.

## Start
1. Plug the mic ESP into one USB port and the ESP32-CAM into the other.
2. Close the Arduino IDE Serial Monitor (it locks the COM ports).
3. Double-click `start_studio.bat`, or run:
   `python recorder_server.py --out "D:\AWS_hackathon\esp_recordings"`
4. Open http://127.0.0.1:8100

Both boards are found automatically. If one is not found, pick its COM port in its card and press
**Reconnect**, or start with `--mic-port COM3 --cam-port COM5`.

## Recording
- **Start recording** (or the space bar) records the camera and the mic together; press again to stop.
- Every take gets the next number, and when it stops it is saved like this:

```
esp_recordings/
  mic/recording_1.wav        mic only (16 kHz WAV)
  camera/recording_1.mp4     camera only, no sound
  merged/recording_1.mp4     camera + mic, lined up
  recordings.json            the list the app shows
```

- In the list you can play each take (Merged / Camera only / Mic only) and **Rename** it. Renaming
  renames all three files, keeping the number: `recording_1 - Halwa take 1.mp4`.
- If only one board is connected, the app asks first, then records just that one.

## Firmware
Use the sketches already in `pendant-esp32cam/`; no changes are needed for the studio:
- Mic ESP: `pendant-esp32cam/nani_mic_usb/nani_mic_usb.ino`
- ESP32-CAM: `pendant-esp32cam/nani_cam_usb/nani_cam_usb.ino`

Do not run `hardware_hub.py` at the same time as the studio: both want the same COM ports.

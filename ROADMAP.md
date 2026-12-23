# Roadmap

Where tapsight is going, version by version. Each version is a
[milestone](https://github.com/JalajJain7/tapsight/milestones) on GitHub, and
every item links to its issue. Dates are aims, not promises. Pick anything
marked **good first issue** or **help wanted** and say so on the issue.

## Released

- **0.1.0** (Dec 20, 2026): screenshots, taps, swipes, buttons, picture tests,
  MCP server and browser view over USB serial. LVGL 9, LovyanGFX, TFT_eSPI.
  Tested on the Waveshare ESP32-S3-Touch-LCD-1.69.
- **0.2.0** (Dec 21, 2026): `tapsight record`, `tapsight doctor`, OLEDs and
  24/32-bit screens, ESP-IDF component, `device_log` MCP tool.
- **0.3.0** (Dec 23, 2026): tap a button by its label (`tapsight tree`,
  `tap-text`), typing, part-of-screen pictures, `tapsight run` UI flows and
  `tapsight demo` (no board needed).

## 0.3: the agent knows what's on screen (released as 0.3.0)

The agent stops guessing from pixels: it can find a button by its label, type
text, and run whole flows. The two small items left can ship in a 0.3.x.

| Issue | What | Good for a newcomer |
|---|---|---|
| [#13](https://github.com/JalajJain7/tapsight/issues/13) | LVGL object tree: tap a button by its label | |
| [#19](https://github.com/JalajJain7/tapsight/issues/19) | Type text into the device | |
| [#17](https://github.com/JalajJain7/tapsight/issues/17) | `tapsight run`: UI flows in a small YAML file | |
| [#18](https://github.com/JalajJain7/tapsight/issues/18) | Screenshot only part of the screen | |
| [#15](https://github.com/JalajJain7/tapsight/issues/15) | `tapsight record` to GIF or MP4 | yes |
| [#8](https://github.com/JalajJain7/tapsight/issues/8) | `tapsight view` shows where a tap landed | yes |

## 0.4: more boards and registries (February 2027)

Done on the way to 0.4: LVGL 8.3 support (#3), the registry files and
workflows (#10), and a Cheap Yellow Display example with LVGL 8.

| Issue | What | Good for a newcomer |
|---|---|---|
| [#14](https://github.com/JalajJain7/tapsight/issues/14) | Raspberry Pi Pico (RP2040 / RP2350) | |
| [#2](https://github.com/JalajJain7/tapsight/issues/2) | Adafruit_GFX example with GFXcanvas16 | yes |
| [#3](https://github.com/JalajJain7/tapsight/issues/3) | LVGL 8 support | yes |
| [#9](https://github.com/JalajJain7/tapsight/issues/9) | Port detection on Windows | |
| [#20](https://github.com/JalajJain7/tapsight/issues/20) | Faster pictures on big screens | |
| [#6](https://github.com/JalajJain7/tapsight/issues/6) | ESP-IDF: test on a real board | |
| [#10](https://github.com/JalajJain7/tapsight/issues/10) | PlatformIO, Arduino Library Manager and ESP component registry | |
| [#21](https://github.com/JalajJain7/tapsight/issues/21) | Setup guides for Codex, Cursor and other MCP clients | yes |
| [#22](https://github.com/JalajJain7/tapsight/issues/22) | Guide: picture tests on a real board in CI | |

## 0.5: beyond USB (March 2027)

| Issue | What |
|---|---|
| [#12](https://github.com/JalajJain7/tapsight/issues/12) | Wi-Fi transport with a token |
| [#16](https://github.com/JalajJain7/tapsight/issues/16) | Zephyr module |

## 1.0: stable (Q2 2027)

- Protocol version 1 frozen: newer hosts keep working with 1.x firmware.
- Board reports for at least five boards ([#1](https://github.com/JalajJain7/tapsight/issues/1)).
- A docs site ([#23](https://github.com/JalajJain7/tapsight/issues/23)).

## Not planned

- Sending anything off your machine: tapsight talks to your board and your
  agent only, and has no telemetry.
- Capturing what the glass shows with a camera: tapsight reads what the
  firmware drew.

Have an idea that isn't here? Open an issue with the feature template.

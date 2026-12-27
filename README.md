# tapsight

[![CI](https://github.com/JalajJain7/tapsight/actions/workflows/ci.yml/badge.svg)](https://github.com/JalajJain7/tapsight/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/tapsight.svg)](https://pypi.org/project/tapsight/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Let your coding agent see and tap a real ESP32 screen.

![Claude Code uses tapsight to find a cut-off button on a real ESP32 screen, fix it, flash the board and tap it](docs/images/demo.gif)

*Real run on a Waveshare ESP32-S3-Touch-LCD-1.69, played at 2x. The agent sees
the button running off the screen, fixes the line, flashes, then taps it:
"Tapped 0" becomes "Tapped 1".*

tapsight is two small parts: a C++ component in your firmware that can copy
what the screen shows and play back taps, and a program on your laptop
(command line and MCP server) that talks to it over the USB cable you already
flash with. Claude Code, Codex or Cursor can then take a screenshot of the
real device, tap a button, and look again.

> Status: 0.3.0. Screenshots, taps and the browser view work on a real
> Waveshare ESP32-S3-Touch-LCD-1.69 with LVGL 9. Tapping by label, typing and
> flows (new in 0.3) are tested against LVGL 9 on a computer. The other
> examples build in CI and wait for a board report.

| On the board, untouched | After taps from the laptop |
|---|---|
| ![tapsight demo screenshot](docs/images/waveshare-lvgl-demo.png) | ![after taps](docs/images/waveshare-lvgl-demo-after-taps.png) |

Both pictures were taken with `tapsight shot` from the real device over USB;
the taps came from `tapsight tap` and `tapsight view`.

## Why

Agents can already edit UI code and flash a board, but then they're blind:
they read the serial log, or look at a simulator that doesn't match the real
panel, touch chip or memory limits. tapsight closes that loop on the real
device, and the same pictures become regression tests you can run on the
desk or in CI.

## Try it without a board

```sh
pip install "tapsight[mcp]"
tapsight demo
```

`tapsight demo` runs a pretend board inside tapsight and shows its screen in
your browser: click to tap. Every command takes `--port demo` to talk to it,
and a coding agent can drive it too:

```sh
claude mcp add tapsight-demo -- uvx --from "tapsight[mcp]" tapsight mcp --port demo
```

It speaks the same protocol as the firmware, with a tap counter, a settings
screen, a text field and a switch, so tapping by label, typing, flows and
picture tests all work on it. It also runs in CI with no hardware.

## Quick start

**1. Add it to the firmware.** PlatformIO:

```ini
lib_deps = https://github.com/JalajJain7/tapsight.git
build_flags = -D TAPSIGHT_ENABLE
```

Arduino IDE: install the library from a ZIP of this repo, then put
`#define TAPSIGHT_ENABLE` above `#include <tapsight.h>` in your sketch.

ESP-IDF (5.1 or newer, no Arduino): add it to `main/idf_component.yml`, turn it
on in `sdkconfig.defaults`, and use `tapsight_idf.h`, which has the same calls
with `Tapsight.beginUsb(240, 280, ...)` (or `beginUart`) in place of `begin`.
See [examples/esp-idf/row_reader](examples/esp-idf/row_reader).

```yaml
dependencies:
  tapsight:
    git: https://github.com/JalajJain7/tapsight.git
```

```ini
CONFIG_TAPSIGHT_ENABLE=y
```

**2. Two hooks for LVGL 9:**

```cpp
#include <tapsight.h>
#include <tapsight_lvgl.h>

static void flush_cb(lv_display_t* d, const lv_area_t* a, uint8_t* px) {
  tapsight_lvgl_flush(d, a, px);   // before any byte swap
  // ... send px to your panel ...
  lv_display_flush_ready(d);
}

void setup() {
  Serial.begin(115200);
  // ... lv_init(), display and input setup ...
  Tapsight.begin(Serial, 240, 280, "my-board", "1.0.0");
  Tapsight.useShadowBuffer();         // a copy of the screen, in PSRAM if present
  tapsight_lvgl_add_touch(display);   // taps from the laptop, and the list of objects
}

void loop() {
  lv_timer_handler();
  Tapsight.poll();
}
```

LVGL 8.3 works too, with LVGL 8's types: `tapsight_lvgl_flush(drv, area,
color_p)` in your `flush_cb` and `tapsight_lvgl_add_touch(disp)` with the
`lv_disp_t*` from `lv_disp_drv_register()`. Rotate the panel itself
(`sw_rotate` off).

Not using LVGL? Call `Tapsight.area(x1, y1, x2, y2, pixels)` wherever you push
pixels to the panel, or give `Tapsight.setRowReader()` a function that reads
rows from your own frame buffer or sprite (`setSwapBytes(true)` for LovyanGFX
sprites). Read `Tapsight.pointer(&x, &y)` from your input code to get taps.

**3. On the laptop:**

```sh
pip install "tapsight[mcp]"
tapsight info
tapsight shot screen.png
tapsight tap 120 200
tapsight tap-text "Settings"         # LVGL: tap the button that says Settings
tapsight type "my-wifi" --enter      # LVGL: type into the field you just tapped
tapsight swipe 200 140 20 140
claude mcp add tapsight -- tapsight mcp
```

Or without installing anything first: `claude mcp add tapsight -- uvx --from "tapsight[mcp]" tapsight mcp`.

The MCP server gives the agent `device_info`, `screenshot`, `tap`,
`screen_objects`, `tap_text` and `type_text` (LVGL apps: what's on screen as
text, tapping a button by its label, and typing into a field), `run_flow`
(a whole flow file, see below), `long_press`, `swipe`, `press_button`, `wait_until_still`, `save_golden`,
`compare` (with a diff picture), `device_log` (the firmware's own log lines,
crash reports included) and `disconnect`, which frees the port so the
agent can flash; the next call reconnects. Leave out `--port` and it finds the
board by itself, which helps because the port name can change after a flash.

More from the command line:

```sh
tapsight view                     # the screen in a browser tab: click to tap, drag to swipe
tapsight golden home              # save the screen as tests/screens/home.png
tapsight compare home --diff d.png
tapsight button 0                 # press a physical button the firmware exposes
tapsight tree                     # LVGL: every object on screen with its text and position
tapsight shot part.png --region 0,0,120,60   # just one part of the screen, quicker on big screens
tapsight record demo.png -s 10    # 10 seconds of the screen as an animated PNG
tapsight doctor                   # can't connect? this says what to change
```

Use `tapsight record demo.gif` or `tapsight record demo.mp4` for sharing with
apps that don't play animated PNGs. Both formats need FFmpeg on your PATH
(with the `libx264` encoder for MP4). If FFmpeg isn't installed, tapsight
reports the fallback and saves `demo.png` instead.

## Picture tests

Installing the host adds a pytest plugin:

```python
def test_settings_opens(screen):
    screen.tap(200, 30)
    assert screen.matches("settings")          # tests/screens/settings.png
    assert screen.matches("clock", ignore=[(0, 0, 240, 20)], tolerance=8)
```

Run `pytest --tapsight-port /dev/cu.usbmodem101`. A missing reference is
saved from the screen on the first run; `--tapsight-update` saves them all
again. A mismatch leaves `tests/screens/.diffs/<name>.diff.png`.

## UI flows

For firmware projects that would rather not write Python, a flow file lists
the steps:

```yaml
- tap: Settings          # by the text on the button
- type: my-wifi
- key: enter
- see: Connected
- expect: settings       # compare with tests/screens/settings.png
```

`tapsight run flows/` runs each file, prints ok or FAIL per step, writes diff
pictures for failed checks and exits 1 on any failure, so it fits a CI job
with a board attached. Agents get the same as the MCP tool `run_flow`. Every
step is in [docs/FLOWS.md](docs/FLOWS.md).

## How it works

The firmware keeps a copy of each finished frame (or reads rows straight from
your buffer) and, when asked, sends it row by row, run-length coded, in small
CRC-checked packets on the same serial port as your logs. Taps go into the UI
through a second, virtual pointer input next to the real touch screen. The
laptop does the heavy work: PNG encoding, MCP and, later, picture compare.
See [docs/PROTOCOL.md](docs/PROTOCOL.md).

## Safety

Everything compiles to nothing unless the build defines `TAPSIGHT_ENABLE`.
With it on, anyone holding the USB cable can read the screen and send taps,
and the firmware says so at boot. Leave it out of release builds.
Screenshots show whatever is on screen, including private data.

## Boards and libraries

| Board | Display library | Capture | Status |
|---|---|---|---|
| Waveshare ESP32-S3-Touch-LCD-1.69 | LVGL 9 | copy in PSRAM | **tested on the board**: screenshots, taps, browser view (macOS, Dec 2026) |
| Waveshare ESP32-S3-Touch-LCD-1.69 | LovyanGFX sprite | rows from the sprite | example builds in CI, hardware test pending |
| ESP32-2432S028R ("Cheap Yellow Display") | TFT_eSPI | rows read back from the ILI9341 | example builds in CI, hardware test pending |
| ESP32-2432S028R ("Cheap Yellow Display") | LVGL 8.3 + TFT_eSPI | rows read back from the ILI9341 | example with a Wi-Fi setup screen and a flow builds in CI, hardware test pending |
| Any board with LVGL 8.3 | LVGL 8.3 | copy of what LVGL flushes | tested against LVGL 8.3 on a computer, at 16-bit (swapped or not) and 32-bit |
| Any ESP32 | your own buffer | rows from your buffer | builds in CI |
| SSD1306 / SH1106 OLED (128 x 64) | your own or Adafruit_SSD1306 buffer | 1-bit rows converted on the way | builds in CI, hardware test pending |
| ESP32, ESP32-S3 with ESP-IDF 5.1 to 5.3 | your own buffer or LVGL 9 | rows from your buffer, or a copy | builds in CI, hardware test pending |

Your board isn't here? It most likely works already: tapsight only needs the
pixels you draw and a serial port. Please open an issue with what you tried.

## Limits

- The picture is your frame buffer, not the glass: a wrong colour order on the
  panel or a dark backlight won't show.
- Pictures travel as RGB565. 24-bit, 32-bit, grey and 1-bit buffers (OLEDs
  such as the SSD1306) are converted on the way with the row readers in
  `tapsight_pixels.h`, and `tapsight_lvgl.h` handles LVGL at 16, 24 and 32
  bits.
- LVGL display rotation is handled (pass the rotated size to
  `Tapsight.begin()`); with other libraries, give tapsight rows in the
  orientation people see.
- Apps that draw straight to the panel with no buffer need to pass each
  rectangle to `Tapsight.area()`.

## Roadmap

0.3 lets the agent find and tap things by their label, type text, take
pictures of part of the screen and run whole UI flows; 0.4 adds more boards; 0.5 adds Wi-Fi. See
[ROADMAP.md](ROADMAP.md), and pick an issue marked **good first issue** to
start.

## Repository

| Path | What |
|---|---|
| `src/` | Device component (Arduino / PlatformIO library, and an ESP-IDF component through `CMakeLists.txt` and `Kconfig`) |
| `host/` | Python command line and MCP server |
| `examples/platformio/waveshare_s3_169_lvgl/` | LVGL 9 demo for the Waveshare ESP32-S3-Touch-LCD-1.69 |
| `examples/platformio/waveshare_s3_169_sprite/` | LovyanGFX sprite drawing app, same board, no LVGL |
| `examples/platformio/cheap_yellow_display/` | TFT_eSPI on the ESP32-2432S028R: no PSRAM, reads rows back from the panel |
| `examples/platformio/cheap_yellow_display_lvgl8/` | LVGL 8.3 Wi-Fi setup screen on the same board, with a flow in `flows/` |
| `examples/RowReader/` | Arduino sketch with your own frame buffer, any ESP32 |
| `examples/MonoBuffer/` | Arduino sketch with a 1-bit SSD1306-style OLED buffer |
| `examples/esp-idf/row_reader/` | The same in a plain ESP-IDF app, over USB Serial/JTAG or a UART |
| `test/native/` | Device core unit tests and a simulated board, run on the computer |
| `test/lvgl/` | The LVGL hooks against real LVGL 9 and 8.3, on the computer |

Run the tests with `make -C test/native test` and `pytest host/tests`.
`make -C test/lvgl LVGL=/path/to/lvgl test` checks the LVGL hooks against a
real LVGL 9 or 8.3 build, including taps on rotated displays.

## Licence

MIT

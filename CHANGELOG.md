# Changelog

All notable changes to this project are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- LVGL 8.3 support (issue #3): `tapsight_lvgl.h` works with LVGL 8.3 as well
  as 9, with LVGL 8's flush callback and display types. Screenshots, taps,
  rotation, the object list, tap by label and typing all work, and
  `LV_COLOR_16_SWAP` is handled. CI checks it against real LVGL 8.3.11 at
  16-bit (plain and swapped) and 32-bit colour.
- Ready for the registries (issue #10): a release now also goes to the
  PlatformIO registry and the ESP Component Registry
  (`publish-registries.yml`, once their tokens are saved), and the library
  passes the Arduino Library Manager checks. CI checks all three packages and
  that every file states the same version. Steps in docs/RELEASING.md.
- Cheap Yellow Display with LVGL 8.3: a Wi-Fi setup screen (text fields,
  on-screen keyboard, switch, button) on the ESP32-2432S028R, with screenshots
  read back from the panel (no PSRAM needed) and a flow in `flows/`. Builds in
  CI, plus a release build checked to hold no tapsight; it waits for a report
  from someone with the board.
- Record GIF and MP4 files with FFmpeg. If it is missing, save an animated PNG instead.

## [0.3.0] - 2026-12-23

The agent knows what's on screen: it can find a button by its label, type
text, look at one part of the screen and run whole flows. And you can try it
without a board.

### Added

- Try it without a board: `tapsight demo` opens a pretend board in the
  browser, and every command, the MCP server, flows and the pytest plugin take
  `--port demo`. The pretend board speaks the real protocol and has a small
  app (counter, settings screen, text field, switch, a physical button), so
  tap by label, typing, part-screen pictures and picture tests all work on it.
- Tap by label (issue #13): `tapsight tree` lists the objects on screen with
  their kind, text, position and state (checked, disabled, focused), and
  `tapsight tap-text "Settings"` taps the one that shows that text. The MCP
  server has the same as `screen_objects` and `tap_text`, so an agent can find
  a button without reading pixel positions off a screenshot. In Python:
  `Device.objects()`, `find()` and `tap_text()`.
- LVGL apps get this from `tapsight_lvgl_add_touch()` with no other change:
  it walks the active screen and the top layer. Other UI code can call
  `Tapsight.setUiWalker()` and report its own objects.
- Typing (issue #19): `tapsight type "my-wifi" --enter` types into the field
  that has focus (tap it first), MCP tool `type_text`, `Device.type_text()` and
  `press_key()`. LVGL apps get it from `tapsight_lvgl_add_touch()`; the text
  reaches the focused object as key events, with or without input groups.
  Other apps call `Tapsight.enableText()` and read `Tapsight.key()`.
- Part of the screen (issue #18): `tapsight shot part.png --region x,y,w,h`,
  `screenshot(region=...)` in Python and x, y, width and height on the MCP
  `screenshot` tool. The device sends only that rectangle; with older firmware
  the host cuts it from a whole picture.
- UI flows (issue #17): `tapsight run flows/` runs YAML files of steps (`tap:
  Settings`, `type`, `key`, `swipe`, `button`, `wait: still`, `see`, `gone`,
  `expect` against a reference picture, `shot`), prints ok or FAIL per step,
  writes diff pictures and exits 1 on any failure. `--save-goldens` makes the
  reference pictures on a first run. The MCP tool `run_flow` takes the same
  steps. The YAML is read by tapsight itself, so nothing new to install. See
  docs/FLOWS.md and the example in the LVGL demo.
- Protocol: new UI (`0x06`), UI_ITEMS (`0x86`) and TEXT (`0x07`) packets, an
  optional rectangle on SHOT, caps bits 3 and 4 and status 6 (nothing to type
  into). Older firmware answers "not supported", and the tools say so.

## [0.2.0] - 2026-12-21

### Added

- `tapsight record demo.png`: records the screen as an animated PNG, which
  browsers and GitHub play. Later frames carry only the part that changed.
- MCP tool `device_log`: the firmware's recent log lines, crash reports and
  boot messages included, so the agent can see why a flash went wrong.
- `tapsight doctor`: checks the cable, the port, the firmware and the picture
  source, and says what to change when something is missing.
- Other pixel formats (issue #7): `tapsight_pixels.h` has row readers for
  24-bit, 32-bit, 8-bit grey and 1-bit buffers, including the SSD1306 page
  layout, converted to RGB565 as rows are sent. `tapsight_lvgl.h` works with
  `LV_COLOR_DEPTH` 16, 24 and 32. New `MonoBuffer` sketch.
- ESP-IDF component (issue #6): `CMakeLists.txt`, `Kconfig` (`CONFIG_TAPSIGHT_ENABLE`,
  off by default) and `idf_component.yml` at the root, and `tapsight_idf.h` with
  the same calls as the Arduino glue over USB Serial/JTAG or a UART.
  `tapsight_lvgl.h` works with either. Example in `examples/esp-idf/row_reader`,
  built in CI with ESP-IDF 5.1, 5.2 and 5.3 for the ESP32 and ESP32-S3, plus a release
  build checked to hold no tapsight.
- Demo GIF at the top of the README, from a real run on the board.
- The host package is on PyPI: `pip install "tapsight[mcp]"`. New GitHub
  releases publish to PyPI by themselves.

## [0.1.0] - 2026-12-20

First stable release. Tested on a real Waveshare ESP32-S3-Touch-LCD-1.69
with LVGL 9 from macOS; the other examples build in CI and wait for board
reports.

### Fixed

- First board test passed on 20 Dec 2026: screenshots, taps and `tapsight view`
  on the Waveshare ESP32-S3-Touch-LCD-1.69 with LVGL 9, from macOS.
- LVGL demo drew nothing on the board: its draw buffer now has the 4-byte
  alignment LVGL asks for.
- First board test (Waveshare ESP32-S3-Touch-LCD-1.69 on macOS): opening the
  port restarted the board, so a screenshot asked for right away found no
  frame yet. The host now turns RTS off before DTR when it opens the port,
  resends HELLO while the board boots, and waits for the first frame for up to
  5 seconds after connecting.

### Added

- LVGL display rotation: taps are turned back into the panel's own
  orientation, so screen coordinates land right at 90, 180 and 270 degrees.
- LVGL integration test that runs the hooks against a real LVGL 9 build.
- Changed rows only: after the first picture, a screenshot sends just the rows
  that changed (4 bytes of memory per screen row on the device). On the
  simulator a tap that changes one button sends 60 of 280 rows.

## [0.1.0-alpha.1] - 2026-12-19

### Added

- Device component for Arduino and PlatformIO: a framed, CRC-checked protocol
  that shares the serial port with log output; run-length coded RGB565
  screenshots sent row by row; tap, long press and swipe playback through a
  virtual pointer; physical button presses; frame rate reporting. Compiled out
  unless `TAPSIGHT_ENABLE` is defined.
- Capture from a shadow copy (LVGL flush hook), or rows read from your own
  buffer, a sprite or the panel itself.
- LVGL 9 helpers: one-line flush hook and a host-driven pointer input.
- Host: `tapsight` command line (`info`, `shot`, `tap`, `long-press`, `swipe`,
  `button`, `wait`, `golden`, `compare`, `view`), an MCP server with the same
  tools, a pytest plugin with `screen.matches(name)`, and picture compare with
  diff images.
- Examples: Waveshare ESP32-S3-Touch-LCD-1.69 with LVGL 9 and with a
  LovyanGFX sprite, the Cheap Yellow Display with TFT_eSPI, and a plain
  Arduino sketch.
- Tests: device core unit tests and a simulated board, so the host is tested
  end to end without hardware.

[Unreleased]: https://github.com/JalajJain7/tapsight/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/JalajJain7/tapsight/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/JalajJain7/tapsight/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/JalajJain7/tapsight/compare/v0.1.0-alpha.1...v0.1.0
[0.1.0-alpha.1]: https://github.com/JalajJain7/tapsight/commits/v0.1.0-alpha.1

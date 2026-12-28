# Contributing to tapsight

Thanks for helping. Bug reports, board reports and small pull requests are
all welcome, and "it works on my board" is useful too.

## Ways to help

- **Try it on your board** and tell us how it went in an issue, even if it
  just worked. The board table in the README is built from these.
- **Pick an issue** labelled `good first issue` or `help wanted`.
- **Add an example** for a board or display library that isn't covered yet.

## Layout

| Path | What | Language |
|---|---|---|
| `src/tapsight_core.*` | protocol, picture coding, touch playback; no Arduino headers | C++11 |
| `src/tapsight.h` | Arduino glue (header only) | C++11 |
| `src/tapsight_lvgl.h` | LVGL 9 helpers | C++11 |
| `host/src/tapsight/` | command line, MCP server, pytest plugin, browser view | Python 3.10+ |
| `test/native/` | core unit tests and a simulated board on a pseudo-terminal | C++ |
| `test/lvgl/` | the LVGL hooks against a real LVGL 9 build | C++ |
| `docs/PROTOCOL.md` | the wire format | |

## Running the tests

You don't need a board for these:

```sh
make -C test/native test            # device core, with sanitizers
cd host
python -m venv .venv && .venv/bin/pip install -e ".[test,mcp]"
.venv/bin/pytest                     # host, end to end against the simulated board
```

The host tests build `test/native/build/tapsight-sim`, a pretend board that
runs the real device core on a pseudo-terminal (Linux and macOS).

The browser mirror has optional Chromium tests. These run the built-in demo
board, so no hardware is needed. From `host/` with the test environment active:

```sh
python -m pip install playwright
python -m playwright install chromium
pytest browser_tests
```

Firmware examples build with PlatformIO:

```sh
pio run -d examples/platformio/waveshare_s3_169_lvgl
```

CI runs all of the above on every push and pull request.

## Ground rules

- Keep the device side small: no allocations after `begin()`, nothing that
  needs PSRAM unless the user asks for the shadow copy, and one `write()` per
  packet.
- Change the wire format only by adding fields at the end of a payload or new
  message types, and update `docs/PROTOCOL.md` in the same pull request.
- Anything that lets the host do more on the device must stay behind
  `TAPSIGHT_ENABLE`.
- Never commit screenshots that show private data.
- Plain, short sentences in docs and messages.

## Pull requests

1. One change per pull request, with a test when the code can be tested
   without hardware.
2. Say which board you tried it on, or that you didn't.
3. By contributing you agree that your work is released under the MIT licence.

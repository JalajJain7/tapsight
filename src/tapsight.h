// tapsight: let a coding agent see and tap a real device screen over USB serial.
//
// Off unless the build defines TAPSIGHT_ENABLE (for PlatformIO:
// build_flags = -D TAPSIGHT_ENABLE). Without it every call below compiles to
// nothing, so a release build carries no screen capture or touch injection.
//
//   #include <tapsight.h>
//   Tapsight.begin(Serial, 240, 280);   // after Serial.begin()
//   Tapsight.useShadowBuffer();         // keep a copy of what was drawn
//   ... in your display flush callback, before any byte swapping:
//   Tapsight.area(x1, y1, x2, y2, pixels);
//   Tapsight.frameDone();               // optional, after the last area
//   ... in loop():
//   Tapsight.poll();
//
// LVGL 9 users: see tapsight_lvgl.h for a one-line flush hook and a virtual
// touch input.
//
// SPDX-License-Identifier: MIT
#pragma once

#include <Arduino.h>

#include "tapsight_core.h"

#define TAPSIGHT_VERSION "0.1.0-dev"

#ifdef TAPSIGHT_ENABLE

class TapsightClass {
 public:
  // Starts tapsight on a serial stream that the app has already begun.
  // board and firmware are shown to the host (keep them short).
  bool begin(Stream& io, int width, int height, const char* board = "", const char* firmware = "");

  // Keeps a full copy of the screen, filled by area(). Uses PSRAM when the
  // board has it. Returns false if there wasn't enough memory.
  bool useShadowBuffer();
  // Or read rows straight from the app's own frame buffer or sprite.
  void setRowReader(tapsight::RowReader fn, void* ctx = nullptr);
  // Set when the buffer holds big-endian RGB565 (LovyanGFX sprites do).
  void setSwapBytes(bool swap);

  // Call from the display flush callback with the rectangle just drawn.
  void area(int x1, int y1, int x2, int y2, const uint16_t* pixels);

  // Lets the host send taps and swipes. The app reads them with pointer().
  void enableTouch(bool on = true);
  // For the app's input device: true while the injected finger is down.
  bool pointer(int* x, int* y);

  // Physical buttons the host may press. Read them next to your GPIO reads:
  //   bool pressed = digitalRead(0) == LOW || Tapsight.button(0);
  void setButtons(uint8_t count);
  bool button(int index);

  // Optional: call once per finished frame so the host can see the frame rate.
  void frameDone();

  // Reads host requests and runs touch playback. Call every loop().
  void poll();

  bool started() const { return io_ != nullptr; }

 private:
  Stream* io_ = nullptr;
  tapsight::Core core_;
  const char* board_ = "";
  const char* firmware_ = "";
  int w_ = 0, h_ = 0;
};

#else  // TAPSIGHT_ENABLE not set: everything is a no-op

class TapsightClass {
 public:
  bool begin(Stream&, int, int, const char* = "", const char* = "") { return false; }
  bool useShadowBuffer() { return false; }
  void setRowReader(tapsight::RowReader, void* = nullptr) {}
  void setSwapBytes(bool) {}
  void area(int, int, int, int, const uint16_t*) {}
  void enableTouch(bool = true) {}
  bool pointer(int*, int*) { return false; }
  void setButtons(uint8_t) {}
  bool button(int) { return false; }
  void frameDone() {}
  void poll() {}
  bool started() const { return false; }
};

#endif

extern TapsightClass Tapsight;

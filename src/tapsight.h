// tapsight: let a coding agent see and tap a real device screen over USB serial.
//
// Off unless TAPSIGHT_ENABLE is defined before this header is included:
//   PlatformIO:   build_flags = -D TAPSIGHT_ENABLE
//   Arduino IDE:  #define TAPSIGHT_ENABLE  above  #include <tapsight.h>
// Without it every call below compiles to nothing, so a release build carries
// no screen capture or touch injection. Include it the same way in every file
// of a sketch.
//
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
#include "tapsight_pixels.h"

#define TAPSIGHT_VERSION "0.2.0"

#ifdef TAPSIGHT_ENABLE

class TapsightClass : private tapsight::Port {
 public:
  // Starts tapsight on a serial stream that the app has already begun.
  // board and firmware are shown to the host (keep them short).
  bool begin(Stream& io, int width, int height, const char* board = "", const char* firmware = "") {
    if (io_) return true;
    w_ = width;
    h_ = height;
    names_[0] = board ? board : "";
    names_[1] = firmware ? firmware : "";
    uint8_t* scratch = (uint8_t*)malloc(tapsight::kHeaderSize + tapsight::kMaxPayload + tapsight::kTrailerSize);
    uint16_t* row = (uint16_t*)malloc((size_t)width * 2);
    uint32_t* hashes = (uint32_t*)malloc((size_t)height * 4);  // for changed-rows-only pictures
    if (!scratch || !row) {
      free(scratch);
      free(row);
      free(hashes);
      return false;
    }
    io_ = &io;
    core_.begin(this, width, height, scratch, row);
    core_.setRowHashes(hashes);  // fine if null: every picture is then sent whole
    core_.setMicros(nowMicros);
    core_.setInfoFiller(fillInfo, names_);
    io.println(F("[tapsight] " TAPSIGHT_VERSION " on: this serial port can read the screen and send taps. "
                 "Build without TAPSIGHT_ENABLE before you ship."));
    return true;
  }

  // Keeps a full copy of the screen, filled by area(). Uses PSRAM when the
  // board has it. Returns false if there wasn't enough memory.
  bool useShadowBuffer() {
    if (!io_) return false;
    const size_t n = (size_t)w_ * h_ * 2;
    uint16_t* buf = nullptr;
#if defined(ESP32)
    if (psramFound()) buf = (uint16_t*)ps_malloc(n);
#endif
    if (!buf) buf = (uint16_t*)malloc(n);
    if (!buf) {
      io_->println(F("[tapsight] not enough memory for a copy of the screen; use setRowReader()"));
      return false;
    }
    memset(buf, 0, n);
    core_.setShadow(buf);
    return true;
  }

  // Or read rows straight from the app's own frame buffer, sprite or panel.
  void setRowReader(tapsight::RowReader fn, void* ctx = nullptr) { core_.setRowReader(fn, ctx); }
  // Set when the buffer holds big-endian RGB565 (LovyanGFX sprites do).
  void setSwapBytes(bool swap) { core_.setSwapBytes(swap); }

  // Call from the display flush callback with the rectangle just drawn.
  void area(int x1, int y1, int x2, int y2, const uint16_t* pixels) {
    if (io_) core_.area(x1, y1, x2, y2, pixels);
  }
  // Optional: call once per finished frame so the host can see the frame rate.
  void frameDone() {
    if (io_) core_.frameDone(millis());
  }

  // Lets the host list the objects on screen (tapsight_lvgl_add_touch() sets
  // this for LVGL apps).
  void setUiWalker(tapsight::UiWalker fn, void* ctx = nullptr) { core_.setUiWalker(fn, ctx); }

  // Lets the host send taps and swipes. The app reads them with pointer().
  void enableTouch(bool on = true) { core_.setTouchEnabled(on); }
  // For the app's input code: true while the injected finger is down.
  bool pointer(int* x, int* y) { return io_ ? core_.pointer(x, y) : false; }

  // Physical buttons the host may press. Read them next to your GPIO reads:
  //   bool pressed = digitalRead(0) == LOW || Tapsight.button(0);
  void setButtons(uint8_t count) { core_.setButtons(count); }
  bool button(int index) { return io_ ? core_.button(index) : false; }

  // Text the host types (tapsight type "hello"), one Unicode character at a
  // time; Enter, Backspace and arrows come as tapsight::kKeyEnter and so on.
  // tapsight_lvgl_add_touch() turns this on and delivers it for LVGL apps.
  void enableText(bool on = true) { core_.setTextEnabled(on); }
  bool key(uint32_t* c) { return io_ ? core_.key(c) : false; }
  // Call when the app has nowhere to put the text (nothing focused).
  void keyFailed() { core_.keyFailed(); }

  // Reads host requests and runs touch playback. Call every loop(), from the
  // same task that draws the UI.
  void poll() {
    if (!io_) return;
    uint8_t buf[64];
    while (io_->available() > 0) {
      size_t n = 0;
      while (n < sizeof buf && io_->available() > 0) {
        int c = io_->read();
        if (c < 0) break;
        buf[n++] = (uint8_t)c;
      }
      if (!n) break;
      core_.feed(buf, n, millis());
    }
    core_.tick(millis());
  }

  bool started() const { return io_ != nullptr; }
  tapsight::Core& core() { return core_; }

 private:
  void write(const uint8_t* data, size_t n) override {
    // One write per packet, so log lines from other code can't land inside it.
    size_t done = 0;
    while (done < n) {
      size_t w = io_->write(data + done, n - done);
      if (!w) break;  // host gone or buffer stuck: drop the rest
      done += w;
    }
  }
  static uint32_t nowMicros() { return (uint32_t)micros(); }
  static void fillInfo(void* ctx, tapsight::DeviceInfo* info) {
    const char** names = (const char**)ctx;
    info->board = names[0];
    info->firmware = names[1];
#if defined(ESP32)
    info->freeHeap = ESP.getFreeHeap();
    info->freePsram = psramFound() ? ESP.getFreePsram() : 0;
#endif
  }

  Stream* io_ = nullptr;
  tapsight::Core core_;
  const char* names_[2] = {"", ""};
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
  void frameDone() {}
  void setUiWalker(tapsight::UiWalker, void* = nullptr) {}
  void enableTouch(bool = true) {}
  bool pointer(int*, int*) { return false; }
  void setButtons(uint8_t) {}
  bool button(int) { return false; }
  void enableText(bool = true) {}
  bool key(uint32_t*) { return false; }
  void keyFailed() {}
  void poll() {}
  bool started() const { return false; }
};

#endif

// One instance shared by every file that includes this header.
inline TapsightClass& tapsight_instance() {
  static TapsightClass instance;
  return instance;
}
static TapsightClass& Tapsight = tapsight_instance();

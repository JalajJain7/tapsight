// tapsight for ESP-IDF apps (no Arduino): let a coding agent see and tap a
// real device screen over USB serial.
//
// Off unless CONFIG_TAPSIGHT_ENABLE is set (idf.py menuconfig > Component
// config > tapsight, or CONFIG_TAPSIGHT_ENABLE=y in sdkconfig.defaults). The
// component then defines TAPSIGHT_ENABLE for you. Without it every call below
// compiles to nothing, so a release build carries no screen capture or touch
// injection.
//
//   Tapsight.beginUsb(240, 280, "my-board", "1.0.0");  // USB Serial/JTAG port
//   // or Tapsight.beginUart(UART_NUM_0, 240, 280, ...) after uart_driver_install()
//   Tapsight.useShadowBuffer();            // keep a copy of what was drawn
//   ... in your display flush callback, before any byte swapping:
//   Tapsight.area(x1, y1, x2, y2, pixels);
//   Tapsight.frameDone();                  // optional, after the last area
//   ... in the task that draws the UI, every few milliseconds:
//   Tapsight.poll();
//
// LVGL 9 users: tapsight_lvgl.h works here too.
//
// SPDX-License-Identifier: MIT
#pragma once

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "driver/uart.h"
#include "esp_heap_caps.h"
#include "esp_idf_version.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "sdkconfig.h"
#include "soc/soc_caps.h"
#include "tapsight_core.h"
#include "tapsight_pixels.h"

#if SOC_USB_SERIAL_JTAG_SUPPORTED
#include "driver/usb_serial_jtag.h"
#if ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(5, 3, 0)
#include "driver/usb_serial_jtag_vfs.h"
#endif
#endif

#define TAPSIGHT_VERSION "0.3.0"

#if defined(CONFIG_TAPSIGHT_ENABLE) && !defined(TAPSIGHT_ENABLE)
#define TAPSIGHT_ENABLE
#endif

#ifdef TAPSIGHT_ENABLE

class TapsightIdf : private tapsight::Port {
 public:
#if SOC_USB_SERIAL_JTAG_SUPPORTED
  // Uses the chip's built-in USB Serial/JTAG port (ESP32-S3, C3, C6, H2, P4).
  // Installs its driver if the app hasn't, and moves the console onto that
  // driver so log lines and tapsight packets don't trip over each other.
  bool beginUsb(int width, int height, const char* board = "", const char* firmware = "") {
    if (kind_ != Kind::None) return true;
    usb_serial_jtag_driver_config_t cfg = {};
    cfg.rx_buffer_size = 1024;
    cfg.tx_buffer_size = 4096;
    const esp_err_t err = usb_serial_jtag_driver_install(&cfg);
    if (err != ESP_OK && err != ESP_ERR_INVALID_STATE) return false;  // INVALID_STATE: already installed
#if ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(5, 3, 0)
    usb_serial_jtag_vfs_use_driver();
#endif
    // Before ESP-IDF 5.3 the console can't use the driver: a log line printed
    // while a screenshot is going out can then land inside it, and the host
    // has to ask for that picture again.
    kind_ = Kind::Usb;
    return start(width, height, board, firmware);
  }
#endif

  // Uses a UART whose driver the app has already installed with
  // uart_driver_install() (for boards with a USB-to-UART chip).
  bool beginUart(uart_port_t port, int width, int height, const char* board = "", const char* firmware = "") {
    if (kind_ != Kind::None) return true;
    if (!uart_is_driver_installed(port)) return false;
    uart_ = port;
    kind_ = Kind::Uart;
    return start(width, height, board, firmware);
  }

  // Keeps a full copy of the screen, filled by area(). Uses PSRAM when the
  // board has it. Returns false if there wasn't enough memory.
  bool useShadowBuffer() {
    if (kind_ == Kind::None) return false;
    const size_t n = (size_t)w_ * h_ * 2;
    uint16_t* buf = (uint16_t*)heap_caps_calloc(1, n, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!buf) buf = (uint16_t*)calloc(1, n);
    if (!buf) {
      printf("[tapsight] not enough memory for a copy of the screen; use setRowReader()\n");
      return false;
    }
    core_.setShadow(buf);
    return true;
  }

  // Or read rows straight from the app's own frame buffer or panel.
  void setRowReader(tapsight::RowReader fn, void* ctx = nullptr) { core_.setRowReader(fn, ctx); }
  // Set when the buffer holds big-endian RGB565.
  void setSwapBytes(bool swap) { core_.setSwapBytes(swap); }

  // Call from the display flush callback with the rectangle just drawn.
  void area(int x1, int y1, int x2, int y2, const uint16_t* pixels) {
    if (kind_ != Kind::None) core_.area(x1, y1, x2, y2, pixels);
  }
  // Optional: call once per finished frame so the host can see the frame rate.
  void frameDone() {
    if (kind_ != Kind::None) core_.frameDone(nowMs());
  }

  // Lets the host list the objects on screen (tapsight_lvgl_add_touch() sets
  // this for LVGL apps).
  void setUiWalker(tapsight::UiWalker fn, void* ctx = nullptr) { core_.setUiWalker(fn, ctx); }

  // Lets the host send taps and swipes. The app reads them with pointer().
  void enableTouch(bool on = true) { core_.setTouchEnabled(on); }
  // For the app's input code: true while the injected finger is down.
  bool pointer(int* x, int* y) { return kind_ != Kind::None ? core_.pointer(x, y) : false; }

  // Physical buttons the host may press. Read them next to your GPIO reads:
  //   bool pressed = gpio_get_level(GPIO_NUM_0) == 0 || Tapsight.button(0);
  void setButtons(uint8_t count) { core_.setButtons(count); }
  bool button(int index) { return kind_ != Kind::None ? core_.button(index) : false; }

  // Text the host types (tapsight type "hello"), one Unicode character at a
  // time; Enter, Backspace and arrows come as tapsight::kKeyEnter and so on.
  // tapsight_lvgl_add_touch() turns this on and delivers it for LVGL apps.
  void enableText(bool on = true) { core_.setTextEnabled(on); }
  bool key(uint32_t* c) { return kind_ != Kind::None ? core_.key(c) : false; }
  // Call when the app has nowhere to put the text (nothing focused).
  void keyFailed() { core_.keyFailed(); }

  // Reads host requests and runs touch playback. Call every few milliseconds
  // from the same task that draws the UI. Never blocks.
  void poll() {
    if (kind_ == Kind::None) return;
    uint8_t buf[64];
    for (;;) {
      const int n = readSome(buf, sizeof buf);
      if (n <= 0) break;
      core_.feed(buf, (size_t)n, nowMs());
    }
    core_.tick(nowMs());
  }

  bool started() const { return kind_ != Kind::None; }
  tapsight::Core& core() { return core_; }

 private:
  enum class Kind { None, Usb, Uart };

  bool start(int width, int height, const char* board, const char* firmware) {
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
      kind_ = Kind::None;
      return false;
    }
    core_.begin(this, width, height, scratch, row);
    core_.setRowHashes(hashes);  // fine if null: every picture is then sent whole
    core_.setMicros(nowMicros);
    core_.setInfoFiller(fillInfo, names_);
    printf("[tapsight] " TAPSIGHT_VERSION
           " on: this serial port can read the screen and send taps. "
           "Turn off CONFIG_TAPSIGHT_ENABLE before you ship.\n");
    fflush(stdout);
    return true;
  }

  int readSome(uint8_t* buf, size_t n) {
#if SOC_USB_SERIAL_JTAG_SUPPORTED
    if (kind_ == Kind::Usb) return usb_serial_jtag_read_bytes(buf, n, 0);
#endif
    if (kind_ == Kind::Uart) return uart_read_bytes(uart_, buf, n, 0);
    return 0;
  }

  void write(const uint8_t* data, size_t n) override {
    // One write per packet, so log lines from other code can't land inside it.
    fflush(stdout);
#if SOC_USB_SERIAL_JTAG_SUPPORTED
    if (kind_ == Kind::Usb) {
      size_t done = 0;
      while (done < n) {
        const int w = usb_serial_jtag_write_bytes(data + done, n - done, pdMS_TO_TICKS(100));
        if (w <= 0) break;  // host gone or buffer stuck: drop the rest
        done += (size_t)w;
      }
      return;
    }
#endif
    if (kind_ == Kind::Uart) uart_write_bytes(uart_, data, n);
  }

  static uint32_t nowMs() { return (uint32_t)(esp_timer_get_time() / 1000); }
  static uint32_t nowMicros() { return (uint32_t)esp_timer_get_time(); }
  static void fillInfo(void* ctx, tapsight::DeviceInfo* info) {
    const char** names = (const char**)ctx;
    info->board = names[0];
    info->firmware = names[1];
    info->freeHeap = esp_get_free_heap_size();
    info->freePsram = (uint32_t)heap_caps_get_free_size(MALLOC_CAP_SPIRAM);
  }

  Kind kind_ = Kind::None;
  uart_port_t uart_ = UART_NUM_0;
  tapsight::Core core_;
  const char* names_[2] = {"", ""};
  int w_ = 0, h_ = 0;
};

#else  // tapsight is off: everything is a no-op

class TapsightIdf {
 public:
  bool beginUsb(int, int, const char* = "", const char* = "") { return false; }
  bool beginUart(uart_port_t, int, int, const char* = "", const char* = "") { return false; }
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
inline TapsightIdf& tapsight_instance() {
  static TapsightIdf instance;
  return instance;
}
static TapsightIdf& Tapsight = tapsight_instance();

// tapsight in a plain ESP-IDF app: your own frame buffer, any display driver.
//
// This app keeps a small 160 x 128 RGB565 buffer, draws a moving bar into it,
// and lets the laptop screenshot it and tap it (a tap moves the bar). Send
// the buffer to your panel where the comment says so.
//
//   idf.py set-target esp32s3 build flash
//   tapsight shot screen.png
//
// sdkconfig.defaults turns tapsight on. For a release build use
//   idf.py -D SDKCONFIG_DEFAULTS=sdkconfig.release build
//
// SPDX-License-Identifier: MIT
#include <string.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "tapsight_idf.h"

static const int W = 160, H = 128;
static uint16_t fb[W * H];  // 40 KB
static int barX = 0;

static bool readRow(void*, int y, uint16_t* out, int w) {
  memcpy(out, fb + y * w, (size_t)w * 2);
  return true;
}

static void draw() {
  for (int y = 0; y < H; y++)
    for (int x = 0; x < W; x++) fb[y * W + x] = (uint16_t)(((y * 31 / H) << 11) | ((x * 63 / W) << 5) | 8);
  for (int y = 40; y < 88; y++)
    for (int x = barX; x < barX + 24 && x < W; x++) fb[y * W + x] = 0xFFFF;
  // ... push fb to your panel here ...
  Tapsight.frameDone();
}

extern "C" void app_main(void) {
#if SOC_USB_SERIAL_JTAG_SUPPORTED
  Tapsight.beginUsb(W, H, "any-esp32", "esp-idf row reader example");
#else
  // Boards with a USB-to-UART chip: install the UART driver, then beginUart().
  uart_driver_install(UART_NUM_0, 1024, 0, 0, nullptr, 0);
  Tapsight.beginUart(UART_NUM_0, W, H, "any-esp32", "esp-idf row reader example");
#endif
  Tapsight.setRowReader(readRow);
  Tapsight.enableTouch();
  draw();

  for (;;) {
    Tapsight.poll();
    int x, y;
    if (Tapsight.pointer(&x, &y) && x != barX) {
      barX = x;  // a tap moves the bar there
      draw();
    }
    vTaskDelay(pdMS_TO_TICKS(5));
  }
}

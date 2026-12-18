// tapsight with your own frame buffer, any ESP32 and any display library.
//
// This sketch keeps a small 160 x 128 RGB565 buffer, draws a moving bar into
// it, and lets the laptop screenshot it and tap it (a tap moves the bar).
// Send the buffer to your panel where the comment says so.
//
// The #define below turns tapsight on. Remove it (or build with PlatformIO's
// build_flags instead) for a release build without screen access.
//
// Then on the laptop: tapsight shot screen.png
//
// SPDX-License-Identifier: MIT
#define TAPSIGHT_ENABLE
#include <tapsight.h>

static const int W = 160, H = 128;
static uint16_t fb[W * H];  // 40 KB; fine on any ESP32
static int barX = 0;

static bool readRow(void*, int y, uint16_t* out, int w) {
  memcpy(out, fb + y * w, w * 2);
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

void setup() {
  Serial.begin(115200);
  Tapsight.begin(Serial, W, H, "any-esp32", "row reader example");
  Tapsight.setRowReader(readRow);
  Tapsight.enableTouch();
  draw();
}

void loop() {
  Tapsight.poll();
  int x, y;
  if (Tapsight.pointer(&x, &y) && x != barX) {
    barX = x;  // a tap moves the bar there
    draw();
  }
  delay(5);
}

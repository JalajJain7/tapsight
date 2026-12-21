// tapsight with a 1-bit display buffer, laid out like an SSD1306 or SH1106
// OLED (128 x 64, pages of 8 rows). With Adafruit_SSD1306, point the reader
// at display.getBuffer() instead of the buffer below.
//
// The laptop sees the OLED as white on black: tapsight shot oled.png
//
// SPDX-License-Identifier: MIT
#define TAPSIGHT_ENABLE
#include <tapsight.h>

static const int W = 128, H = 64;
static uint8_t oled[W * H / 8];  // what the OLED driver would send to the panel
static tapsight::MonoBuffer view{oled, tapsight::MonoLayout::VerticalPages};
static int dotX = 0;

static void setPixel(int x, int y) { oled[(y / 8) * W + x] |= (uint8_t)(1 << (y & 7)); }

static void draw() {
  memset(oled, 0, sizeof oled);
  for (int x = 0; x < W; x++) setPixel(x, 0), setPixel(x, H - 1);  // frame
  for (int y = 0; y < H; y++) setPixel(0, y), setPixel(W - 1, y);
  for (int y = 24; y < 40; y++)
    for (int x = dotX; x < dotX + 16 && x < W; x++) setPixel(x, y);
  // ... send oled to the panel here ...
  Tapsight.frameDone();
}

void setup() {
  Serial.begin(115200);
  Tapsight.begin(Serial, W, H, "oled-128x64", "mono buffer example");
  Tapsight.setRowReader(tapsight::readMonoRow, &view);
  Tapsight.enableTouch();  // taps move the block, just to show input works
  draw();
}

void loop() {
  Tapsight.poll();
  int x, y;
  if (Tapsight.pointer(&x, &y) && x != dotX) {
    dotX = x;
    draw();
  }
  delay(5);
}

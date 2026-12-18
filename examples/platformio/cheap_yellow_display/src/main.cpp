// tapsight on the Cheap Yellow Display: a counter with + and - buttons drawn
// straight to the panel with TFT_eSPI. Screenshots read the panel back row by
// row, so this works without PSRAM.
//
// SPDX-License-Identifier: MIT
#include <Arduino.h>
#include <SPI.h>
#include <TFT_eSPI.h>
#include <XPT2046_Touchscreen.h>
#include <tapsight.h>

static constexpr int kW = 320, kH = 240;  // landscape

static TFT_eSPI tft;
static SPIClass touchSpi(VSPI);
static XPT2046_Touchscreen ts(33, 36);  // CS, IRQ

// Rough calibration for the usual CYD touch glass; adjust for yours.
static bool realTouch(int* x, int* y) {
  if (!ts.tirqTouched() || !ts.touched()) return false;
  TS_Point p = ts.getPoint();
  *x = constrain(map(p.x, 200, 3700, 0, kW - 1), 0, kW - 1);
  *y = constrain(map(p.y, 240, 3800, 0, kH - 1), 0, kH - 1);
  return true;
}

static bool readTouch(int* x, int* y) { return realTouch(x, y) || Tapsight.pointer(x, y); }

// Read one row back from the ILI9341's memory.
static bool readRow(void*, int y, uint16_t* out, int w) {
  tft.readRect(0, y, w, 1, out);
  return true;
}

struct Button {
  int x, y, w, h;
  const char* label;
  bool hit(int px, int py) const { return px >= x && px < x + w && py >= y && py < y + h; }
};
static const Button kMinus = {24, 150, 120, 64, "-"};
static const Button kPlus = {176, 150, 120, 64, "+"};
static int value = 0;

static void drawButton(const Button& b, uint16_t colour) {
  tft.fillRoundRect(b.x, b.y, b.w, b.h, 10, colour);
  tft.setTextColor(TFT_WHITE, colour);
  tft.setTextDatum(MC_DATUM);
  tft.drawString(b.label, b.x + b.w / 2, b.y + b.h / 2, 4);
}

static void drawValue() {
  tft.fillRect(0, 50, kW, 80, TFT_BLACK);
  tft.setTextColor(TFT_YELLOW, TFT_BLACK);
  tft.setTextDatum(MC_DATUM);
  tft.drawNumber(value, kW / 2, 90, 4);
  Tapsight.frameDone();
}

void setup() {
  Serial.begin(921600);
  tft.init();
  tft.setRotation(1);
  tft.fillScreen(TFT_BLACK);
  tft.setTextColor(TFT_LIGHTGREY, TFT_BLACK);
  tft.setTextDatum(TC_DATUM);
  tft.drawString("tapsight on the CYD", kW / 2, 12, 2);
  drawButton(kMinus, 0x8a22);
  drawButton(kPlus, 0x2d0a);
  drawValue();

  touchSpi.begin(25, 39, 32, 33);  // CLK, MISO, MOSI, CS
  ts.begin(touchSpi);
  ts.setRotation(1);

  Tapsight.begin(Serial, kW, kH, "cheap-yellow-display", "counter demo 0.1");
  Tapsight.setRowReader(readRow);
  Tapsight.enableTouch();
  Serial.println("cyd demo: ready");
}

void loop() {
  Tapsight.poll();
  static bool was = false;
  static int sx = 0, sy = 0;
  int x, y;
  const bool down = readTouch(&x, &y);
  if (down && !was) {
    sx = x;
    sy = y;
  }
  if (!down && was) {
    if (kPlus.hit(sx, sy)) value++;
    if (kMinus.hit(sx, sy)) value--;
    drawValue();
    Serial.printf("cyd demo: value %d\n", value);
  }
  was = down;
  delay(10);
}

// tapsight with a LovyanGFX sprite: a small drawing app. Tap the colour
// squares to pick a colour, drag on the canvas to draw, swipe up from the
// bottom edge to clear.
//
// SPDX-License-Identifier: MIT
#include <Arduino.h>
#include <LovyanGFX.hpp>
#include <Wire.h>
#include <tapsight.h>

static constexpr int kW = 240, kH = 280;

class Panel : public lgfx::LGFX_Device {
  lgfx::Panel_ST7789 panel_;
  lgfx::Bus_SPI bus_;
  lgfx::Light_PWM light_;

 public:
  Panel() {
    auto b = bus_.config();
    b.spi_host = SPI2_HOST;
    b.freq_write = 40000000;
    b.pin_sclk = 6;
    b.pin_mosi = 7;
    b.pin_miso = -1;
    b.pin_dc = 4;
    bus_.config(b);
    panel_.setBus(&bus_);
    auto p = panel_.config();
    p.pin_cs = 5;
    p.pin_rst = 8;
    p.panel_width = kW;
    p.panel_height = kH;
    p.memory_width = 240;
    p.memory_height = 320;
    p.offset_y = 20;
    p.invert = true;
    p.readable = false;
    panel_.config(p);
    auto l = light_.config();
    l.pin_bl = 15;
    l.pwm_channel = 7;
    light_.config(l);
    panel_.setLight(&light_);
    setPanel(&panel_);
  }
};

static Panel lcd;
static LGFX_Sprite canvas(&lcd);

// CST816T touch at 0x15 (SDA 11, SCL 10, RST 13)
static void touchBegin() {
  pinMode(13, OUTPUT);
  digitalWrite(13, LOW);
  delay(10);
  digitalWrite(13, HIGH);
  delay(50);
  Wire.begin(11, 10, 400000);
  Wire.beginTransmission(0x15);
  Wire.write(0xFE);
  Wire.write(0x01);  // stay awake
  Wire.endTransmission();
}

static bool realTouch(int* x, int* y) {
  Wire.beginTransmission(0x15);
  Wire.write(0x02);
  if (Wire.endTransmission(false) != 0 || Wire.requestFrom(0x15, 5) != 5) return false;
  uint8_t d[5];
  for (auto& v : d) v = Wire.read();
  if (!(d[0] & 0x0F)) return false;
  *x = ((d[1] & 0x0F) << 8) | d[2];
  *y = ((d[3] & 0x0F) << 8) | d[4];
  return *x < kW && *y < kH;
}

// Real finger or the laptop's: whichever is down.
static bool readTouch(int* x, int* y) { return realTouch(x, y) || Tapsight.pointer(x, y); }

// tapsight reads rows straight out of the sprite.
static bool readRow(void*, int y, uint16_t* out, int w) {
  memcpy(out, (const uint16_t*)canvas.getBuffer() + (size_t)y * w, (size_t)w * 2);
  return true;
}

static const uint32_t kColours[] = {0xff5a5f, 0xffb400, 0x2ec4b6, 0x3a86ff, 0xeceef2};
static constexpr int kSwatch = 40, kTop = 236;
static int colour = 3;
static bool dirty = true;

static void drawChrome() {
  canvas.fillRect(0, kTop, kW, kH - kTop, 0x10141c);
  for (int i = 0; i < 5; i++) {
    const int x = 8 + i * (kSwatch + 6);
    canvas.fillRoundRect(x, kTop + 4, kSwatch, 32, 6, kColours[i]);
    if (i == colour) canvas.drawRoundRect(x - 2, kTop + 2, kSwatch + 4, 36, 8, 0xffffff);
  }
}

static void clearCanvas() {
  canvas.fillRect(0, 0, kW, kTop, 0x1a1e27);
  canvas.setTextColor(0x5c6370);
  canvas.setTextDatum(middle_center);
  canvas.drawString("draw here", kW / 2, kTop / 2);
  drawChrome();
  dirty = true;
}

void setup() {
  Serial.begin(115200);
  lcd.init();
  lcd.setBrightness(200);
  touchBegin();
  canvas.setPsram(true);
  canvas.setColorDepth(16);
  canvas.createSprite(kW, kH);
  clearCanvas();

  Tapsight.begin(Serial, kW, kH, "waveshare-s3-1.69", "sprite demo 0.1");
  Tapsight.setRowReader(readRow);
  Tapsight.setSwapBytes(true);  // LovyanGFX sprites hold big-endian RGB565
  Tapsight.enableTouch();
  Serial.println("sprite demo: ready");
}

void loop() {
  Tapsight.poll();
  static bool was = false;
  static int lx = 0, ly = 0, sy = 0;
  int x, y;
  const bool down = readTouch(&x, &y);
  if (down && !was) sy = y;
  if (down) {
    if (y >= kTop) {
      const int i = (x - 8) / (kSwatch + 6);
      if (!was && i >= 0 && i < 5 && i != colour) {
        colour = i;
        drawChrome();
        dirty = true;
        Serial.printf("sprite demo: colour %d\n", i);
      }
    } else if (was && ly < kTop) {
      canvas.drawWideLine(lx, ly, x, y, 3, kColours[colour]);
      dirty = true;
    }
    lx = x;
    ly = y;
  }
  if (!down && was && sy >= kTop && sy - ly > 60) {
    clearCanvas();  // swipe up from the colour bar
    Serial.println("sprite demo: cleared");
  }
  was = down;
  if (dirty) {
    canvas.pushSprite(0, 0);
    Tapsight.frameDone();
    dirty = false;
  }
  delay(10);
}

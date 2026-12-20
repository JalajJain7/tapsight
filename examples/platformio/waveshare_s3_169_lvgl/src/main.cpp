// tapsight demo: an LVGL 9 app on the Waveshare ESP32-S3-Touch-LCD-1.69 that a
// laptop can screenshot and tap over USB.
//
// Board facts (from Waveshare's schematic): ST7789V2 on SPI (SCLK 6, MOSI 7,
// CS 5, DC 4, RST 8, backlight 15), 240 x 280 with a 20-row offset and
// inverted colours; CST816T touch at I2C 0x15 (SDA 11, SCL 10, RST 13, INT 14).
//
// SPDX-License-Identifier: MIT
#include <Arduino.h>
#include <LovyanGFX.hpp>
#include <Wire.h>
#include <lvgl.h>
#include <tapsight.h>
#include <tapsight_lvgl.h>

static constexpr int kW = 240, kH = 280;

// ---- panel ------------------------------------------------------------------

class Panel : public lgfx::LGFX_Device {
  lgfx::Panel_ST7789 panel_;
  lgfx::Bus_SPI bus_;
  lgfx::Light_PWM light_;

 public:
  Panel() {
    auto b = bus_.config();
    b.spi_host = SPI2_HOST;
    b.spi_mode = 0;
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
    p.pin_busy = -1;
    p.panel_width = kW;
    p.panel_height = kH;
    p.memory_width = 240;
    p.memory_height = 320;
    p.offset_x = 0;
    p.offset_y = 20;
    p.invert = true;
    p.readable = false;
    p.bus_shared = false;
    panel_.config(p);

    auto l = light_.config();
    l.pin_bl = 15;
    l.freq = 5000;
    l.pwm_channel = 7;
    light_.config(l);
    panel_.setLight(&light_);
    setPanel(&panel_);
  }
};

static Panel lcd;

// ---- touch (CST816T) --------------------------------------------------------

static constexpr uint8_t kTouchAddr = 0x15;
static bool touchReadOnce(int* x, int* y, uint32_t* fails);

static void touchBegin() {
  pinMode(13, OUTPUT);
  digitalWrite(13, LOW);
  delay(10);
  digitalWrite(13, HIGH);
  delay(50);
  Wire.begin(11, 10, 400000);
  // Keep the chip awake so it answers when the screen isn't being touched.
  Wire.beginTransmission(kTouchAddr);
  Wire.write(0xFE);
  Wire.write(0x01);
  Wire.endTransmission();
}

static bool touchRead(int* x, int* y) {
  // A touch chip that stops answering is polled once a second, not every
  // read, so the log isn't flooded with I2C errors.
  static uint32_t fails = 0, nextTry = 0;
  if (fails >= 10 && (int32_t)(millis() - nextTry) < 0) return false;
  if (!touchReadOnce(x, y, &fails)) {
    if (fails == 10) Serial.println("demo: touch chip not answering, trying once a second");
    nextTry = millis() + 1000;
    return false;
  }
  return true;
}

static bool touchReadOnce(int* x, int* y, uint32_t* fails) {
  Wire.beginTransmission(kTouchAddr);
  Wire.write(0x02);
  if (Wire.endTransmission(false) != 0 || Wire.requestFrom(kTouchAddr, (uint8_t)5) != 5) {
    (*fails)++;
    return false;
  }
  *fails = 0;
  uint8_t d[5];
  for (int i = 0; i < 5; i++) d[i] = Wire.read();
  if ((d[0] & 0x0F) == 0) return false;
  *x = ((d[1] & 0x0F) << 8) | d[2];
  *y = ((d[3] & 0x0F) << 8) | d[4];
  return *x < kW && *y < kH;
}

static void touchReadCb(lv_indev_t*, lv_indev_data_t* data) {
  int x, y;
  if (touchRead(&x, &y)) {
    data->point.x = x;
    data->point.y = y;
    data->state = LV_INDEV_STATE_PRESSED;
  } else {
    data->state = LV_INDEV_STATE_RELEASED;
  }
}

// ---- LVGL glue ----------------------------------------------------------------

static uint32_t flushes = 0;

static void flushCb(lv_display_t* disp, const lv_area_t* a, uint8_t* px) {
  if (flushes++ == 0) Serial.printf("demo: first flush %d,%d to %d,%d\n", (int)a->x1, (int)a->y1, (int)a->x2, (int)a->y2);
  tapsight_lvgl_flush(disp, a, px);  // copy for screenshots, before the panel gets it
  const int w = a->x2 - a->x1 + 1, h = a->y2 - a->y1 + 1;
  lcd.pushImage(a->x1, a->y1, w, h, (const lgfx::rgb565_t*)px);
  lv_display_flush_ready(disp);
}

static uint32_t tickCb() { return millis(); }

// ---- demo UI ------------------------------------------------------------------

static lv_obj_t* countLabel;
static int count = 0;

static void onTap(lv_event_t*) {
  count++;
  lv_label_set_text_fmt(countLabel, "Tapped %d", count);
  Serial.printf("demo: button tapped, count %d\n", count);
}

static void onSwitch(lv_event_t* e) {
  lv_obj_t* sw = (lv_obj_t*)lv_event_get_target(e);
  Serial.printf("demo: switch %s\n", lv_obj_has_state(sw, LV_STATE_CHECKED) ? "on" : "off");
}

static void buildUi() {
  lv_obj_t* scr = lv_screen_active();
  lv_obj_set_style_bg_color(scr, lv_color_hex(0x10141c), 0);

  lv_obj_t* title = lv_label_create(scr);
  lv_label_set_text(title, "tapsight demo");
  lv_obj_set_style_text_color(title, lv_color_hex(0xeceef2), 0);
  lv_obj_set_style_text_font(title, &lv_font_montserrat_24, 0);
  lv_obj_align(title, LV_ALIGN_TOP_MID, 0, 24);

  lv_obj_t* btn = lv_button_create(scr);
  lv_obj_set_size(btn, 160, 60);
  lv_obj_align(btn, LV_ALIGN_CENTER, 0, -20);
  lv_obj_add_event_cb(btn, onTap, LV_EVENT_CLICKED, nullptr);
  lv_obj_t* bl = lv_label_create(btn);
  lv_label_set_text(bl, "Tap me");
  lv_obj_center(bl);

  countLabel = lv_label_create(scr);
  lv_label_set_text(countLabel, "Tapped 0");
  lv_obj_set_style_text_color(countLabel, lv_color_hex(0xa0a8b8), 0);
  lv_obj_align(countLabel, LV_ALIGN_CENTER, 0, 34);

  lv_obj_t* sw = lv_switch_create(scr);
  lv_obj_align(sw, LV_ALIGN_BOTTOM_MID, 0, -36);
  lv_obj_add_event_cb(sw, onSwitch, LV_EVENT_VALUE_CHANGED, nullptr);
}

// ---- main -----------------------------------------------------------------------

void setup() {
  Serial.begin(115200);
  lcd.init();
  lcd.setBrightness(200);
  touchBegin();

  lv_init();
  lv_tick_set_cb(tickCb);
  lv_display_t* disp = lv_display_create(kW, kH);
  static uint16_t buf[kW * 40] __attribute__((aligned(4)));  // LVGL wants 4-byte alignment
  lv_display_set_buffers(disp, buf, nullptr, sizeof buf, LV_DISPLAY_RENDER_MODE_PARTIAL);
  lv_display_set_flush_cb(disp, flushCb);

  lv_indev_t* touch = lv_indev_create();
  lv_indev_set_type(touch, LV_INDEV_TYPE_POINTER);
  lv_indev_set_read_cb(touch, touchReadCb);
  lv_indev_set_display(touch, disp);

  // tapsight: a shadow copy of the screen (in PSRAM) and a host-driven pointer.
  Tapsight.begin(Serial, kW, kH, "waveshare-s3-1.69", "demo 0.1");
  Tapsight.useShadowBuffer();
  tapsight_lvgl_add_touch(disp);
  Tapsight.setButtons(1);  // button 0: the BOOT key, which resets the count
  pinMode(0, INPUT_PULLUP);

  buildUi();
  Serial.println("demo: ready");
}

static void checkBootKey() {
  static bool was = false;
  const bool down = digitalRead(0) == LOW || Tapsight.button(0);
  if (down && !was) {
    count = 0;
    lv_label_set_text(countLabel, "Tapped 0");
    Serial.println("demo: BOOT key, count reset");
  }
  was = down;
}

void loop() {
  static uint32_t lastLog = 0;
  if (millis() - lastLog > 5000) {
    lastLog = millis();
    Serial.printf("demo: alive, %u flushes\n", (unsigned)flushes);
  }
  lv_timer_handler();
  Tapsight.poll();
  checkBootKey();
  delay(5);
}

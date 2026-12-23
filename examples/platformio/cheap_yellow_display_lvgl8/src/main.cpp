// tapsight on the Cheap Yellow Display with LVGL 8.3: a Wi-Fi setup screen.
// LVGL draws straight to the ILI9341 through TFT_eSPI; tapsight reads rows
// back from the panel for screenshots, so the ESP32 needs no PSRAM.
//
//   tapsight tree --baud 921600                 what's on screen
//   tapsight tap-text Connect --baud 921600     tap by label
//   tapsight run flows/ --baud 921600           the flow in flows/
//
// SPDX-License-Identifier: MIT
#include <Arduino.h>
#include <SPI.h>
#include <TFT_eSPI.h>
#include <XPT2046_Touchscreen.h>
#include <lvgl.h>
#include <tapsight.h>
#include <tapsight_lvgl.h>

static constexpr int kW = 320, kH = 240;  // landscape

static TFT_eSPI tft;
static SPIClass touchSpi(VSPI);
static XPT2046_Touchscreen ts(33, 36);  // CS, IRQ

static lv_disp_draw_buf_t drawBuf;
static lv_color_t buf[kW * 20];
static lv_disp_drv_t dispDrv;
static lv_indev_drv_t touchDrv;

static lv_obj_t* ssid;
static lv_obj_t* pass;
static lv_obj_t* remember;
static lv_obj_t* status;
static lv_obj_t* kb;

static void flush(lv_disp_drv_t* drv, const lv_area_t* a, lv_color_t* px) {
  tapsight_lvgl_flush(drv, a, px);  // marks the frame done; pictures come from the panel
  const uint32_t w = a->x2 - a->x1 + 1, h = a->y2 - a->y1 + 1;
  tft.startWrite();
  tft.setAddrWindow(a->x1, a->y1, w, h);
  tft.pushColors((uint16_t*)&px->full, w * h, true);
  tft.endWrite();
  lv_disp_flush_ready(drv);
}

// tapsight reads the screen back from the panel, one row at a time.
static bool readRow(void*, int y, uint16_t* out, int w) {
  tft.readRect(0, y, w, 1, out);
  return true;
}

// The real touch glass. Rough calibration for the usual CYD; adjust for yours.
static void readTouch(lv_indev_drv_t*, lv_indev_data_t* d) {
  if (ts.tirqTouched() && ts.touched()) {
    TS_Point p = ts.getPoint();
    d->point.x = (lv_coord_t)constrain(map(p.x, 200, 3700, 0, kW - 1), 0, kW - 1);
    d->point.y = (lv_coord_t)constrain(map(p.y, 240, 3800, 0, kH - 1), 0, kH - 1);
    d->state = LV_INDEV_STATE_PR;
  } else {
    d->state = LV_INDEV_STATE_REL;
  }
}

static void showKeyboard(lv_event_t* e) {
  lv_keyboard_set_textarea(kb, lv_event_get_target(e));
  lv_obj_clear_flag(kb, LV_OBJ_FLAG_HIDDEN);
}

static void hideKeyboard(lv_event_t*) { lv_obj_add_flag(kb, LV_OBJ_FLAG_HIDDEN); }

static void toggleRemember(lv_event_t*) {
  if (lv_obj_has_state(remember, LV_STATE_CHECKED)) lv_obj_clear_state(remember, LV_STATE_CHECKED);
  else lv_obj_add_state(remember, LV_STATE_CHECKED);
}

static void onConnect(lv_event_t*) {
  const char* name = lv_textarea_get_text(ssid);
  if (!name[0]) {
    lv_label_set_text(status, "Type a Wi-Fi name first");
    return;
  }
  lv_label_set_text_fmt(status, "Saved: %s", name);
  Serial.printf("demo: saved Wi-Fi %s (remember %s)\n", name, lv_obj_has_state(remember, LV_STATE_CHECKED) ? "on" : "off");
}

static lv_obj_t* field(lv_obj_t* scr, const char* caption, int y, bool secret) {
  lv_obj_t* l = lv_label_create(scr);
  lv_label_set_text(l, caption);
  lv_obj_set_pos(l, 10, y);
  lv_obj_t* ta = lv_textarea_create(scr);
  lv_textarea_set_one_line(ta, true);
  lv_textarea_set_password_mode(ta, secret);
  lv_obj_set_size(ta, 300, 36);
  lv_obj_set_pos(ta, 10, y + 16);
  lv_obj_add_event_cb(ta, showKeyboard, LV_EVENT_FOCUSED, nullptr);
  lv_obj_add_event_cb(ta, hideKeyboard, LV_EVENT_DEFOCUSED, nullptr);
  lv_obj_add_event_cb(ta, hideKeyboard, LV_EVENT_READY, nullptr);  // Enter, typed or from tapsight
  return ta;
}

static void buildUi() {
  lv_obj_t* scr = lv_scr_act();
  lv_obj_clear_flag(scr, LV_OBJ_FLAG_SCROLLABLE);
  lv_obj_t* title = lv_label_create(scr);
  lv_obj_set_style_text_font(title, &lv_font_montserrat_20, 0);
  lv_label_set_text(title, "Wi-Fi setup");
  lv_obj_set_pos(title, 10, 4);

  ssid = field(scr, "Wi-Fi name", 30, false);
  pass = field(scr, "Password", 84, true);

  remember = lv_switch_create(scr);
  lv_obj_set_pos(remember, 10, 150);
  lv_obj_t* rl = lv_label_create(scr);
  lv_label_set_text(rl, "Remember");
  lv_obj_set_pos(rl, 70, 156);
  lv_obj_add_flag(rl, LV_OBJ_FLAG_CLICKABLE);  // tapping the words flips the switch too
  lv_obj_add_event_cb(rl, toggleRemember, LV_EVENT_CLICKED, nullptr);

  lv_obj_t* btn = lv_btn_create(scr);
  lv_obj_set_size(btn, 120, 40);
  lv_obj_set_pos(btn, 190, 146);
  lv_obj_add_event_cb(btn, onConnect, LV_EVENT_CLICKED, nullptr);
  lv_obj_t* bl = lv_label_create(btn);
  lv_label_set_text(bl, "Connect");
  lv_obj_center(bl);

  status = lv_label_create(scr);
  lv_label_set_text(status, "");
  lv_obj_set_pos(status, 10, 205);

  kb = lv_keyboard_create(scr);
  lv_obj_set_size(kb, kW, 100);
  lv_obj_align(kb, LV_ALIGN_BOTTOM_MID, 0, 0);
  lv_obj_add_event_cb(kb, hideKeyboard, LV_EVENT_READY, nullptr);
  lv_obj_add_event_cb(kb, hideKeyboard, LV_EVENT_CANCEL, nullptr);
  lv_obj_add_flag(kb, LV_OBJ_FLAG_HIDDEN);
}

void setup() {
  Serial.begin(921600);
  tft.begin();
  tft.setRotation(1);  // landscape, rotated by the panel itself
  touchSpi.begin(25, 39, 32, 33);  // CLK, MISO, MOSI, CS
  ts.begin(touchSpi);
  ts.setRotation(1);

  lv_init();
  lv_disp_draw_buf_init(&drawBuf, buf, nullptr, kW * 20);
  lv_disp_drv_init(&dispDrv);
  dispDrv.hor_res = kW;
  dispDrv.ver_res = kH;
  dispDrv.flush_cb = flush;
  dispDrv.draw_buf = &drawBuf;
  lv_disp_t* disp = lv_disp_drv_register(&dispDrv);
  lv_indev_drv_init(&touchDrv);
  touchDrv.type = LV_INDEV_TYPE_POINTER;
  touchDrv.read_cb = readTouch;
  lv_indev_drv_register(&touchDrv);

  Tapsight.begin(Serial, kW, kH, "cyd-lvgl8", "1.0.0");
  Tapsight.setRowReader(readRow);
  tapsight_lvgl_add_touch(disp);  // taps, the object list and typing from the laptop

  buildUi();
}

void loop() {
  static uint32_t last = millis();
  const uint32_t now = millis();
  lv_tick_inc(now - last);
  last = now;
  lv_timer_handler();
  Tapsight.poll();
  delay(2);
}

// tapsight helpers for LVGL 9. Include after lvgl.h.
//
//   static void my_flush(lv_display_t* d, const lv_area_t* a, uint8_t* px) {
//     tapsight_lvgl_flush(d, a, px);       // first, before any byte swap
//     ... send px to the panel ...
//     lv_display_flush_ready(d);
//   }
//   ...
//   Tapsight.begin(Serial, 240, 280, "my-board", "1.0.0");
//   Tapsight.useShadowBuffer();
//   tapsight_lvgl_add_touch(display);     // taps from the host
//
// The flush hook works with LV_COLOR_DEPTH 16, 24 and 32 (the last two are
// converted to RGB565 as they are copied). With display rotation, pass the
// rotated size to Tapsight.begin() (lv_display_get_horizontal_resolution and
// lv_display_get_vertical_resolution): screenshots and taps then use the
// coordinates you see on the screen.
//
// SPDX-License-Identifier: MIT
#pragma once

#include <lvgl.h>
#include <stdlib.h>

#if defined(ARDUINO)
#include "tapsight.h"
#else
#include "tapsight_idf.h"  // ESP-IDF without Arduino
#endif

#if LVGL_VERSION_MAJOR < 9
#error "tapsight_lvgl.h needs LVGL 9"
#endif

inline void tapsight_lvgl_flush(lv_display_t* disp, const lv_area_t* area, const uint8_t* px_map) {
#if LV_COLOR_DEPTH == 16
  Tapsight.area(area->x1, area->y1, area->x2, area->y2, (const uint16_t*)px_map);
#elif LV_COLOR_DEPTH == 24 || LV_COLOR_DEPTH == 32
#ifdef TAPSIGHT_ENABLE
  // Converted to RGB565 one row at a time; LVGL stores blue, green, red (and
  // alpha at 32 bits).
  const int bpp = LV_COLOR_DEPTH / 8;
  const int w = (int)(area->x2 - area->x1 + 1);
  static uint16_t* line = nullptr;
  static int cap = 0;
  if (w > cap) {
    free(line);
    line = (uint16_t*)malloc((size_t)w * 2);
    cap = line ? w : 0;
  }
  if (line) {
    for (int y = (int)area->y1; y <= (int)area->y2; y++) {
      const uint8_t* p = px_map + (size_t)(y - area->y1) * (size_t)w * bpp;
      for (int x = 0; x < w; x++, p += bpp) line[x] = tapsight::rgb565(p[2], p[1], p[0]);
      Tapsight.area(area->x1, y, area->x2, y, line);
    }
  }
#endif
#else
#error "tapsight_lvgl.h handles LV_COLOR_DEPTH 16, 24 and 32; for other depths give Tapsight.setRowReader() a reader from tapsight_pixels.h"
#endif
  if (disp && lv_display_flush_is_last(disp)) Tapsight.frameDone();
}

// LVGL turns pointer input from the panel's own orientation into the rotated
// one; this does the opposite, so the host's screen coordinates land right.
inline void tapsight_lvgl_unrotate(lv_display_t* disp, int* x, int* y) {
  if (!disp) return;
  const lv_display_rotation_t rot = lv_display_get_rotation(disp);
  const bool turned = rot == LV_DISPLAY_ROTATION_90 || rot == LV_DISPLAY_ROTATION_270;
  // the panel's own (unrotated) size
  const int pw = (int)(turned ? lv_display_get_vertical_resolution(disp) : lv_display_get_horizontal_resolution(disp));
  const int ph = (int)(turned ? lv_display_get_horizontal_resolution(disp) : lv_display_get_vertical_resolution(disp));
  const int lx = *x, ly = *y;
  switch (rot) {
    case LV_DISPLAY_ROTATION_90:
      *x = ly;
      *y = ph - 1 - lx;
      break;
    case LV_DISPLAY_ROTATION_180:
      *x = pw - 1 - lx;
      *y = ph - 1 - ly;
      break;
    case LV_DISPLAY_ROTATION_270:
      *x = pw - 1 - ly;
      *y = lx;
      break;
    default:
      break;
  }
}

inline void tapsight_lvgl_read_cb(lv_indev_t* indev, lv_indev_data_t* data) {
  int x = 0, y = 0;
  if (Tapsight.pointer(&x, &y)) {
    tapsight_lvgl_unrotate(lv_indev_get_display(indev), &x, &y);
    data->point.x = (int32_t)x;
    data->point.y = (int32_t)y;
    data->state = LV_INDEV_STATE_PRESSED;
  } else {
    data->state = LV_INDEV_STATE_RELEASED;
  }
}

// Adds a second pointer input that only the host drives, next to the real
// touch screen, and turns touch injection on. Returns the new input device.
inline lv_indev_t* tapsight_lvgl_add_touch(lv_display_t* disp) {
#ifdef TAPSIGHT_ENABLE
  lv_indev_t* indev = lv_indev_create();
  lv_indev_set_type(indev, LV_INDEV_TYPE_POINTER);
  lv_indev_set_read_cb(indev, tapsight_lvgl_read_cb);
  if (disp) lv_indev_set_display(indev, disp);
  Tapsight.enableTouch(true);
  return indev;
#else
  (void)disp;
  return nullptr;
#endif
}

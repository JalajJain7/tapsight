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
// The flush hook assumes LV_COLOR_DEPTH 16 and no rotation.
//
// SPDX-License-Identifier: MIT
#pragma once

#include <lvgl.h>

#include "tapsight.h"

#if LVGL_VERSION_MAJOR < 9
#error "tapsight_lvgl.h needs LVGL 9"
#endif

inline void tapsight_lvgl_flush(lv_display_t* disp, const lv_area_t* area, const uint8_t* px_map) {
  Tapsight.area(area->x1, area->y1, area->x2, area->y2, (const uint16_t*)px_map);
  if (disp && lv_display_flush_is_last(disp)) Tapsight.frameDone();
}

inline void tapsight_lvgl_read_cb(lv_indev_t* indev, lv_indev_data_t* data) {
  (void)indev;
  int x = 0, y = 0;
  if (Tapsight.pointer(&x, &y)) {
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

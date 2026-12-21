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
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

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

// ---- the objects on screen, for tapping by label ---------------------------

inline const char* tapsight_lvgl_kind(const lv_obj_t* o) {
  const lv_obj_class_t* c = lv_obj_get_class(o);
#if LV_USE_BUTTON
  if (c == &lv_button_class) return "button";
#endif
#if LV_USE_LABEL
  if (c == &lv_label_class) return "label";
#endif
#if LV_USE_SWITCH
  if (c == &lv_switch_class) return "switch";
#endif
#if LV_USE_CHECKBOX
  if (c == &lv_checkbox_class) return "checkbox";
#endif
#if LV_USE_SLIDER
  if (c == &lv_slider_class) return "slider";
#endif
#if LV_USE_BAR
  if (c == &lv_bar_class) return "bar";
#endif
#if LV_USE_ARC
  if (c == &lv_arc_class) return "arc";
#endif
#if LV_USE_TEXTAREA
  if (c == &lv_textarea_class) return "textarea";
#endif
#if LV_USE_DROPDOWN
  if (c == &lv_dropdown_class) return "dropdown";
#endif
#if LV_USE_ROLLER
  if (c == &lv_roller_class) return "roller";
#endif
#if LV_USE_IMAGE
  if (c == &lv_image_class) return "image";
#endif
  return lv_obj_get_parent(o) ? "object" : "screen";
}

// What the object shows as text. Buttons take the text of their first label.
inline const char* tapsight_lvgl_text(lv_obj_t* o, char* buf, size_t n) {
  const lv_obj_class_t* c = lv_obj_get_class(o);
  (void)buf;
  (void)n;
#if LV_USE_LABEL
  if (c == &lv_label_class) return lv_label_get_text(o);
#endif
#if LV_USE_CHECKBOX
  if (c == &lv_checkbox_class) return lv_checkbox_get_text(o);
#endif
#if LV_USE_TEXTAREA
  if (c == &lv_textarea_class) return lv_textarea_get_text(o);
#endif
#if LV_USE_DROPDOWN
  if (c == &lv_dropdown_class) {
    lv_dropdown_get_selected_str(o, buf, (uint32_t)n);
    return buf;
  }
#endif
#if LV_USE_ROLLER
  if (c == &lv_roller_class) {
    lv_roller_get_selected_str(o, buf, (uint32_t)n);
    return buf;
  }
#endif
#if LV_USE_SLIDER
  if (c == &lv_slider_class) {
    snprintf(buf, n, "%d", (int)lv_slider_get_value(o));
    return buf;
  }
#endif
#if LV_USE_BAR
  if (c == &lv_bar_class) {
    snprintf(buf, n, "%d", (int)lv_bar_get_value(o));
    return buf;
  }
#endif
#if LV_USE_ARC
  if (c == &lv_arc_class) {
    snprintf(buf, n, "%d", (int)lv_arc_get_value(o));
    return buf;
  }
#endif
#if LV_USE_BUTTON && LV_USE_LABEL
  if (c == &lv_button_class) {
    const uint32_t kids = lv_obj_get_child_count(o);
    for (uint32_t i = 0; i < kids; i++) {
      lv_obj_t* k = lv_obj_get_child(o, (int32_t)i);
      if (lv_obj_get_class(k) == &lv_label_class) return lv_label_get_text(k);
    }
  }
#endif
  return "";
}

inline bool tapsight_lvgl_walk(lv_obj_t* o, uint8_t depth, tapsight::UiSink& sink) {
  char buf[64];
  buf[0] = 0;
  tapsight::UiObject u;
  lv_area_t a;
  lv_obj_get_coords(o, &a);
  u.kind = tapsight_lvgl_kind(o);
  u.text = tapsight_lvgl_text(o, buf, sizeof buf);
  u.x = (int16_t)a.x1;
  u.y = (int16_t)a.y1;
  u.w = (uint16_t)(a.x2 - a.x1 + 1);
  u.h = (uint16_t)(a.y2 - a.y1 + 1);
  u.depth = depth;
  const bool hidden = lv_obj_has_flag(o, LV_OBJ_FLAG_HIDDEN);
  u.flags = (uint8_t)((hidden ? tapsight::kUiHidden : 0) |
                      (lv_obj_has_state(o, LV_STATE_CHECKED) ? tapsight::kUiChecked : 0) |
                      (lv_obj_has_state(o, LV_STATE_DISABLED) ? tapsight::kUiDisabled : 0) |
                      (lv_obj_has_flag(o, LV_OBJ_FLAG_CLICKABLE) ? tapsight::kUiClickable : 0) |
                      (lv_obj_has_state(o, LV_STATE_FOCUSED) ? tapsight::kUiFocused : 0));
  if (!sink.add(u)) return false;
  if (hidden || depth >= 31) return true;  // what a hidden object holds isn't on screen
  const uint32_t kids = lv_obj_get_child_count(o);
  for (uint32_t i = 0; i < kids; i++)
    if (!tapsight_lvgl_walk(lv_obj_get_child(o, (int32_t)i), (uint8_t)(depth + 1), sink)) return false;
  return true;
}

// Lists the active screen, then anything on the top layer (pop-ups).
inline void tapsight_lvgl_ui_walker(void* ctx, tapsight::UiSink& sink) {
  lv_display_t* disp = (lv_display_t*)ctx;
  if (!disp) disp = lv_display_get_default();
  if (!disp) return;
  lv_obj_t* scr = lv_display_get_screen_active(disp);
  if (scr && !tapsight_lvgl_walk(scr, 0, sink)) return;
  lv_obj_t* top = lv_display_get_layer_top(disp);
  if (top && lv_obj_get_child_count(top)) tapsight_lvgl_walk(top, 0, sink);
}

#ifdef TAPSIGHT_ENABLE
// ---- typing ------------------------------------------------------------------

// The object that has focus: a textarea the host tapped, or the focused
// object of the default group. The deepest focused object wins.
inline lv_obj_t* tapsight_lvgl_focused_in(lv_obj_t* o) {
  if (lv_obj_has_flag(o, LV_OBJ_FLAG_HIDDEN)) return nullptr;
  lv_obj_t* found = lv_obj_has_state(o, LV_STATE_FOCUSED) ? o : nullptr;
  const uint32_t kids = lv_obj_get_child_count(o);
  for (uint32_t i = 0; i < kids; i++) {
    lv_obj_t* f = tapsight_lvgl_focused_in(lv_obj_get_child(o, (int32_t)i));
    if (f) found = f;
  }
  return found;
}

inline lv_obj_t* tapsight_lvgl_key_target(lv_display_t* disp) {
  lv_obj_t* top = lv_display_get_layer_top(disp);
  lv_obj_t* f = top ? tapsight_lvgl_focused_in(top) : nullptr;
  if (!f) {
    lv_obj_t* scr = lv_display_get_screen_active(disp);
    f = scr ? tapsight_lvgl_focused_in(scr) : nullptr;
  }
  if (!f) {
    lv_group_t* g = lv_group_get_default();
    f = g ? lv_group_get_focused(g) : nullptr;
  }
  return f;
}

// A Unicode character as LVGL's encoded text uses it (UTF-8 bytes in memory order).
inline uint32_t tapsight_lvgl_encode(uint32_t c) {
#if LV_TXT_ENC == LV_TXT_ENC_UTF8
  if (c < 0x80) return c;
  uint8_t b[4] = {0, 0, 0, 0};
  if (c < 0x800) {
    b[0] = (uint8_t)(0xC0 | (c >> 6));
    b[1] = (uint8_t)(0x80 | (c & 0x3F));
  } else if (c < 0x10000) {
    b[0] = (uint8_t)(0xE0 | (c >> 12));
    b[1] = (uint8_t)(0x80 | ((c >> 6) & 0x3F));
    b[2] = (uint8_t)(0x80 | (c & 0x3F));
  } else {
    b[0] = (uint8_t)(0xF0 | (c >> 18));
    b[1] = (uint8_t)(0x80 | ((c >> 12) & 0x3F));
    b[2] = (uint8_t)(0x80 | ((c >> 6) & 0x3F));
    b[3] = (uint8_t)(0x80 | (c & 0x3F));
  }
  uint32_t v;
  memcpy(&v, b, 4);
  return v;
#else
  return c < 256 ? c : '?';
#endif
}

// Hands the host's text to the focused object as key events, the way a
// keyboard input device would.
inline void tapsight_lvgl_key_timer(lv_timer_t* t) {
  lv_display_t* disp = (lv_display_t*)lv_timer_get_user_data(t);
  if (!disp) disp = lv_display_get_default();
  while (disp && Tapsight.core().keyPending()) {
    lv_obj_t* target = tapsight_lvgl_key_target(disp);
    if (!target) {
      Tapsight.keyFailed();
      return;
    }
    uint32_t c;
    if (!Tapsight.key(&c)) return;
    lv_group_t* g = lv_obj_get_group(target);
    if (g && c == tapsight::kKeyNext) {
      lv_group_focus_next(g);
    } else if (g && c == tapsight::kKeyPrev) {
      lv_group_focus_prev(g);
    } else {
      uint32_t v = tapsight_lvgl_encode(c);
      lv_obj_send_event(target, LV_EVENT_KEY, &v);
    }
  }
}

inline void tapsight_lvgl_display_deleted(lv_event_t* e) {
  lv_timer_delete((lv_timer_t*)lv_event_get_user_data(e));
}
#endif

// Adds a second pointer input that only the host drives, next to the real
// touch screen, and turns touch injection on. It also lets the host list the
// objects on screen, so an agent can tap a button by its label, and types the
// host's text into the focused field. Returns the new input device.
inline lv_indev_t* tapsight_lvgl_add_touch(lv_display_t* disp) {
#ifdef TAPSIGHT_ENABLE
  lv_indev_t* indev = lv_indev_create();
  lv_indev_set_type(indev, LV_INDEV_TYPE_POINTER);
  lv_indev_set_read_cb(indev, tapsight_lvgl_read_cb);
  if (disp) lv_indev_set_display(indev, disp);
  Tapsight.enableTouch(true);
  Tapsight.setUiWalker(tapsight_lvgl_ui_walker, disp);
  lv_timer_t* keys = lv_timer_create(tapsight_lvgl_key_timer, 10, disp);
  if (disp) lv_display_add_event_cb(disp, tapsight_lvgl_display_deleted, LV_EVENT_DELETE, keys);
  Tapsight.enableText(true);
  return indev;
#else
  (void)disp;
  return nullptr;
#endif
}

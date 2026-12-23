// tapsight_lvgl.h against a real LVGL 9 or 8.3, on the computer: screenshots
// match what LVGL flushed, injected taps click buttons, the object list and
// typing work, with and without display rotation.
// SPDX-License-Identifier: MIT
#include <stdio.h>
#include <string.h>

#include <string>
#include <vector>

#include <lvgl.h>
#include <tapsight_lvgl.h>

using namespace tapsight;

static uint32_t gNow = 0;
uint32_t test_now_ms() { return gNow; }
#if LVGL_VERSION_MAJOR >= 9
static uint32_t tickCb() { return gNow; }
#endif

#if LVGL_VERSION_MAJOR >= 9
typedef lv_display_t Disp;
typedef uint8_t Px;
#define FLUSH_READY(d) lv_display_flush_ready(d)
#define BUTTON_CREATE lv_button_create
#define SCREEN_LOAD lv_screen_load
#else
typedef lv_disp_drv_t Disp;
typedef lv_color_t Px;
#define FLUSH_READY(d) lv_disp_flush_ready(d)
#define BUTTON_CREATE lv_btn_create
#define SCREEN_LOAD lv_scr_load
#endif

static int failures = 0;
#define CHECK(c)                                                        \
  do {                                                                  \
    if (!(c)) {                                                         \
      fprintf(stderr, "%s:%d: CHECK failed: %s\n", __FILE__, __LINE__, #c); \
      failures++;                                                       \
    }                                                                   \
  } while (0)

// What a panel would show: every flushed area, in logical coordinates.
static std::vector<uint16_t> gPanel;
static int gW = 0;

static void flushCb(Disp* d, const lv_area_t* a, Px* pxIn) {
  tapsight_lvgl_flush(d, a, pxIn);
  const uint8_t* px = (const uint8_t*)pxIn;
  const int w = a->x2 - a->x1 + 1;
  for (int y = a->y1; y <= a->y2; y++)
    for (int x = a->x1; x <= a->x2; x++) {
      const size_t i = (size_t)(y - a->y1) * w + (x - a->x1);
#if LV_COLOR_DEPTH == 16
      uint16_t c = ((const uint16_t*)px)[i];
#if LVGL_VERSION_MAJOR < 9 && LV_COLOR_16_SWAP
      c = (uint16_t)((c << 8) | (c >> 8));
#endif
      gPanel[(size_t)y * gW + x] = c;
#else
      const uint8_t* q = px + i * (LV_COLOR_DEPTH / 8);  // blue, green, red
      gPanel[(size_t)y * gW + x] = rgb565(q[2], q[1], q[0]);
#endif
    }
  FLUSH_READY(d);
}

static void run(uint32_t ms) {
  for (uint32_t t = 0; t < ms; t += 5) {
    gNow += 5;
#if LVGL_VERSION_MAJOR < 9
    lv_tick_inc(5);
#endif
    lv_timer_handler();
    Tapsight.poll();
  }
}

static std::vector<uint8_t> packet(uint8_t type, std::vector<uint8_t> p) {
  std::vector<uint8_t> b = {kSync0, kSync1, type, (uint8_t)p.size(), (uint8_t)(p.size() >> 8)};
  b.insert(b.end(), p.begin(), p.end());
  uint16_t c = crc16(&b[2], 3 + p.size());
  b.push_back((uint8_t)c);
  b.push_back((uint8_t)(c >> 8));
  return b;
}

struct Pkt {
  uint8_t type;
  std::vector<uint8_t> p;
};

// Packets the device sent since the last call (log text skipped).
static std::vector<Pkt> take(MemStream& s) {
  std::vector<Pkt> out;
  auto& b = s.fromDevice;
  size_t i = 0;
  while (i + 7 <= b.size()) {
    if (b[i] != kSync0 || b[i + 1] != kSync1) {
      i++;
      continue;
    }
    size_t len = b[i + 3] | (b[i + 4] << 8);
    if (i + 7 + len > b.size()) break;
    uint16_t crc = b[i + 5 + len] | (b[i + 6 + len] << 8);
    if (crc16(&b[i + 2], 3 + len) != crc) {
      i++;
      continue;
    }
    out.push_back({b[i + 2], std::vector<uint8_t>(b.begin() + i + 5, b.begin() + i + 5 + len)});
    i += 7 + len;
  }
  b.clear();
  return out;
}

static uint16_t g16(const std::vector<uint8_t>& p, size_t o) { return p[o] | (p[o + 1] << 8); }

static std::vector<uint16_t> screenshot(MemStream& s, int* w, int* h) {
  auto b = packet(kShot, {1, 0, 0});
  s.toDevice.insert(s.toDevice.end(), b.begin(), b.end());
  run(10);
  std::vector<uint16_t> img;
  for (auto& k : take(s)) {
    if (k.type == kShotBegin) {
      *w = g16(k.p, 2);
      *h = g16(k.p, 4);
      img.assign((size_t)*w * *h, 0xDEAD);
    } else if (k.type == kShotRows) {
      int y0 = g16(k.p, 2), rows = g16(k.p, 4);
      size_t o = 6;
      for (int y = y0; y < y0 + rows; y++) o += rleDecodeRow(&k.p[o], k.p.size() - o, &img[(size_t)y * *w], *w);
    }
  }
  return img;
}

static bool tap(MemStream& s, int x, int y) {
  std::vector<uint8_t> p = {2, 0, kTap, (uint8_t)x, (uint8_t)(x >> 8), (uint8_t)y, (uint8_t)(y >> 8), 0, 0, 0, 0, 0, 0};
  auto b = packet(kTouch, p);
  s.toDevice.insert(s.toDevice.end(), b.begin(), b.end());
  for (int i = 0; i < 200; i++) {
    run(5);
    for (auto& k : take(s))
      if (k.type == kAck) return k.p[2] == kOk;
  }
  return false;
}

struct Obj {
  int depth, flags, x, y, w, h;
  std::string kind, text;
};

// Asks for the object list the way the laptop does.
static std::vector<Obj> objects(MemStream& s, bool* ok) {
  auto b = packet(kUi, {3, 0});
  s.toDevice.insert(s.toDevice.end(), b.begin(), b.end());
  run(10);
  std::vector<Obj> out;
  *ok = false;
  for (auto& k : take(s)) {
    if (k.type == kAck) *ok = k.p[2] == kOk;
    if (k.type != kUiItems) continue;
    size_t o = 3;
    for (int i = 0; i < k.p[2]; i++) {
      Obj ob;
      ob.depth = k.p[o];
      ob.flags = k.p[o + 1];
      ob.x = (int16_t)g16(k.p, o + 2);
      ob.y = (int16_t)g16(k.p, o + 4);
      ob.w = g16(k.p, o + 6);
      ob.h = g16(k.p, o + 8);
      o += 10;
      ob.kind.assign((const char*)&k.p[o + 1], k.p[o]);
      o += 1 + k.p[o];
      ob.text.assign((const char*)&k.p[o + 1], k.p[o]);
      o += 1 + k.p[o];
      out.push_back(ob);
    }
  }
  return out;
}

static const Obj* findObj(const std::vector<Obj>& v, const char* kind, const char* text) {
  for (auto& o : v)
    if (o.kind == kind && o.text == text) return &o;
  return nullptr;
}

// Types text the way the laptop does; returns the ACK status (-1: none).
static int type(MemStream& s, const std::string& t) {
  std::vector<uint8_t> p = {4, 0};
  p.insert(p.end(), t.begin(), t.end());
  auto b = packet(kText, p);
  s.toDevice.insert(s.toDevice.end(), b.begin(), b.end());
  for (int i = 0; i < 200; i++) {
    run(5);
    for (auto& k : take(s))
      if (k.type == kAck) return k.p[2];
  }
  return -1;
}

static int clicks = 0, clicks2 = 0, ready = 0;
static void onReady(lv_event_t*) { ready++; }
static void onClick(lv_event_t*) { clicks++; }
static void onClick2(lv_event_t*) { clicks2++; }

static void scenario(int rot, int physW, int physH) {
  static bool lvInit = false;
  if (!lvInit) {
    lv_init();
#if LVGL_VERSION_MAJOR >= 9
    lv_tick_set_cb(tickCb);
#endif
    lvInit = true;
  }
  static uint32_t buf[320 * 40];  // room for 32-bit colour
#if LVGL_VERSION_MAJOR >= 9
  static const lv_display_rotation_t kRot[4] = {LV_DISPLAY_ROTATION_0, LV_DISPLAY_ROTATION_90, LV_DISPLAY_ROTATION_180,
                                                LV_DISPLAY_ROTATION_270};
  lv_display_t* disp = lv_display_create(physW, physH);
  lv_display_set_rotation(disp, kRot[rot]);
  const int W = lv_display_get_horizontal_resolution(disp), H = lv_display_get_vertical_resolution(disp);
  lv_display_set_buffers(disp, buf, nullptr, sizeof buf, LV_DISPLAY_RENDER_MODE_PARTIAL);
  lv_display_set_flush_cb(disp, flushCb);
#else
  // LVGL 8: the panel rotates itself (sw_rotate off), so flushed areas are
  // in the rotated coordinates, as tapsight_lvgl.h asks.
  static const lv_disp_rot_t kRot[4] = {LV_DISP_ROT_NONE, LV_DISP_ROT_90, LV_DISP_ROT_180, LV_DISP_ROT_270};
  static lv_disp_draw_buf_t drawBuf;
  static lv_disp_drv_t drv;
  lv_disp_draw_buf_init(&drawBuf, buf, nullptr, (uint32_t)(sizeof(buf) / sizeof(lv_color_t)));
  lv_disp_drv_init(&drv);
  drv.hor_res = (lv_coord_t)physW;
  drv.ver_res = (lv_coord_t)physH;
  drv.flush_cb = flushCb;
  drv.draw_buf = &drawBuf;
  drv.rotated = kRot[rot];
  drv.sw_rotate = 0;
  lv_disp_t* disp = lv_disp_drv_register(&drv);
  const int W = lv_disp_get_hor_res(disp), H = lv_disp_get_ver_res(disp);
#endif
  gW = W;
  gPanel.assign((size_t)W * H, 0);

  // tapsight keeps one instance, so restart it for each display.
  static MemStream* io = nullptr;
  io = new MemStream();
  Tapsight = TapsightClass();
  CHECK(Tapsight.begin(*io, W, H, "lvgl-test", "1"));
  CHECK(Tapsight.useShadowBuffer());
  tapsight_lvgl_add_touch(disp);

  lv_obj_t* scr = lv_obj_create(nullptr);
  SCREEN_LOAD(scr);
  lv_obj_t* btn = BUTTON_CREATE(scr);
  lv_obj_set_size(btn, 60, 40);
  lv_obj_set_pos(btn, 20, 30);  // top-left corner of the logical screen
  lv_obj_add_event_cb(btn, onClick, LV_EVENT_CLICKED, nullptr);
  lv_obj_t* btn2 = BUTTON_CREATE(scr);  // bottom-right corner
  lv_obj_set_size(btn2, 50, 30);
  lv_obj_set_pos(btn2, W - 70, H - 50);
  lv_obj_add_event_cb(btn2, onClick2, LV_EVENT_CLICKED, nullptr);
  lv_label_set_text(lv_label_create(btn), "Save");
  lv_label_set_text(lv_label_create(btn2), "Next");
  lv_obj_t* cb = lv_checkbox_create(scr);
  lv_checkbox_set_text(cb, "Wi-Fi");
  lv_obj_set_pos(cb, 20, H / 2 + 30);
  lv_obj_add_state(cb, LV_STATE_CHECKED);
  lv_obj_t* ta = lv_textarea_create(scr);
  lv_textarea_set_one_line(ta, true);
  lv_obj_set_size(ta, 100, 40);
  lv_obj_set_pos(ta, W - 110, 20);
  lv_obj_add_event_cb(ta, onReady, LV_EVENT_READY, nullptr);
  lv_obj_t* hid = lv_obj_create(scr);
  lv_obj_add_flag(hid, LV_OBJ_FLAG_HIDDEN);
  lv_label_set_text(lv_label_create(hid), "Inside hidden");
  run(600);  // let the checkbox's state animation finish
  take(*io);

  int w = 0, h = 0;
  auto img = screenshot(*io, &w, &h);
  CHECK(w == W && h == H);
  CHECK(img == gPanel);
  // the button's colour differs from the background around it
  CHECK(img[(size_t)50 * W + 50] != img[(size_t)(H - 5) * W + (W - 5)]);

  clicks = clicks2 = 0;
  CHECK(tap(*io, 50, 50));  // first button
  run(100);
  CHECK(clicks == 1 && clicks2 == 0);
  CHECK(tap(*io, W - 45, H - 35));  // second button
  run(100);
  CHECK(clicks == 1 && clicks2 == 1);
  CHECK(tap(*io, W / 2, H / 2));  // empty middle
  run(100);
  CHECK(clicks == 1 && clicks2 == 1);

  // the object list, in logical coordinates
  bool ok = false;
  auto objs = objects(*io, &ok);
  CHECK(ok);
  CHECK(!objs.empty() && objs[0].kind == "screen" && objs[0].w == W && objs[0].h == H);
  const Obj* save = findObj(objs, "button", "Save");
  CHECK(save && save->x == 20 && save->y == 30 && save->w == 60 && save->h == 40 && save->depth == 1);
  CHECK(save && (save->flags & kUiClickable));
  const Obj* next = findObj(objs, "button", "Next");
  CHECK(next && next->x == W - 70 && next->y == H - 50);
  CHECK(findObj(objs, "label", "Save") && findObj(objs, "label", "Save")->depth == 2);
  const Obj* wifi = findObj(objs, "checkbox", "Wi-Fi");
  CHECK(wifi && (wifi->flags & kUiChecked) && wifi->y == H / 2 + 30);
  CHECK(!findObj(objs, "label", "Inside hidden"));
  bool sawHidden = false;
  for (auto& o : objs) sawHidden |= (o.flags & kUiHidden) != 0;
  CHECK(sawHidden);
  // tapping where the list says "Next" clicks it
  if (next) CHECK(tap(*io, next->x + next->w / 2, next->y + next->h / 2));
  run(100);
  CHECK(clicks2 == 2);

  // typing: the textarea gets the text once tapped
  ready = 0;
  CHECK(tap(*io, W - 60, 40));
  run(50);
  CHECK(type(*io, "Wi\xc3\xa9\b-Fi \xe2\x82\xac") == kOk);  // e acute, Backspace, euro sign
  CHECK(strcmp(lv_textarea_get_text(ta), "Wi-Fi \xe2\x82\xac") == 0);
  CHECK(type(*io, "\b\b\n") == kOk);  // Backspace twice, Enter
  CHECK(strcmp(lv_textarea_get_text(ta), "Wi-Fi") == 0 && ready == 1);
  objs = objects(*io, &ok);
  const Obj* field = findObj(objs, "textarea", "Wi-Fi");
  CHECK(field && (field->flags & kUiFocused));
  printf("LVGL %d, %d-bit, rotation %d (%dx%d logical): clicks %d and %d\n", LVGL_VERSION_MAJOR, LV_COLOR_DEPTH, rot * 90, W, H,
         clicks, clicks2);
#if LVGL_VERSION_MAJOR >= 9
  lv_display_delete(disp);
#else
  lv_obj_del(scr);
  lv_disp_remove(disp);
#endif
}

int main() {
  for (int rot = 0; rot < 4; rot++) scenario(rot, 240, 280);
  if (failures) {
    fprintf(stderr, "%d check(s) failed\n", failures);
    return 1;
  }
  printf("lvgl tests passed\n");
  return 0;
}

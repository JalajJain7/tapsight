// Unit tests for the device core, run on the computer: make -C test/native test
// SPDX-License-Identifier: MIT
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <string>
#include <vector>

#include "tapsight_core.h"
#include "tapsight_pixels.h"

using namespace tapsight;

static int failures = 0;
#define CHECK(cond)                                                \
  do {                                                             \
    if (!(cond)) {                                                 \
      fprintf(stderr, "%s:%d: CHECK failed: %s\n", __FILE__, __LINE__, #cond); \
      failures++;                                                  \
    }                                                              \
  } while (0)

struct Capture : Port {
  std::vector<uint8_t> bytes;
  int writes = 0;
  void write(const uint8_t* d, size_t n) override {
    bytes.insert(bytes.end(), d, d + n);
    writes++;
  }
};

struct Packet {
  uint8_t type;
  std::vector<uint8_t> payload;
};

static std::vector<Packet> parse(const std::vector<uint8_t>& b) {
  std::vector<Packet> out;
  size_t i = 0;
  while (i + kHeaderSize + kTrailerSize <= b.size()) {
    if (b[i] != kSync0 || b[i + 1] != kSync1) {
      i++;
      continue;
    }
    size_t len = b[i + 3] | (b[i + 4] << 8);
    if (i + kHeaderSize + len + kTrailerSize > b.size()) break;
    uint16_t crc = b[i + kHeaderSize + len] | (b[i + kHeaderSize + len + 1] << 8);
    if (crc16(&b[i + 2], 3 + len) != crc) {
      i++;
      continue;
    }
    out.push_back({b[i + 2], std::vector<uint8_t>(b.begin() + i + kHeaderSize, b.begin() + i + kHeaderSize + len)});
    i += kHeaderSize + len + kTrailerSize;
  }
  return out;
}

static std::vector<uint8_t> packet(uint8_t type, std::vector<uint8_t> p) {
  std::vector<uint8_t> b = {kSync0, kSync1, type, (uint8_t)p.size(), (uint8_t)(p.size() >> 8)};
  b.insert(b.end(), p.begin(), p.end());
  uint16_t c = crc16(&b[2], 3 + p.size());
  b.push_back((uint8_t)c);
  b.push_back((uint8_t)(c >> 8));
  return b;
}

static uint16_t g16(const std::vector<uint8_t>& p, size_t o) { return p[o] | (p[o + 1] << 8); }

static void testCrc() { CHECK(crc16((const uint8_t*)"123456789", 9) == 0x29B1); }

static void roundTrip(const std::vector<uint16_t>& row) {
  const int w = (int)row.size();
  std::vector<uint8_t> enc(rleRowMax(w));
  size_t n = rleEncodeRow(row.data(), w, enc.data());
  CHECK(n <= rleRowMax(w));
  std::vector<uint16_t> dec(w, 0xDEAD);
  CHECK(rleDecodeRow(enc.data(), n, dec.data(), w) == n);
  CHECK(dec == row);
}

static void testRle() {
  roundTrip({0x1234});
  roundTrip({1, 2});
  roundTrip({7, 7});
  roundTrip(std::vector<uint16_t>(240, 0xF800));
  roundTrip(std::vector<uint16_t>(1000, 0x0001));  // runs longer than 129
  std::vector<uint16_t> inc(300);
  for (int i = 0; i < 300; i++) inc[i] = (uint16_t)i;  // literals longer than 128
  roundTrip(inc);
  srand(1);
  for (int t = 0; t < 2000; t++) {
    int w = 1 + rand() % 400;
    std::vector<uint16_t> r(w);
    for (int i = 0; i < w; i++) r[i] = (rand() % 4 == 0) ? (uint16_t)rand() : (i ? r[i - 1] : 5);
    roundTrip(r);
  }
  // A flat row is tiny.
  std::vector<uint16_t> flat(240, 0);
  uint8_t enc[rleRowMax(240)];
  CHECK(rleEncodeRow(flat.data(), 240, enc) == 6);  // 129 + 111 pixels: 2 runs of 3 bytes
  // Swapped input comes out little-endian.
  uint16_t sw[2] = {0x3412, 0x7856};
  uint8_t e2[8];
  size_t n = rleEncodeRow(sw, 2, e2, true);
  CHECK(n == 5 && e2[0] == 1 && e2[1] == 0x34 && e2[2] == 0x12 && e2[3] == 0x78 && e2[4] == 0x56);
  // Bad input is refused.
  uint16_t out[4];
  uint8_t bad[] = {0x05, 1, 2};
  CHECK(rleDecodeRow(bad, sizeof bad, out, 4) == 0);
}

struct Rig {
  Capture port;
  Core core;
  uint8_t scratch[kHeaderSize + kMaxPayload + kTrailerSize];
  std::vector<uint16_t> row, shadow;
  Rig(int w, int h) : row(w), shadow((size_t)w * h) { core.begin(&port, w, h, scratch, row.data()); }
  void send(uint8_t type, std::vector<uint8_t> p, uint32_t now = 0) {
    auto b = packet(type, p);
    core.feed(b.data(), b.size(), now);
  }
};

static void testHelloAndPing() {
  Rig r(240, 280);
  r.core.setInfoFiller(
      [](void*, DeviceInfo* i) {
        i->board = "test-board";
        i->firmware = "9.9";
        i->freeHeap = 1234;
      },
      nullptr);
  // Log text and a broken packet before the real one are skipped.
  const char* noise = "hello log line\n\xA5T\x01\x00\x00\x00\x00";
  r.core.feed((const uint8_t*)noise, strlen(noise) + 4, 0);
  r.send(kHello, {kProtocolVersion});
  auto ps = parse(r.port.bytes);
  CHECK(ps.size() == 1);
  if (ps.size() == 1) {
    auto& p = ps[0].payload;
    CHECK(ps[0].type == kInfo);
    CHECK(p[0] == kProtocolVersion && g16(p, 1) == 240 && g16(p, 3) == 280 && p[5] == 1);
    CHECK(p[6] == 0);  // no picture source, no touch yet
    CHECK(p[7] == 0xD2 && p[8] == 0x04);
    CHECK(p[15] == 3 && memcmp(&p[16], "9.9", 3) == 0);
    CHECK(p[19] == 10 && memcmp(&p[20], "test-board", 10) == 0);
  }
  r.port.bytes.clear();
  r.send(kPing, {1, 2, 3});
  ps = parse(r.port.bytes);
  CHECK(ps.size() == 1 && ps[0].type == kPong && ps[0].payload == std::vector<uint8_t>({1, 2, 3}));
}

static std::vector<uint16_t> decodeShot(const std::vector<Packet>& ps, int* w, int* h, uint8_t* status) {
  std::vector<uint16_t> img;
  uint8_t enc = 0;
  for (auto& p : ps) {
    if (p.type == kShotBegin) {
      *w = g16(p.payload, 2);
      *h = g16(p.payload, 4);
      enc = p.payload[6];
      img.assign((size_t)*w * *h, 0xDEAD);
    } else if (p.type == kShotRows) {
      int y0 = g16(p.payload, 2), rows = g16(p.payload, 4);
      size_t o = 6;
      for (int y = y0; y < y0 + rows; y++) {
        if (enc == kRle565) {
          size_t n = rleDecodeRow(&p.payload[o], p.payload.size() - o, &img[(size_t)y * *w], *w);
          CHECK(n > 0);
          o += n;
        } else {
          for (int x = 0; x < *w; x++, o += 2) img[(size_t)y * *w + x] = g16(p.payload, o);
        }
      }
      CHECK(o == p.payload.size());
    } else if (p.type == kShotEnd) {
      *status = p.payload[10];
    }
  }
  return img;
}

static void testShot() {
  const int W = 240, H = 280;
  Rig r(W, H);
  r.send(kShot, {7, 0, 0});
  auto ps = parse(r.port.bytes);
  CHECK(ps.size() == 1 && ps[0].type == kAck && ps[0].payload[2] == kUnsupported);

  r.core.setShadow(r.shadow.data());
  r.port.bytes.clear();
  r.send(kShot, {8, 0, 0});
  ps = parse(r.port.bytes);
  CHECK(ps.size() == 1 && ps[0].type == kAck && ps[0].payload[2] == kNoFrame);

  // Draw the screen in 40-row bands, like an LVGL partial buffer.
  std::vector<uint16_t> screen((size_t)W * H);
  for (int y = 0; y < H; y++)
    for (int x = 0; x < W; x++) screen[(size_t)y * W + x] = (uint16_t)(((x / 8) * 2654435761u) ^ (y / 5));
  for (int y = 0; y < H; y += 40) r.core.area(0, y, W - 1, y + 39, &screen[(size_t)y * W]);
  // A partly off-screen rectangle is clipped.
  std::vector<uint16_t> box(20 * 20, 0xFFFF);
  r.core.area(230, 270, 249, 289, box.data());
  for (int y = 270; y < H; y++)
    for (int x = 230; x < W; x++) screen[(size_t)y * W + x] = 0xFFFF;

  for (uint8_t flags : {0, 1}) {
    r.port.bytes.clear();
    r.port.writes = 0;
    r.send(kShot, {9, 0, flags});
    ps = parse(r.port.bytes);
    CHECK((int)ps.size() == r.port.writes);  // one write per packet
    int w = 0, h = 0;
    uint8_t status = 99;
    auto img = decodeShot(ps, &w, &h, &status);
    CHECK(w == W && h == H && status == kOk);
    CHECK(img == screen);
    for (auto& p : ps) CHECK(p.payload.size() <= kMaxPayload);
  }
}

static void testRowReader() {
  Rig r(10, 3);
  r.core.setRowReader(
      [](void*, int y, uint16_t* out, int w) {
        for (int x = 0; x < w; x++) out[x] = (uint16_t)(y * 100 + x);
        return true;
      },
      nullptr);
  r.send(kShot, {1, 0, 0});
  int w, h;
  uint8_t st = 9;
  auto img = decodeShot(parse(r.port.bytes), &w, &h, &st);
  CHECK(st == kOk && img[2 * 10 + 7] == 207);
}

// Drives the core like an app whose input device is read every 30 ms.
struct App {
  Rig& r;
  uint32_t now = 0;
  std::vector<std::pair<int, int>> downAt;  // positions seen while pressed
  int presses = 0, releases = 0;
  bool was = false;
  explicit App(Rig& rr) : r(rr) {}
  void run(uint32_t ms) {
    for (uint32_t t = 0; t < ms; t += 5) {
      now += 5;
      r.core.tick(now);
      if (now % 30 == 0) {
        int x, y;
        bool d = r.core.pointer(&x, &y);
        if (d) downAt.push_back({x, y});
        if (d && !was) presses++;
        if (!d && was) releases++;
        was = d;
      }
    }
  }
};

static std::vector<uint8_t> touchPayload(uint16_t id, uint8_t kind, int x1, int y1, int x2, int y2, uint16_t dur) {
  std::vector<uint8_t> p = {(uint8_t)id, (uint8_t)(id >> 8), kind};
  for (int v : {x1, y1, x2, y2}) {
    p.push_back((uint8_t)(int16_t)v);
    p.push_back((uint8_t)((int16_t)v >> 8));
  }
  p.push_back((uint8_t)dur);
  p.push_back((uint8_t)(dur >> 8));
  return p;
}

static void testTouch() {
  Rig r(240, 280);
  r.send(kTouch, touchPayload(1, kTap, 10, 10, 0, 0, 0));
  auto ps = parse(r.port.bytes);
  CHECK(ps.size() == 1 && ps[0].payload[2] == kUnsupported);

  r.core.setTouchEnabled(true);
  App app(r);
  r.port.bytes.clear();
  r.send(kTouch, touchPayload(2, kTap, 120, 200, 0, 0, 0), app.now);
  r.send(kTouch, touchPayload(3, kTap, 1, 1, 0, 0, 0), app.now);  // busy
  app.run(400);
  ps = parse(r.port.bytes);
  CHECK(ps.size() == 2);
  if (ps.size() == 2) {
    CHECK(g16(ps[0].payload, 0) == 3 && ps[0].payload[2] == kBusy);
    CHECK(g16(ps[1].payload, 0) == 2 && ps[1].payload[2] == kOk);
  }
  CHECK(app.presses == 1 && app.releases == 1);
  CHECK(!app.downAt.empty() && app.downAt[0] == std::make_pair(120, 200));

  // Swipe: moves from start to end and the app sees the end point.
  App sw(r);
  sw.now = 10000;
  r.port.bytes.clear();
  r.send(kTouch, touchPayload(4, kSwipe, 200, 140, 20, 140, 300), sw.now);
  sw.run(800);
  ps = parse(r.port.bytes);
  CHECK(ps.size() == 1 && ps[0].payload[2] == kOk);
  CHECK(sw.downAt.size() >= 5);
  CHECK(sw.downAt.front().first >= 180 && sw.downAt.back() == std::make_pair(20, 140));
  for (size_t i = 1; i < sw.downAt.size(); i++) CHECK(sw.downAt[i].first <= sw.downAt[i - 1].first);

  // Out-of-range points are clamped to the screen.
  App cl(r);
  cl.now = 20000;
  r.port.bytes.clear();
  r.send(kTouch, touchPayload(5, kLongPress, -50, 900, 0, 0, 100), cl.now);
  cl.run(400);
  CHECK(!cl.downAt.empty() && cl.downAt[0] == std::make_pair(0, 279));

  // Nobody reads the pointer: time out instead of hanging.
  r.port.bytes.clear();
  r.send(kTouch, touchPayload(6, kTap, 5, 5, 0, 0, 0), 30000);
  for (uint32_t t = 30000; t < 33000; t += 10) r.core.tick(t);
  ps = parse(r.port.bytes);
  CHECK(ps.size() == 1 && ps[0].payload[2] == kTimeout);
  CHECK(!r.core.touchActive());
}

static void testButtonsAndFps() {
  Rig r(10, 10);
  r.send(kButton, {1, 0, 0, 0, 0});
  auto ps = parse(r.port.bytes);
  CHECK(ps.size() == 1 && ps[0].payload[2] == kUnsupported);
  r.core.setButtons(2);
  r.port.bytes.clear();
  r.send(kButton, {2, 0, 5, 0, 0});  // no button 5
  r.send(kButton, {3, 0, 1, 100, 0}, 1000);
  CHECK(r.core.button(1) && !r.core.button(0));
  r.send(kButton, {4, 0, 0, 0, 0}, 1010);  // busy
  r.core.tick(1050);
  CHECK(r.core.button(1));
  r.core.tick(1101);
  CHECK(!r.core.button(1));
  r.core.tick(1140);
  ps = parse(r.port.bytes);
  CHECK(ps.size() == 3);
  if (ps.size() == 3) {
    CHECK(g16(ps[0].payload, 0) == 2 && ps[0].payload[2] == kBadRequest);
    CHECK(g16(ps[1].payload, 0) == 4 && ps[1].payload[2] == kBusy);
    CHECK(g16(ps[2].payload, 0) == 3 && ps[2].payload[2] == kOk);
  }
  for (uint32_t t = 0; t <= 2000; t += 40) r.core.frameDone(t);  // 25 fps
  CHECK(r.core.fpsX10() == 250);
  r.port.bytes.clear();
  r.send(kHello, {1});
  ps = parse(r.port.bytes);
  CHECK(ps.size() == 1);
  if (ps.size() == 1) {
    auto& p = ps[0].payload;
    CHECK(p[6] & kCapButtons);
    CHECK(p[p.size() - 7] == 2 && g16(p, p.size() - 6) == 250);
  }
}

static void testChangedRows() {
  const int W = 64, H = 50;
  Rig r(W, H);
  std::vector<uint32_t> hashes(H);
  r.core.setShadow(r.shadow.data());
  r.core.setRowHashes(hashes.data());
  std::vector<uint16_t> screen((size_t)W * H);
  for (size_t i = 0; i < screen.size(); i++) screen[i] = (uint16_t)(i * 7);
  r.core.area(0, 0, W - 1, H - 1, screen.data());

  auto shot = [&](uint16_t id, uint8_t flags, int base, std::vector<uint16_t>& img, int* sent, uint8_t* delta) {
    r.port.bytes.clear();
    std::vector<uint8_t> p = {(uint8_t)id, (uint8_t)(id >> 8), flags};
    if (base >= 0) {
      p.push_back((uint8_t)base);
      p.push_back((uint8_t)(base >> 8));
    }
    r.send(kShot, p);
    *sent = -1;
    for (auto& k : parse(r.port.bytes)) {
      if (k.type == kShotBegin) *delta = k.payload[7];
      if (k.type == kShotRows) {
        int y0 = g16(k.payload, 2), rows = g16(k.payload, 4);
        size_t o = 6;
        for (int y = y0; y < y0 + rows; y++) o += rleDecodeRow(&k.payload[o], k.payload.size() - o, &img[(size_t)y * W], W);
      }
      if (k.type == kShotEnd) *sent = g16(k.payload, 11);
    }
  };
  std::vector<uint16_t> img(screen.size(), 0);
  int sent;
  uint8_t delta = 9;
  shot(1, kShotChanged, 0, img, &sent, &delta);  // nothing to compare against yet
  CHECK(delta == 0 && sent == H && img == screen);
  shot(2, kShotChanged, 1, img, &sent, &delta);  // nothing changed
  CHECK(delta == 1 && sent == 0 && img == screen);
  for (int y = 10; y < 13; y++) screen[(size_t)y * W + 5] ^= 0xFFFF;  // three rows change
  screen[(size_t)40 * W] ^= 1;
  r.core.area(0, 0, W - 1, H - 1, screen.data());
  shot(3, kShotChanged, 2, img, &sent, &delta);
  CHECK(delta == 1 && sent == 4 && img == screen);
  // The host lost picture 3 and asks relative to 2: everything is sent again.
  std::vector<uint16_t> fresh(screen.size(), 0);
  shot(4, kShotChanged, 2, fresh, &sent, &delta);
  CHECK(delta == 0 && sent == H && fresh == screen);
  // No flag: always whole.
  shot(5, 0, 4, fresh, &sent, &delta);
  CHECK(delta == 0 && sent == H);
}

static void testPixels() {
  uint16_t row[16];
  // 24-bit, red first and blue first
  const uint8_t rgb[6] = {255, 0, 0, 0, 0, 255};
  Rgb888Buffer a{rgb, false};
  CHECK(readRgb888Row(&a, 0, row, 2) && row[0] == 0xF800 && row[1] == 0x001F);
  Rgb888Buffer a2{rgb, true};
  CHECK(readRgb888Row(&a2, 0, row, 2) && row[0] == 0x001F && row[1] == 0xF800);
  // 32-bit 0xAARRGGBB, second row through the stride
  const uint32_t x32[4] = {0, 0, 0xFF00FF00u, 0x00FFFFFFu};
  Xrgb8888Buffer b{x32, 2};
  CHECK(readXrgb8888Row(&b, 1, row, 2) && row[0] == 0x07E0 && row[1] == 0xFFFF);
  // grey
  const uint8_t g[2] = {0, 255};
  Gray8Buffer gb{g};
  CHECK(readGray8Row(&gb, 0, row, 2) && row[0] == 0 && row[1] == 0xFFFF);
  // 1-bit rows, 10 pixels wide = 2 bytes a row
  const uint8_t m[4] = {0x80, 0x40, 0x01, 0x00};  // row 0: pixels 0 and 9 (msb) ; row 1: pixel 7 (msb)
  MonoBuffer mm{m, MonoLayout::RowsMsbFirst, 0xFFFF, 0x0000};
  CHECK(readMonoRow(&mm, 0, row, 10) && row[0] == 0xFFFF && row[1] == 0 && row[9] == 0xFFFF);
  CHECK(readMonoRow(&mm, 1, row, 10) && row[7] == 0xFFFF && row[0] == 0);
  MonoBuffer ml{m, MonoLayout::RowsLsbFirst, 0x1234, 0x0001};
  CHECK(readMonoRow(&ml, 0, row, 10) && row[7] == 0x1234 && row[0] == 0x0001 && row[14 - 8] == 0x0001);
  // SSD1306 pages: 4 wide, 16 tall; pixel (2, 0) and (1, 9)
  uint8_t pages[8] = {0};
  pages[2] |= 1;            // page 0, column 2, bit 0 = row 0
  pages[4 + 1] |= 1 << 1;   // page 1, column 1, bit 1 = row 9
  MonoBuffer mp{pages, MonoLayout::VerticalPages};
  CHECK(readMonoRow(&mp, 0, row, 4) && row[2] == 0xFFFF && row[1] == 0);
  CHECK(readMonoRow(&mp, 9, row, 4) && row[1] == 0xFFFF && row[2] == 0);
  CHECK(readMonoRow(&mp, 8, row, 4) && row[1] == 0);
  MonoBuffer none;
  CHECK(!readMonoRow(&none, 0, row, 4));
}

static int gUiCount = 300;
static void walkUi(void*, UiSink& sink) {
  UiObject screen;
  screen.kind = "screen";
  screen.w = 240;
  screen.h = 280;
  if (!sink.add(screen)) return;
  for (int i = 0; i < gUiCount; i++) {
    UiObject b;
    b.kind = "button";
    b.text = i == 0 ? "Tap me \xc3\xa9" : "item";
    b.x = (int16_t)(i - 5);
    b.y = (int16_t)i;
    b.w = 60;
    b.h = 40;
    b.depth = 1;
    b.flags = kUiClickable | (i == 1 ? kUiChecked : 0);
    if (!sink.add(b)) return;
  }
}

static void testUi() {
  Rig r(240, 280);
  r.send(kUi, {7, 0});
  auto ps = parse(r.port.bytes);
  CHECK(ps.size() == 1 && ps[0].type == kAck && ps[0].payload[2] == kUnsupported);
  r.port.bytes.clear();
  r.core.setUiWalker(walkUi, nullptr);
  r.send(kHello, {1});
  ps = parse(r.port.bytes);
  CHECK(ps.size() == 1 && (ps[0].payload[6] & kCapUi));
  r.port.bytes.clear();
  r.send(kUi, {8, 0});
  ps = parse(r.port.bytes);
  CHECK(ps.size() >= 3);  // 301 objects need two packets, then the ACK
  int objects = 0;
  bool sawFirst = false;
  for (size_t i = 0; i + 1 < ps.size(); i++) {
    CHECK(ps[i].type == kUiItems && g16(ps[i].payload, 0) == 8);
    const auto& p = ps[i].payload;
    size_t o = 3;
    for (int k = 0; k < p[2]; k++) {
      const uint8_t depth = p[o], flags = p[o + 1];
      const int16_t x = (int16_t)g16(p, o + 2);
      const size_t kl = p[o + 10];
      std::string kind(p.begin() + o + 11, p.begin() + o + 11 + kl);
      const size_t tl = p[o + 11 + kl];
      std::string text(p.begin() + o + 12 + kl, p.begin() + o + 12 + kl + tl);
      if (objects == 0) CHECK(kind == "screen" && depth == 0 && g16(p, o + 6) == 240);
      if (objects == 1) {
        sawFirst = true;
        CHECK(kind == "button" && text == "Tap me \xc3\xa9" && x == -5 && (flags & kUiClickable) && !(flags & kUiChecked));
      }
      if (objects == 2) CHECK(flags & kUiChecked);
      o += 12 + kl + tl;
      objects++;
    }
    CHECK(o == p.size());
  }
  CHECK(sawFirst && objects == 301);
  CHECK(ps.back().type == kAck && g16(ps.back().payload, 0) == 8 && ps.back().payload[2] == kOk);
  // capped at kUiMaxObjects
  gUiCount = 5000;
  r.port.bytes.clear();
  r.send(kUi, {9, 0});
  ps = parse(r.port.bytes);
  int total = 0;
  for (auto& k : ps)
    if (k.type == kUiItems) total += k.payload[2];
  CHECK(total == kUiMaxObjects);
}

static std::vector<uint8_t> le16s(std::initializer_list<int> v) {
  std::vector<uint8_t> out;
  for (int x : v) {
    out.push_back((uint8_t)x);
    out.push_back((uint8_t)(x >> 8));
  }
  return out;
}

static void testRegion() {
  const int W = 100, H = 60;
  Rig r(W, H);
  std::vector<uint32_t> hashes(H);
  r.core.setShadow(r.shadow.data());
  r.core.setRowHashes(hashes.data());
  std::vector<uint16_t> screen((size_t)W * H);
  for (size_t i = 0; i < screen.size(); i++) screen[i] = (uint16_t)(i * 13 + (i / W));
  r.core.area(0, 0, W - 1, H - 1, screen.data());
  // a whole picture first, so "changed rows only" is armed
  r.send(kShot, {1, 0, 0, 0, 0});
  r.port.bytes.clear();
  for (uint8_t raw : {0, 1}) {
    // id 2, flags, base 1, then x 10, y 5, w 30, h 20
    std::vector<uint8_t> p = {2, 0, (uint8_t)(raw | kShotChanged), 1, 0};
    auto rect = le16s({10, 5, 30, 20});
    p.insert(p.end(), rect.begin(), rect.end());
    r.port.bytes.clear();
    r.send(kShot, p);
    auto ps = parse(r.port.bytes);
    int w = 0, h = 0;
    uint8_t status = 9;
    auto img = decodeShot(ps, &w, &h, &status);
    CHECK(w == 30 && h == 20 && status == kOk);
    CHECK(ps[0].payload.size() == 12 && g16(ps[0].payload, 8) == 10 && g16(ps[0].payload, 10) == 5);
    CHECK(ps[0].payload[7] == 0);  // parts always come whole
    bool same = true;
    for (int y = 0; y < 20; y++)
      for (int x = 0; x < 30; x++) same &= img[(size_t)y * 30 + x] == screen[(size_t)(y + 5) * W + x + 10];
    CHECK(same);
  }
  // clipped at the edge
  {
    std::vector<uint8_t> p = {3, 0, 0, 0, 0};
    auto rect = le16s({90, 50, 40, 40});
    p.insert(p.end(), rect.begin(), rect.end());
    r.port.bytes.clear();
    r.send(kShot, p);
    int w = 0, h = 0;
    uint8_t status = 9;
    decodeShot(parse(r.port.bytes), &w, &h, &status);
    CHECK(w == 10 && h == 10 && status == kOk);
  }
  // nothing left after clipping: bad request
  {
    std::vector<uint8_t> p = {4, 0, 0, 0, 0};
    auto rect = le16s({200, 0, 10, 10});
    p.insert(p.end(), rect.begin(), rect.end());
    r.port.bytes.clear();
    r.send(kShot, p);
    auto ps = parse(r.port.bytes);
    CHECK(ps.size() == 1 && ps[0].type == kAck && ps[0].payload[2] == kBadRequest);
  }
  // the parts left "changed rows only" alone: a whole shot against picture 1 sends nothing
  r.port.bytes.clear();
  r.send(kShot, {5, 0, kShotChanged, 1, 0});
  for (auto& k : parse(r.port.bytes)) {
    if (k.type == kShotBegin) CHECK(k.payload[7] == 1);
    if (k.type == kShotEnd) CHECK(g16(k.payload, 11) == 0);
  }
}

static void testText() {
  Rig r(240, 280);
  auto text = [&](uint16_t id, const std::string& t, uint32_t now = 0) {
    std::vector<uint8_t> p = {(uint8_t)id, (uint8_t)(id >> 8)};
    p.insert(p.end(), t.begin(), t.end());
    r.port.bytes.clear();
    r.send(kText, p, now);
  };
  auto ack = [&](uint16_t id) -> int {
    for (auto& k : parse(r.port.bytes))
      if (k.type == kAck && g16(k.payload, 0) == id) return k.payload[2];
    return -1;
  };
  text(1, "hi");
  CHECK(ack(1) == kUnsupported);
  r.core.setTextEnabled(true);
  r.port.bytes.clear();
  r.send(kHello, {1});
  CHECK(parse(r.port.bytes)[0].payload[6] & kCapText);

  text(2, "h\xc3\xa9\xe2\x82\xac\n");  // h, e acute, euro sign, Enter
  CHECK(ack(2) == -1 && r.core.keyPending());
  text(3, "x");
  CHECK(ack(3) == kBusy);
  std::vector<uint32_t> got;
  uint32_t c;
  while (r.core.key(&c)) got.push_back(c);
  CHECK((got == std::vector<uint32_t>{'h', 0xE9, 0x20AC, kKeyEnter}));
  r.port.bytes.clear();
  r.core.tick(10);
  CHECK(ack(2) == kOk && !r.core.keyPending());

  text(4, "\xc3");  // cut UTF-8
  CHECK(ack(4) == kBadRequest);
  text(5, "");
  CHECK(ack(5) == kOk);

  // nobody reads: timeout after 2 s
  text(6, "ab", 1000);
  r.core.key(&c);
  r.core.tick(1500);
  r.port.bytes.clear();
  r.core.tick(3000);
  CHECK(ack(6) == -1);  // one key was read at 1500, so still waiting
  r.core.tick(3600);
  CHECK(ack(6) == kTimeout && !r.core.keyPending());

  // the app has nowhere to put it
  text(7, "ab", 4000);
  r.port.bytes.clear();
  r.core.keyFailed();
  CHECK(ack(7) == kNoTarget);
  CHECK(!r.core.key(&c));
}

int main() {
  testText();
  testRegion();
  testUi();
  testPixels();
  testChangedRows();
  testButtonsAndFps();
  testCrc();
  testRle();
  testHelloAndPing();
  testShot();
  testRowReader();
  testTouch();
  if (failures) {
    fprintf(stderr, "%d check(s) failed\n", failures);
    return 1;
  }
  printf("core tests passed\n");
  return 0;
}

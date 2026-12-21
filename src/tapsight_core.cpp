// SPDX-License-Identifier: MIT
#include "tapsight_core.h"

#include <string.h>

namespace tapsight {

namespace {

inline void put16(uint8_t* p, uint16_t v) {
  p[0] = (uint8_t)v;
  p[1] = (uint8_t)(v >> 8);
}
inline void put32(uint8_t* p, uint32_t v) {
  p[0] = (uint8_t)v;
  p[1] = (uint8_t)(v >> 8);
  p[2] = (uint8_t)(v >> 16);
  p[3] = (uint8_t)(v >> 24);
}
inline uint16_t get16(const uint8_t* p) { return (uint16_t)(p[0] | (p[1] << 8)); }
inline uint16_t swap16(uint16_t v) { return (uint16_t)((v << 8) | (v >> 8)); }

inline int clampi(int v, int lo, int hi) { return v < lo ? lo : (v > hi ? hi : v); }

constexpr uint16_t kTapMs = 80;
constexpr uint16_t kLongPressMs = 800;
constexpr uint16_t kSwipeMs = 250;
constexpr uint16_t kButtonMs = 120;
constexpr uint32_t kReadTimeoutMs = 2000;  // pointer never read: give up
constexpr uint32_t kMinReadsDown = 2;

}  // namespace

uint16_t crc16(const uint8_t* data, size_t n, uint16_t crc) {
  for (size_t i = 0; i < n; i++) {
    crc ^= (uint16_t)data[i] << 8;
    for (int b = 0; b < 8; b++) crc = (crc & 0x8000) ? (uint16_t)((crc << 1) ^ 0x1021) : (uint16_t)(crc << 1);
  }
  return crc;
}

size_t rleEncodeRow(const uint16_t* px, int w, uint8_t* out, bool swap) {
  size_t o = 0;
  int i = 0;
  while (i < w) {
    uint16_t c = swap ? swap16(px[i]) : px[i];
    // length of the run starting at i
    int run = 1;
    while (i + run < w && run < 129) {
      uint16_t n = swap ? swap16(px[i + run]) : px[i + run];
      if (n != c) break;
      run++;
    }
    if (run >= 2) {
      out[o++] = (uint8_t)(0x80 + run - 2);
      put16(out + o, c);
      o += 2;
      i += run;
      continue;
    }
    // literal: gather pixels until a run of 2 starts or 128 are taken
    size_t hdr = o++;
    int count = 0;
    while (i < w && count < 128) {
      uint16_t a = swap ? swap16(px[i]) : px[i];
      if (i + 1 < w) {
        uint16_t b = swap ? swap16(px[i + 1]) : px[i + 1];
        if (a == b) break;
      }
      put16(out + o, a);
      o += 2;
      i++;
      count++;
    }
    out[hdr] = (uint8_t)(count - 1);
  }
  return o;
}

size_t rleDecodeRow(const uint8_t* in, size_t n, uint16_t* px, int w) {
  size_t i = 0;
  int x = 0;
  while (x < w) {
    if (i >= n) return 0;
    uint8_t h = in[i++];
    if (h < 0x80) {
      int count = h + 1;
      if (x + count > w || i + (size_t)count * 2 > n) return 0;
      for (int k = 0; k < count; k++, i += 2) px[x++] = get16(in + i);
    } else {
      int count = h - 0x80 + 2;
      if (x + count > w || i + 2 > n) return 0;
      uint16_t c = get16(in + i);
      i += 2;
      for (int k = 0; k < count; k++) px[x++] = c;
    }
  }
  return i;
}

// ---- Core -------------------------------------------------------------------

void Core::begin(Port* port, int w, int h, uint8_t* scratch, uint16_t* rowbuf) {
  port_ = port;
  w_ = w;
  h_ = h;
  scratch_ = scratch;
  row_ = rowbuf;
  inLen_ = 0;
  script_ = Script();
  text_ = TextScript();
}

void Core::setRowReader(RowReader fn, void* ctx) {
  reader_ = fn;
  readerCtx_ = ctx;
  hashesValid_ = false;
}

void Core::setRowHashes(uint32_t* buf) {
  hashes_ = buf;
  hashesValid_ = false;
}

void Core::setShadow(uint16_t* buf) {
  shadow_ = buf;
  shadowFilled_ = false;
  hashesValid_ = false;
}

void Core::area(int x1, int y1, int x2, int y2, const uint16_t* px) {
  if (!shadow_ || !px) return;
  const int srcW = x2 - x1 + 1;
  if (srcW <= 0 || y2 < y1) return;
  const int cx1 = clampi(x1, 0, w_ - 1), cx2 = clampi(x2, 0, w_ - 1);
  const int cy1 = clampi(y1, 0, h_ - 1), cy2 = clampi(y2, 0, h_ - 1);
  if (cx1 > x2 || cx2 < x1 || cy1 > y2 || cy2 < y1) return;
  const size_t bytes = (size_t)(cx2 - cx1 + 1) * 2;
  for (int y = cy1; y <= cy2; y++) {
    const uint16_t* src = px + (size_t)(y - y1) * srcW + (cx1 - x1);
    memcpy(shadow_ + (size_t)y * w_ + cx1, src, bytes);
  }
  shadowFilled_ = true;
  areas_++;
}

void Core::sendPacket(uint8_t type, const uint8_t* payload, size_t n) {
  if (!port_ || n > kMaxPayload) return;
  uint8_t* p = scratch_;
  if (n && payload != p + kHeaderSize) memcpy(p + kHeaderSize, payload, n);
  p[0] = kSync0;
  p[1] = kSync1;
  p[2] = type;
  put16(p + 3, (uint16_t)n);
  put16(p + kHeaderSize + n, crc16(p + 2, 3 + n));
  port_->write(p, kHeaderSize + n + kTrailerSize);
}

void Core::sendAck(uint16_t id, uint8_t status) {
  uint8_t p[3];
  put16(p, id);
  p[2] = status;
  sendPacket(kAck, p, sizeof p);
}

void Core::sendInfo() {
  DeviceInfo info;
  if (infoFn_) infoFn_(infoCtx_, &info);
  const char* fw = info.firmware ? info.firmware : "";
  const char* board = info.board ? info.board : "";
  size_t fl = strlen(fw), bl = strlen(board);
  if (fl > 64) fl = 64;
  if (bl > 64) bl = 64;
  uint8_t p[16 + 2 + 64 + 64 + 7];
  size_t o = 0;
  p[o++] = kProtocolVersion;
  put16(p + o, (uint16_t)w_);
  o += 2;
  put16(p + o, (uint16_t)h_);
  o += 2;
  p[o++] = 1;  // pixel format: RGB565
  p[o++] = (uint8_t)(((reader_ || shadow_) ? kCapShot : 0) | (touchOn_ ? kCapTouch : 0) | (buttons_ ? kCapButtons : 0) | (uiFn_ ? kCapUi : 0) | (textOn_ ? kCapText : 0));
  put32(p + o, info.freeHeap);
  o += 4;
  put32(p + o, info.freePsram);
  o += 4;
  p[o++] = (uint8_t)fl;
  memcpy(p + o, fw, fl);
  o += fl;
  p[o++] = (uint8_t)bl;
  memcpy(p + o, board, bl);
  o += bl;
  // added fields; older hosts stop reading before them
  p[o++] = buttons_;
  put16(p + o, fpsX10_);
  o += 2;
  put32(p + o, areas_);
  o += 4;
  sendPacket(kInfo, p, o);
}

bool Core::readRow(int y, uint16_t* out) {
  if (reader_) return reader_(readerCtx_, y, out, w_);
  if (shadow_ && shadowFilled_) {
    memcpy(out, shadow_ + (size_t)y * w_, (size_t)w_ * 2);
    return true;
  }
  return false;
}

uint32_t Core::rowHash(const uint16_t* px, int w) {
  // FNV-1a over the row's bytes
  uint32_t h = 2166136261u;
  const uint8_t* b = (const uint8_t*)px;
  for (size_t i = 0; i < (size_t)w * 2; i++) {
    h ^= b[i];
    h *= 16777619u;
  }
  return h;
}

void Core::sendShot(uint16_t id, uint8_t flags, uint16_t base, bool hasBase, int rx, int ry, int rw, int rh) {
  if (!reader_ && !(shadow_ && shadowFilled_)) {
    sendAck(id, shadow_ ? kNoFrame : kUnsupported);
    return;
  }
  // A part of the screen: clip it; the whole screen when none was asked for.
  const bool part = rw > 0 && rh > 0;
  int x0 = 0, top = 0, pw = w_, ph = h_;
  if (part) {
    const int x1 = clampi(rx, 0, w_), y1 = clampi(ry, 0, h_);
    const int x2 = clampi(rx + rw, 0, w_), y2 = clampi(ry + rh, 0, h_);
    if (x2 <= x1 || y2 <= y1) {
      sendAck(id, kBadRequest);
      return;
    }
    x0 = x1, top = y1, pw = x2 - x1, ph = y2 - y1;
  }
  const uint32_t t0 = micros_ ? micros_() : 0;
  const bool raw = flags & kShotRaw;
  // Only changed rows when the host still holds the picture we sent last.
  // Parts of the screen are always sent whole and leave that bookkeeping alone.
  const bool delta = !part && (flags & kShotChanged) && hasBase && hashes_ && hashesValid_ && base == lastShotId_;
  const uint8_t enc = raw ? kRaw565 : kRle565;
  {
    uint8_t p[12];
    put16(p, id);
    put16(p + 2, (uint16_t)pw);
    put16(p + 4, (uint16_t)ph);
    p[6] = enc;
    p[7] = delta ? 1 : 0;
    put16(p + 8, (uint16_t)x0);
    put16(p + 10, (uint16_t)top);
    sendPacket(kShotBegin, p, sizeof p);
  }
  if (!part) hashesValid_ = false;  // until this picture has gone out whole
  uint8_t* payload = scratch_ + kHeaderSize;
  const size_t rowMax = raw ? (size_t)pw * 2 : rleRowMax(pw);
  size_t used = 6;
  int y0 = 0, rows = 0, sent = 0;
  uint32_t total = 0;
  bool ok = true;
  auto flush = [&]() {
    if (!rows) return;
    put16(payload, id);
    put16(payload + 2, (uint16_t)y0);
    put16(payload + 4, (uint16_t)rows);
    sendPacket(kShotRows, payload, used);
    total += (uint32_t)(used - 6);
    used = 6;
    rows = 0;
  };
  for (int y = top; y < top + ph; y++) {
    if (!readRow(y, row_)) {
      ok = false;
      break;
    }
    if (hashes_ && !part) {
      const uint32_t hv = rowHash(row_, w_);
      const bool same = hashes_[y] == hv;
      hashes_[y] = hv;
      if (delta && same) {
        flush();  // a run of rows ends here
        continue;
      }
    }
    if (used + rowMax > kMaxPayload) flush();
    if (!rows) y0 = y - top;
    const uint16_t* src = row_ + x0;
    if (raw) {
      for (int x = 0; x < pw; x++) {
        uint16_t c = swap_ ? (uint16_t)((src[x] << 8) | (src[x] >> 8)) : src[x];
        put16(payload + used + (size_t)x * 2, c);
      }
      used += (size_t)pw * 2;
    } else {
      used += rleEncodeRow(src, pw, payload + used, swap_);
    }
    rows++;
    sent++;
  }
  if (ok) flush();
  if (ok && hashes_ && !part) {
    hashesValid_ = true;
    lastShotId_ = id;
  }
  uint8_t p[13];
  put16(p, id);
  put32(p + 2, micros_ ? micros_() - t0 : 0);
  put32(p + 6, total);
  p[10] = ok ? kOk : kNoFrame;
  put16(p + 11, (uint16_t)sent);
  sendPacket(kShotEnd, p, sizeof p);
}

namespace {
// Packs objects into kUiItems packets: u16 id, u8 count, then per object
// u8 depth, u8 flags, i16 x, i16 y, u16 w, u16 h, u8 n + kind, u8 n + text.
class PacketSink : public UiSink {
 public:
  PacketSink(Core* core, uint8_t* payload, uint16_t id) : core_(core), p_(payload), id_(id) {}
  bool add(const UiObject& o) override {
    if (total_ >= kUiMaxObjects) return false;
    const char* kind = o.kind ? o.kind : "";
    const char* text = o.text ? o.text : "";
    size_t kl = strlen(kind), tl = strlen(text);
    if (kl > 24) kl = 24;
    if (tl > kUiTextMax) {
      tl = kUiTextMax;
      while (tl && ((uint8_t)text[tl] & 0xC0) == 0x80) tl--;  // don't cut a UTF-8 character
    }
    const size_t need = 12 + kl + tl;
    if (used_ + need > kMaxPayload || count_ == 255) flush();
    uint8_t* q = p_ + used_;
    q[0] = o.depth;
    q[1] = o.flags;
    q[2] = (uint8_t)o.x;
    q[3] = (uint8_t)((uint16_t)o.x >> 8);
    q[4] = (uint8_t)o.y;
    q[5] = (uint8_t)((uint16_t)o.y >> 8);
    q[6] = (uint8_t)o.w;
    q[7] = (uint8_t)(o.w >> 8);
    q[8] = (uint8_t)o.h;
    q[9] = (uint8_t)(o.h >> 8);
    q[10] = (uint8_t)kl;
    memcpy(q + 11, kind, kl);
    q[11 + kl] = (uint8_t)tl;
    memcpy(q + 12 + kl, text, tl);
    used_ += need;
    count_++;
    total_++;
    return total_ < kUiMaxObjects;
  }
  void flush() {
    if (!count_) return;
    p_[0] = (uint8_t)id_;
    p_[1] = (uint8_t)(id_ >> 8);
    p_[2] = count_;
    core_->sendPacket(kUiItems, p_, used_);
    used_ = 3;
    count_ = 0;
  }

 private:
  Core* core_;
  uint8_t* p_;
  uint16_t id_;
  size_t used_ = 3;
  uint8_t count_ = 0;
  uint16_t total_ = 0;
};
}  // namespace

void Core::sendUi(uint16_t id) {
  if (!uiFn_) {
    sendAck(id, kUnsupported);
    return;
  }
  // The walk writes straight into the packet buffer; packets go out as it fills.
  PacketSink sink(this, scratch_ + kHeaderSize, id);
  uiFn_(uiCtx_, sink);
  sink.flush();
  sendAck(id, kOk);
}

void Core::handle(uint8_t type, const uint8_t* p, size_t n, uint32_t nowMs) {
  switch (type) {
    case kHello:
      sendInfo();
      break;
    case kPing:
      sendPacket(kPong, p, n);
      break;
    case kUi:
      if (n < 2) {
        sendAck(0, kBadRequest);
        break;
      }
      sendUi(get16(p));
      break;
    case kShot:
      if (n < 3) {
        sendAck(n >= 2 ? get16(p) : 0, kBadRequest);
        break;
      }
      if (n >= 13)  // a part of the screen: u16 x, y, width, height
        sendShot(get16(p), p[2], get16(p + 3), true, get16(p + 5), get16(p + 7), get16(p + 9), get16(p + 11));
      else
        sendShot(get16(p), p[2], n >= 5 ? get16(p + 3) : 0, n >= 5);
      break;
    case kTouch: {
      if (n < 13) {
        sendAck(n >= 2 ? get16(p) : 0, kBadRequest);
        break;
      }
      const uint16_t id = get16(p);
      const uint8_t kind = p[2];
      if (!touchOn_) {
        sendAck(id, kUnsupported);
        break;
      }
      if (script_.active) {
        sendAck(id, kBusy);
        break;
      }
      if (kind < kTap || kind > kSwipe) {
        sendAck(id, kBadRequest);
        break;
      }
      Script s;
      s.active = true;
      s.id = id;
      s.kind = kind;
      s.x1 = (int16_t)clampi((int16_t)get16(p + 3), 0, w_ - 1);
      s.y1 = (int16_t)clampi((int16_t)get16(p + 5), 0, h_ - 1);
      s.x2 = (int16_t)clampi((int16_t)get16(p + 7), 0, w_ - 1);
      s.y2 = (int16_t)clampi((int16_t)get16(p + 9), 0, h_ - 1);
      s.durMs = get16(p + 11);
      if (!s.durMs) s.durMs = kind == kTap ? kTapMs : kind == kLongPress ? kLongPressMs : kSwipeMs;
      script_ = s;
      tick(nowMs);
      break;
    }
    case kText: {
      if (n < 2) {
        sendAck(0, kBadRequest);
        break;
      }
      const uint16_t id = get16(p);
      if (!textOn_) {
        sendAck(id, kUnsupported);
        break;
      }
      if (text_.active) {
        sendAck(id, kBusy);
        break;
      }
      // UTF-8 to code points
      TextScript t;
      size_t i = 2;
      bool bad = false;
      while (i < n && !bad) {
        const uint8_t b = p[i];
        uint32_t c;
        int more;
        if (b < 0x80) c = b, more = 0;
        else if ((b & 0xE0) == 0xC0) c = b & 0x1F, more = 1;
        else if ((b & 0xF0) == 0xE0) c = b & 0x0F, more = 2;
        else if ((b & 0xF8) == 0xF0) c = b & 0x07, more = 3;
        else {
          bad = true;
          break;
        }
        if (i + (size_t)more >= n && more) {
          bad = true;
          break;
        }
        for (int k = 1; k <= more; k++) {
          if ((p[i + k] & 0xC0) != 0x80) bad = true;
          c = (c << 6) | (p[i + k] & 0x3F);
        }
        i += 1 + more;
        if (!bad) {
          if (t.n >= kTextMaxKeys) bad = true;
          else t.keys[t.n++] = c;
        }
      }
      if (bad) {
        sendAck(id, kBadRequest);
        break;
      }
      if (!t.n) {
        sendAck(id, kOk);
        break;
      }
      t.active = true;
      t.id = id;
      t.lastMs = nowMs;
      text_ = t;
      break;
    }
    case kButton: {
      if (n < 5) {
        sendAck(n >= 2 ? get16(p) : 0, kBadRequest);
        break;
      }
      const uint16_t id = get16(p);
      if (!buttons_) {
        sendAck(id, kUnsupported);
        break;
      }
      if (btn_.active) {
        sendAck(id, kBusy);
        break;
      }
      if (p[2] >= buttons_) {
        sendAck(id, kBadRequest);
        break;
      }
      ButtonScript b;
      b.active = true;
      b.id = id;
      b.index = p[2];
      b.durMs = get16(p + 3) ? get16(p + 3) : kButtonMs;
      btn_ = b;
      tick(nowMs);
      break;
    }
    default:
      break;  // unknown types are ignored so newer hosts can probe
  }
}

void Core::feed(const uint8_t* data, size_t n, uint32_t nowMs) {
  for (size_t i = 0; i < n; i++) {
    const uint8_t b = data[i];
    if (inLen_ == 0) {
      if (b == kSync0) in_[inLen_++] = b;
      continue;
    }
    if (inLen_ == 1) {
      if (b == kSync1) in_[inLen_++] = b;
      else inLen_ = (b == kSync0) ? 1 : 0;
      continue;
    }
    in_[inLen_++] = b;
    if (inLen_ < kHeaderSize) continue;
    const size_t len = get16(in_ + 3);
    if (len > kMaxInPayload) {
      inLen_ = 0;
      continue;
    }
    if (inLen_ < kHeaderSize + len + kTrailerSize) continue;
    const uint16_t want = get16(in_ + kHeaderSize + len);
    inLen_ = 0;
    if (crc16(in_ + 2, 3 + len) == want) handle(in_[2], in_ + kHeaderSize, len, nowMs);
  }
}

void Core::frameDone(uint32_t nowMs) {
  if (!frames_) fpsStart_ = nowMs;
  frames_++;
  const uint32_t el = nowMs - fpsStart_;
  if (el >= 1000) {
    fpsX10_ = (uint16_t)(((frames_ - 1) * 10000u) / el);
    frames_ = 1;
    fpsStart_ = nowMs;
  }
}

bool Core::key(uint32_t* c) {
  if (!keyPending()) return false;
  *c = text_.keys[text_.next++];
  return true;
}

void Core::keyFailed(uint8_t status) {
  if (!text_.active) return;
  const uint16_t id = text_.id;
  text_ = TextScript();
  sendAck(id, status);
}

void Core::tick(uint32_t nowMs) {
  if (text_.active) {
    if (text_.next >= text_.n) {  // every character taken
      const uint16_t id = text_.id;
      text_ = TextScript();
      sendAck(id, kOk);
    } else if (text_.next != text_.seen) {
      text_.seen = text_.next;
      text_.lastMs = nowMs;
    } else if (nowMs - text_.lastMs > kReadTimeoutMs) {
      keyFailed(kTimeout);
    }
  }
  if (btn_.active) {
    if (!btn_.started) {
      btn_.started = true;
      btn_.down = true;
      btn_.startMs = nowMs;
    } else if (btn_.down && nowMs - btn_.startMs >= btn_.durMs) {
      btn_.down = false;
      btn_.startMs = nowMs;
    } else if (!btn_.down && nowMs - btn_.startMs >= 30) {  // let the app see the release
      const uint16_t id = btn_.id;
      btn_ = ButtonScript();
      sendAck(id, kOk);
    }
  }
  Script& s = script_;
  if (!s.active) return;
  if (!s.started) {
    s.started = true;
    s.startMs = nowMs;
    s.down = true;
    s.curX = s.x1;
    s.curY = s.y1;
  }
  const uint32_t el = nowMs - s.startMs;
  if (!s.released) {
    if (s.kind == kSwipe) {
      if (el < s.durMs) {
        s.curX = (int16_t)(s.x1 + ((int32_t)(s.x2 - s.x1) * (int32_t)el) / s.durMs);
        s.curY = (int16_t)(s.y1 + ((int32_t)(s.y2 - s.y1) * (int32_t)el) / s.durMs);
      } else {
        s.curX = s.x2;
        s.curY = s.y2;
      }
    }
    if (el >= s.durMs && s.readsDown >= kMinReadsDown) {
      s.released = true;
      s.down = false;
      s.readsUp = 0;
    }
  } else if (s.readsUp >= 1) {
    const uint16_t id = s.id;
    s = Script();
    sendAck(id, kOk);
    return;
  }
  if (el > (uint32_t)s.durMs + kReadTimeoutMs) {
    const uint16_t id = s.id;
    s = Script();
    sendAck(id, kTimeout);
  }
}

bool Core::pointer(int* x, int* y) {
  Script& s = script_;
  if (!s.active || !s.started) return false;
  if (x) *x = s.curX;
  if (y) *y = s.curY;
  if (s.down) {
    // a swipe only counts reads once the finger reached the end
    if (s.kind != kSwipe || (s.curX == s.x2 && s.curY == s.y2)) s.readsDown++;
    return true;
  }
  s.readsUp++;
  return false;
}

}  // namespace tapsight

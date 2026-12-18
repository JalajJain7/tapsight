// SPDX-License-Identifier: MIT
#include "tapsight.h"

TapsightClass Tapsight;

#ifdef TAPSIGHT_ENABLE

#include <stdlib.h>

namespace {

class StreamPort : public tapsight::Port {
 public:
  Stream* io = nullptr;
  void write(const uint8_t* data, size_t n) override {
    // One write per packet, so log lines from other code can't land inside it.
    size_t done = 0;
    while (done < n) {
      size_t w = io->write(data + done, n - done);
      if (!w) break;  // host gone or buffer stuck: drop the rest
      done += w;
    }
  }
};

StreamPort gPort;

void* bigAlloc(size_t n) {
#if defined(ESP32)
  if (psramFound()) {
    void* p = ps_malloc(n);
    if (p) return p;
  }
#endif
  return malloc(n);
}

uint32_t nowMicros() { return (uint32_t)micros(); }

void fillInfo(void* ctx, tapsight::DeviceInfo* info) {
  const char** names = (const char**)ctx;
  info->board = names[0];
  info->firmware = names[1];
#if defined(ESP32)
  info->freeHeap = ESP.getFreeHeap();
  info->freePsram = psramFound() ? ESP.getFreePsram() : 0;
#endif
}

const char* gNames[2] = {"", ""};

}  // namespace

bool TapsightClass::begin(Stream& io, int width, int height, const char* board, const char* firmware) {
  if (io_) return true;
  w_ = width;
  h_ = height;
  board_ = board ? board : "";
  firmware_ = firmware ? firmware : "";
  auto* scratch = (uint8_t*)malloc(tapsight::kHeaderSize + tapsight::kMaxPayload + tapsight::kTrailerSize);
  auto* row = (uint16_t*)malloc((size_t)width * 2);
  if (!scratch || !row) {
    free(scratch);
    free(row);
    return false;
  }
  gPort.io = &io;
  gNames[0] = board_;
  gNames[1] = firmware_;
  core_.begin(&gPort, width, height, scratch, row);
  core_.setMicros(nowMicros);
  core_.setInfoFiller(fillInfo, gNames);
  io_ = &io;
  io.println(F("[tapsight] " TAPSIGHT_VERSION " on: this serial port can read the screen and send taps. "
               "Build without TAPSIGHT_ENABLE before you ship."));
  return true;
}

bool TapsightClass::useShadowBuffer() {
  if (!io_) return false;
  auto* buf = (uint16_t*)bigAlloc((size_t)w_ * h_ * 2);
  if (!buf) {
    io_->println(F("[tapsight] not enough memory for a shadow copy of the screen"));
    return false;
  }
  memset(buf, 0, (size_t)w_ * h_ * 2);
  core_.setShadow(buf);
  return true;
}

void TapsightClass::setRowReader(tapsight::RowReader fn, void* ctx) { core_.setRowReader(fn, ctx); }
void TapsightClass::setSwapBytes(bool swap) { core_.setSwapBytes(swap); }

void TapsightClass::area(int x1, int y1, int x2, int y2, const uint16_t* pixels) {
  if (io_) core_.area(x1, y1, x2, y2, pixels);
}

void TapsightClass::enableTouch(bool on) { core_.setTouchEnabled(on); }

bool TapsightClass::pointer(int* x, int* y) { return io_ ? core_.pointer(x, y) : false; }

void TapsightClass::setButtons(uint8_t count) { core_.setButtons(count); }
bool TapsightClass::button(int index) { return io_ ? core_.button(index) : false; }
void TapsightClass::frameDone() {
  if (io_) core_.frameDone(millis());
}

void TapsightClass::poll() {
  if (!io_) return;
  uint8_t buf[64];
  int avail;
  while ((avail = io_->available()) > 0) {
    size_t n = 0;
    while (n < sizeof buf && io_->available() > 0) {
      int c = io_->read();
      if (c < 0) break;
      buf[n++] = (uint8_t)c;
    }
    if (!n) break;
    core_.feed(buf, n, millis());
  }
  core_.tick(millis());
}

#endif  // TAPSIGHT_ENABLE

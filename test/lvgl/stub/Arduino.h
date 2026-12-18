// Just enough of Arduino for the desktop LVGL test.
#pragma once
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include <vector>

#define F(s) s

uint32_t test_now_ms();
inline unsigned long millis() { return test_now_ms(); }
inline unsigned long micros() { return test_now_ms() * 1000UL; }

class Stream {
 public:
  virtual ~Stream() {}
  virtual size_t write(const uint8_t* d, size_t n) = 0;
  virtual int available() = 0;
  virtual int read() = 0;
  size_t println(const char* s) {
    write((const uint8_t*)s, strlen(s));
    return write((const uint8_t*)"\r\n", 2);
  }
};

// The host's side of a USB cable, in memory.
class MemStream : public Stream {
 public:
  std::vector<uint8_t> toDevice, fromDevice;
  size_t readPos = 0;
  size_t write(const uint8_t* d, size_t n) override {
    fromDevice.insert(fromDevice.end(), d, d + n);
    return n;
  }
  int available() override { return (int)(toDevice.size() - readPos); }
  int read() override { return readPos < toDevice.size() ? toDevice[readPos++] : -1; }
};

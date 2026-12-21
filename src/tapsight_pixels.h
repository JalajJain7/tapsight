// Row readers for frame buffers that aren't RGB565: 24-bit and 32-bit
// colour, 8-bit grey and 1-bit monochrome (OLEDs such as the SSD1306).
//
// tapsight always sends RGB565. Point setRowReader() at one of these and the
// rows are converted as they are sent, so no second copy of the screen is
// kept. For example, an Adafruit_SSD1306 128x64 display:
//
//   static tapsight::MonoBuffer oled{display.getBuffer(), tapsight::MonoLayout::VerticalPages};
//   Tapsight.begin(Serial, 128, 64, "ssd1306");
//   Tapsight.setRowReader(tapsight::readMonoRow, &oled);
//
// Pass the screen's real width to begin(): the readers take it from there.
//
// SPDX-License-Identifier: MIT
#pragma once

#include <stddef.h>
#include <stdint.h>

namespace tapsight {

inline uint16_t rgb565(uint8_t r, uint8_t g, uint8_t b) {
  return (uint16_t)(((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3));
}

// 3 bytes a pixel. bgr = true for buffers stored blue first (LVGL's 24-bit
// format and many panels); false for red first.
struct Rgb888Buffer {
  const uint8_t* pixels = nullptr;
  bool bgr = false;
  int stride = 0;  // bytes per row; 0 = width * 3
};

inline bool readRgb888Row(void* ctx, int y, uint16_t* out, int w) {
  const Rgb888Buffer* b = (const Rgb888Buffer*)ctx;
  if (!b || !b->pixels) return false;
  const uint8_t* p = b->pixels + (size_t)y * (size_t)(b->stride ? b->stride : w * 3);
  for (int x = 0; x < w; x++, p += 3) out[x] = b->bgr ? rgb565(p[2], p[1], p[0]) : rgb565(p[0], p[1], p[2]);
  return true;
}

// 32-bit words 0xAARRGGBB (or 0x00RRGGBB): LVGL's 32-bit formats and most
// 32-bit frame buffers. Alpha is ignored.
struct Xrgb8888Buffer {
  const uint32_t* pixels = nullptr;
  int stride = 0;  // pixels per row; 0 = width
};

inline bool readXrgb8888Row(void* ctx, int y, uint16_t* out, int w) {
  const Xrgb8888Buffer* b = (const Xrgb8888Buffer*)ctx;
  if (!b || !b->pixels) return false;
  const uint32_t* p = b->pixels + (size_t)y * (size_t)(b->stride ? b->stride : w);
  for (int x = 0; x < w; x++) {
    const uint32_t c = p[x];
    out[x] = rgb565((uint8_t)(c >> 16), (uint8_t)(c >> 8), (uint8_t)c);
  }
  return true;
}

// 1 byte a pixel, 0 = black, 255 = white.
struct Gray8Buffer {
  const uint8_t* pixels = nullptr;
  int stride = 0;  // bytes per row; 0 = width
};

inline bool readGray8Row(void* ctx, int y, uint16_t* out, int w) {
  const Gray8Buffer* b = (const Gray8Buffer*)ctx;
  if (!b || !b->pixels) return false;
  const uint8_t* p = b->pixels + (size_t)y * (size_t)(b->stride ? b->stride : w);
  for (int x = 0; x < w; x++) out[x] = rgb565(p[x], p[x], p[x]);
  return true;
}

// How a 1-bit buffer is laid out.
enum class MonoLayout : uint8_t {
  // Rows of (width + 7) / 8 bytes, leftmost pixel in the top bit
  // (Adafruit GFXcanvas1, most e-paper buffers).
  RowsMsbFirst,
  // Rows of (width + 7) / 8 bytes, leftmost pixel in the bottom bit.
  RowsLsbFirst,
  // Pages of 8 rows: byte page * width + x holds one column of 8 pixels, the
  // top one in the bottom bit (Adafruit_SSD1306, SH1106, u8g2's page buffer).
  VerticalPages,
};

struct MonoBuffer {
  const uint8_t* bits = nullptr;
  MonoLayout layout = MonoLayout::RowsMsbFirst;
  uint16_t on = 0xFFFF;   // colour of a set bit
  uint16_t off = 0x0000;  // colour of a clear bit
  int stride = 0;         // bytes per row (rows layouts); 0 = (width + 7) / 8
};

inline bool readMonoRow(void* ctx, int y, uint16_t* out, int w) {
  const MonoBuffer* b = (const MonoBuffer*)ctx;
  if (!b || !b->bits) return false;
  switch (b->layout) {
    case MonoLayout::VerticalPages: {
      const uint8_t* page = b->bits + (size_t)(y / 8) * (size_t)w;
      const uint8_t mask = (uint8_t)(1u << (y & 7));
      for (int x = 0; x < w; x++) out[x] = (page[x] & mask) ? b->on : b->off;
      break;
    }
    case MonoLayout::RowsLsbFirst:
    case MonoLayout::RowsMsbFirst: {
      const uint8_t* row = b->bits + (size_t)y * (size_t)(b->stride ? b->stride : (w + 7) / 8);
      const bool msb = b->layout == MonoLayout::RowsMsbFirst;
      for (int x = 0; x < w; x++) {
        const uint8_t bit = msb ? (uint8_t)(0x80u >> (x & 7)) : (uint8_t)(1u << (x & 7));
        out[x] = (row[x >> 3] & bit) ? b->on : b->off;
      }
      break;
    }
  }
  return true;
}

}  // namespace tapsight

// tapsight core: wire protocol, picture encoding and touch playback.
//
// Plain C++ with no Arduino or ESP-IDF headers, so the same code runs on the
// board and in the desktop simulator used by the tests. The Arduino glue in
// tapsight.h wraps it.
//
// SPDX-License-Identifier: MIT
#pragma once

#include <stddef.h>
#include <stdint.h>

namespace tapsight {

// ---- wire format (see docs/PROTOCOL.md) -----------------------------------

constexpr uint8_t kSync0 = 0xA5;
constexpr uint8_t kSync1 = 0x54;  // 'T'
constexpr uint8_t kProtocolVersion = 1;
constexpr size_t kHeaderSize = 5;   // sync0 sync1 type len_lo len_hi
constexpr size_t kTrailerSize = 2;  // crc16 (LE) over type, len and payload
constexpr size_t kMaxPayload = 4096;
constexpr size_t kMaxInPayload = 64;  // host -> device packets are small

enum MsgType : uint8_t {
  // host -> device
  kHello = 0x01,
  kShot = 0x02,
  kTouch = 0x03,
  kPing = 0x04,
  kButton = 0x05,
  kUi = 0x06,    // list the objects on screen (labels, buttons, ...)
  kText = 0x07,  // type text into the focused field
  // device -> host
  kInfo = 0x81,
  kShotBegin = 0x82,
  kShotRows = 0x83,
  kShotEnd = 0x84,
  kAck = 0x85,
  kUiItems = 0x86,
  kPong = 0x87,
};

enum Status : uint8_t {
  kOk = 0,
  kBusy = 1,
  kUnsupported = 2,
  kBadRequest = 3,
  kNoFrame = 4,
  kTimeout = 5,   // the app never read the injected pointer or keys
  kNoTarget = 6,  // nothing on screen has focus to type into
};

enum Encoding : uint8_t {
  kRaw565 = 0,  // 2 bytes per pixel, little-endian RGB565
  kRle565 = 1,  // run-length coded RGB565, each row stands alone
};

enum ShotFlags : uint8_t {
  kShotRaw = 1 << 0,      // no run-length coding
  kShotChanged = 1 << 1,  // only rows that changed since picture `base`
};

enum TouchKind : uint8_t {
  kTap = 1,
  kLongPress = 2,
  kSwipe = 3,
};

enum Caps : uint8_t {
  kCapShot = 1 << 0,
  kCapTouch = 1 << 1,
  kCapButtons = 1 << 2,
  kCapUi = 1 << 3,
  kCapText = 1 << 4,
};

// Keys that travel as control characters inside TEXT (the same codes as
// LVGL's LV_KEY_*). Everything else is a Unicode character.
enum Key : uint32_t {
  kKeyHome = 2,
  kKeyEnd = 3,
  kKeyBackspace = 8,
  kKeyNext = 9,  // tab
  kKeyEnter = 10,
  kKeyPrev = 11,
  kKeyUp = 17,
  kKeyDown = 18,
  kKeyRight = 19,
  kKeyLeft = 20,
  kKeyEsc = 27,
  kKeyDelete = 127,
};

constexpr size_t kTextMaxKeys = 64;  // characters in one TEXT packet

// ---- objects on screen ------------------------------------------------------

enum UiFlags : uint8_t {
  kUiHidden = 1 << 0,
  kUiChecked = 1 << 1,
  kUiDisabled = 1 << 2,
  kUiClickable = 1 << 3,
  kUiFocused = 1 << 4,
};

// One object on screen, as the app's UI library sees it. Coordinates are
// screen pixels, the same ones screenshots and taps use.
struct UiObject {
  const char* kind = "";  // "button", "label", "switch", ...
  const char* text = "";  // what it shows, if anything
  int16_t x = 0, y = 0;   // top-left corner
  uint16_t w = 0, h = 0;
  uint8_t depth = 0;      // 0 for the screen, children one more than their parent
  uint8_t flags = 0;      // UiFlags
};

class UiSink {
 public:
  virtual ~UiSink() = default;
  // Returns false once no more objects fit; the walk can stop there.
  virtual bool add(const UiObject& o) = 0;
};

// Calls sink.add() for each object, parents before their children.
typedef void (*UiWalker)(void* ctx, UiSink& sink);

constexpr size_t kUiTextMax = 96;    // bytes of text sent per object
constexpr uint16_t kUiMaxObjects = 1000;

// CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF). crc16("123456789") == 0x29B1.
uint16_t crc16(const uint8_t* data, size_t n, uint16_t crc = 0xFFFF);

// Worst-case size of one encoded row of w pixels.
constexpr size_t rleRowMax(int w) { return (size_t)w * 2 + ((size_t)w + 127) / 128; }

// Run-length codes one row of RGB565 pixels into out (at least rleRowMax(w)
// bytes). Returns the number of bytes written. Format:
//   h < 0x80  : h + 1 literal pixels follow (2 bytes each, little-endian)
//   h >= 0x80 : the next pixel repeats h - 0x80 + 2 times (2 to 129)
// When swap is true each pixel's two bytes are swapped first (for buffers that
// hold big-endian RGB565, such as LovyanGFX sprites).
size_t rleEncodeRow(const uint16_t* px, int w, uint8_t* out, bool swap = false);

// Decodes one row; returns bytes consumed, or 0 on malformed input.
size_t rleDecodeRow(const uint8_t* in, size_t n, uint16_t* px, int w);

// ---- the session ------------------------------------------------------------

// Where outgoing packets go. One write() call carries one whole packet, so a
// packet is never split by log lines printed from elsewhere in the firmware.
class Port {
 public:
  virtual ~Port() = default;
  virtual void write(const uint8_t* data, size_t n) = 0;
};

// Fills out with row y (w pixels, RGB565). Return false if no frame exists yet.
typedef bool (*RowReader)(void* ctx, int y, uint16_t* out, int w);

struct DeviceInfo {
  const char* firmware = "";  // app's own version text
  const char* board = "";
  uint32_t freeHeap = 0;
  uint32_t freePsram = 0;
};

typedef void (*InfoFiller)(void* ctx, DeviceInfo* info);
typedef uint32_t (*MicrosFn)();

class Core {
 public:
  // scratch must hold kHeaderSize + kMaxPayload + kTrailerSize bytes and rowbuf
  // w pixels. The Arduino glue allocates them; the simulator uses statics.
  void begin(Port* port, int w, int h, uint8_t* scratch, uint16_t* rowbuf);

  // Picture sources: a row reader, or a shadow copy kept up to date by area().
  void setRowReader(RowReader fn, void* ctx);
  void setShadow(uint16_t* buf);  // w * h pixels, or nullptr to stop
  void setSwapBytes(bool swap) { swap_ = swap; }
  // Optional: h entries of scratch so later screenshots can skip unchanged
  // rows (4 bytes a row). Without it every screenshot sends every row.
  void setRowHashes(uint32_t* buf);
  // Copies a flushed rectangle (inclusive corners, rows packed at x2-x1+1
  // pixels) into the shadow copy. Parts outside the screen are clipped.
  void area(int x1, int y1, int x2, int y2, const uint16_t* px);

  void setInfoFiller(InfoFiller fn, void* ctx) { infoFn_ = fn; infoCtx_ = ctx; }
  // Lets the host list the objects on screen (tapsight_lvgl.h sets this).
  void setUiWalker(UiWalker fn, void* ctx) { uiFn_ = fn; uiCtx_ = ctx; }
  void setMicros(MicrosFn fn) { micros_ = fn; }
  void setTouchEnabled(bool on) { touchOn_ = on; }
  // Physical buttons the host may press (0 = none). The app reads them with
  // button(i) next to its real GPIO reads.
  void setButtons(uint8_t count) { buttons_ = count; }
  bool button(int index) const { return btn_.active && btn_.started && btn_.index == index && btn_.down; }
  // Typing: the host sends text, the app takes it one character at a time
  // with key() (tapsight_lvgl.h does this for LVGL apps).
  void setTextEnabled(bool on) { textOn_ = on; }
  bool keyPending() const { return text_.active && text_.next < text_.n; }
  bool key(uint32_t* c);
  // The app can't take the text (e.g. nothing has focus): drops what's left
  // and tells the host why.
  void keyFailed(uint8_t status = kNoTarget);
  // Call once per finished frame; gives the host a frame rate.
  void frameDone(uint32_t nowMs);

  // Bytes from the host. Bytes that are not part of a packet are ignored.
  void feed(const uint8_t* data, size_t n, uint32_t nowMs);
  // Runs touch playback; call often (every loop is fine).
  void tick(uint32_t nowMs);

  // The injected pointer, for the app's input device (LVGL's read callback).
  // Each call counts as one read, so a tap lasts until the app has seen it.
  bool pointer(int* x, int* y);
  bool touchActive() const { return script_.active; }
  uint16_t fpsX10() const { return fpsX10_; }

  int width() const { return w_; }
  int height() const { return h_; }

  // Exposed for tests.
  void sendPacket(uint8_t type, const uint8_t* payload, size_t n);

 private:
  void handle(uint8_t type, const uint8_t* p, size_t n, uint32_t nowMs);
  void sendInfo();
  void sendAck(uint16_t id, uint8_t status);
  void sendShot(uint16_t id, uint8_t flags, uint16_t base, bool hasBase, int rx = 0, int ry = 0, int rw = 0, int rh = 0);
  void sendUi(uint16_t id);
  static uint32_t rowHash(const uint16_t* px, int w);
  bool readRow(int y, uint16_t* out);

  Port* port_ = nullptr;
  int w_ = 0, h_ = 0;
  uint8_t* scratch_ = nullptr;
  uint16_t* row_ = nullptr;
  RowReader reader_ = nullptr;
  void* readerCtx_ = nullptr;
  uint16_t* shadow_ = nullptr;
  bool shadowFilled_ = false;
  bool swap_ = false;
  uint32_t* hashes_ = nullptr;
  bool hashesValid_ = false;
  uint16_t lastShotId_ = 0;
  bool touchOn_ = false;
  bool textOn_ = false;
  InfoFiller infoFn_ = nullptr;
  UiWalker uiFn_ = nullptr;
  void* uiCtx_ = nullptr;
  void* infoCtx_ = nullptr;
  MicrosFn micros_ = nullptr;

  // incoming packet parser
  uint8_t in_[kHeaderSize + kMaxInPayload + kTrailerSize];
  size_t inLen_ = 0;

  // touch playback
  struct Script {
    bool active = false;
    uint16_t id = 0;
    uint8_t kind = 0;
    int16_t x1 = 0, y1 = 0, x2 = 0, y2 = 0;
    uint16_t durMs = 0;
    uint32_t startMs = 0;
    bool started = false;
    bool released = false;
    uint32_t readsDown = 0;  // pointer() calls while pressed
    uint32_t readsUp = 0;    // pointer() calls after release
    int16_t curX = 0, curY = 0;
    bool down = false;
  } script_;

  struct TextScript {
    bool active = false;
    uint16_t id = 0;
    uint32_t keys[kTextMaxKeys];
    uint8_t n = 0, next = 0, seen = 0;
    uint32_t lastMs = 0;
  } text_;

  uint8_t buttons_ = 0;
  struct ButtonScript {
    bool active = false, started = false, down = false;
    uint16_t id = 0;
    uint8_t index = 0;
    uint16_t durMs = 0;
    uint32_t startMs = 0;
  } btn_;

  uint32_t areas_ = 0;  // area() calls that reached the copy, for diagnosis
  uint32_t frames_ = 0, fpsStart_ = 0;
  uint16_t fpsX10_ = 0;
};

}  // namespace tapsight

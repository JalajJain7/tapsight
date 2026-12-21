// A pretend board for the host tests: runs the real device core on a
// pseudo-terminal, so the Python host talks to it exactly as to a USB port.
//
// Prints the terminal's path on the first line of stdout, then runs until
// killed. The screen (240 x 280) is drawn from a formula the tests repeat:
//   background  pixel(x, y) = ((x & 31) << 11) | ((y & 63) << 5) | ((x + y) & 31)
//   top bar     y 0-19:     black, white after an odd number of swipes
//   button      x 60-179, y 100-159: red, green, blue as taps go 0, 1, 2, ...
//   bottom bar  y 260-279:  yellow after a long press, else background
//   button 0 (a physical key) sets the taps back to 0
//   objects (tapsight tree): button "Tap me" over the button area, label
//   "Taps: N", a disabled button "Off", a text field at x 60-179, y 200-229
//   (tap it, then type) and a hidden label "Secret"
// It also prints log lines on the same port, like real firmware.
//
// SPDX-License-Identifier: MIT
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

#include <string>
#include <vector>

#include "tapsight_core.h"

using namespace tapsight;

static const int W = 240, H = 280;
static int gFd = -1;

struct PtyPort : Port {
  void write(const uint8_t* d, size_t n) override {
    size_t done = 0;
    while (done < n) {
      ssize_t w = ::write(gFd, d + done, n - done);
      if (w > 0) {
        done += (size_t)w;
      } else if (w < 0 && (errno == EAGAIN || errno == EINTR)) {
        usleep(200);
      } else {
        return;
      }
    }
  }
};

static uint32_t nowMs() {
  timespec ts;
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return (uint32_t)(ts.tv_sec * 1000 + ts.tv_nsec / 1000000);
}
static uint32_t nowUs() {
  timespec ts;
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return (uint32_t)(ts.tv_sec * 1000000 + ts.tv_nsec / 1000);
}

static int taps = 0, swipes = 0;
static std::string typed;     // what's in the text field
static bool fieldFocus = false;  // the field was tapped
static bool longPressed = false;

static void draw(std::vector<uint16_t>& fb) {
  static const uint16_t kButton[3] = {0xF800, 0x07E0, 0x001F};
  for (int y = 0; y < H; y++)
    for (int x = 0; x < W; x++) {
      uint16_t c = (uint16_t)(((x & 31) << 11) | ((y & 63) << 5) | ((x + y) & 31));
      if (y < 20) c = (swipes & 1) ? 0xFFFF : 0x0000;
      if (x >= 60 && x <= 179 && y >= 100 && y <= 159) c = kButton[taps % 3];
      if (y >= 260 && longPressed) c = 0xFFE0;
      fb[(size_t)y * W + x] = c;
    }
}

// What tapsight tree shows: the screen, the button and its label, a counter,
// a disabled button and a hidden label.
static void walkUi(void*, UiSink& sink) {
  char count[24];
  snprintf(count, sizeof count, "Taps: %d", taps);
  UiObject o;
  o.kind = "screen", o.w = W, o.h = H, o.flags = kUiClickable;
  if (!sink.add(o)) return;
  o = UiObject();
  o.kind = "button", o.text = "Tap me", o.x = 60, o.y = 100, o.w = 120, o.h = 60, o.depth = 1, o.flags = kUiClickable;
  if (!sink.add(o)) return;
  o.kind = "label", o.x = 90, o.y = 120, o.w = 60, o.h = 20, o.depth = 2, o.flags = 0;
  if (!sink.add(o)) return;
  o = UiObject();
  o.kind = "label", o.text = count, o.x = 60, o.y = 170, o.w = 80, o.h = 20, o.depth = 1;
  if (!sink.add(o)) return;
  o = UiObject();
  o.kind = "button", o.text = "Off", o.x = 10, o.y = 200, o.w = 40, o.h = 30, o.depth = 1, o.flags = kUiClickable | kUiDisabled;
  if (!sink.add(o)) return;
  o = UiObject();
  o.kind = "textarea", o.text = typed.c_str(), o.x = 60, o.y = 200, o.w = 120, o.h = 30, o.depth = 1;
  o.flags = kUiClickable | (fieldFocus ? kUiFocused : 0);
  if (!sink.add(o)) return;
  o = UiObject();
  o.kind = "label", o.text = "Secret", o.x = 0, o.y = 0, o.w = 50, o.h = 20, o.depth = 1, o.flags = kUiHidden;
  sink.add(o);
}

int main() {
  signal(SIGPIPE, SIG_IGN);
  gFd = posix_openpt(O_RDWR | O_NOCTTY);
  if (gFd < 0 || grantpt(gFd) || unlockpt(gFd)) {
    perror("pty");
    return 1;
  }
  // Raw mode on the slave side so bytes pass through untouched.
  const char* name = ptsname(gFd);
  int s = open(name, O_RDWR | O_NOCTTY);
  termios t;
  tcgetattr(s, &t);
  cfmakeraw(&t);
  tcsetattr(s, TCSANOW, &t);
  printf("%s\n", name);
  fflush(stdout);
  fcntl(gFd, F_SETFL, fcntl(gFd, F_GETFL) | O_NONBLOCK);

  static uint8_t scratch[kHeaderSize + kMaxPayload + kTrailerSize];
  static uint16_t row[W];
  std::vector<uint16_t> fb((size_t)W * H), shadow((size_t)W * H);
  PtyPort port;
  Core core;
  core.begin(&port, W, H, scratch, row);
  core.setShadow(shadow.data());
  static uint32_t hashes[H];
  core.setRowHashes(hashes);
  core.setTouchEnabled(true);
  core.setButtons(1);
  core.setUiWalker(walkUi, nullptr);
  core.setTextEnabled(true);
  core.setMicros(nowUs);
  core.setInfoFiller(
      [](void*, DeviceInfo* i) {
        i->board = "simulator";
        i->firmware = "sim-1";
        i->freeHeap = 300000;
      },
      nullptr);

  // TAPSIGHT_SIM_BOOT_MS: act like a board that just restarted: bytes sent
  // in the first N ms are lost, and the first frame comes at 2N ms.
  const char* bootEnv = getenv("TAPSIGHT_SIM_BOOT_MS");
  const uint32_t bootMs = bootEnv ? (uint32_t)atoi(bootEnv) : 0;
  const uint32_t t0 = nowMs();
  bool dirty = true, was = false, keyWas = false;
  int startX = 0, startY = 0, lastX = 0;
  uint32_t pressMs = 0, lastRead = 0, lastLog = 0, logs = 0;
  for (;;) {
    const uint32_t now = nowMs();
    if (now - t0 < bootMs) {
      uint8_t junk[256];
      while (read(gFd, junk, sizeof junk) > 0) {
      }
      usleep(2000);
      continue;
    }
    if (dirty && now - t0 >= 2 * bootMs) {
      draw(fb);
      for (int y = 0; y < H; y += 40) core.area(0, y, W - 1, y + 39, &fb[(size_t)y * W]);
      dirty = false;
      core.frameDone(now);
    } else if (now % 50 < 3) {
      core.frameDone(now);  // a steady ~20 fps redraw, like an idle UI
    }
    uint8_t buf[256];
    ssize_t n = read(gFd, buf, sizeof buf);
    if (n > 0) core.feed(buf, (size_t)n, now);
    core.tick(now);
    if (now - lastRead >= 30) {  // the app's input device
      lastRead = now;
      int x = 0, y = 0;
      bool d = core.pointer(&x, &y);
      if (d && !was) {
        startX = x;
        startY = y;
        pressMs = now;
      }
      if (d) lastX = x;
      if (!d && was) {
        const int dx = lastX - startX;
        if (now - pressMs >= 600) {
          longPressed = true;
        } else if (dx < -40 || dx > 40) {
          swipes++;
        } else if (startX >= 60 && startX <= 179 && startY >= 100 && startY <= 159) {
          taps++;
        }
        fieldFocus = startX >= 60 && startX <= 179 && startY >= 200 && startY <= 229 && now - pressMs < 600;
        dirty = true;
      }
      was = d;
    }
    // typed text goes into the field once it has been tapped
    if (core.keyPending()) {
      if (!fieldFocus) core.keyFailed();
      uint32_t c;
      while (core.key(&c)) {
        if (c == kKeyBackspace) {
          while (!typed.empty() && ((uint8_t)typed.back() & 0xC0) == 0x80) typed.pop_back();
          if (!typed.empty()) typed.pop_back();
        } else if (c == kKeyEnter) {
          fieldFocus = false;
        } else if (c >= 0x20) {  // back to UTF-8
          if (c < 0x80) typed += (char)c;
          else if (c < 0x800) typed += (char)(0xC0 | (c >> 6)), typed += (char)(0x80 | (c & 0x3F));
          else if (c < 0x10000) typed += (char)(0xE0 | (c >> 12)), typed += (char)(0x80 | ((c >> 6) & 0x3F)), typed += (char)(0x80 | (c & 0x3F));
        }
      }
    }
    const bool key = core.button(0);
    if (key && !keyWas) {
      taps = 0;
      dirty = true;
    }
    keyWas = key;
    if (now - lastLog >= 250) {
      lastLog = now;
      char line[64];
      int len = snprintf(line, sizeof line, "[app] tick %u taps=%d\r\n", (unsigned)logs++, taps);
      port.write((const uint8_t*)line, (size_t)len);
    }
    usleep(2000);
  }
}

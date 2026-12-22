# tapsight wire protocol, version 1

The host and the device exchange small binary packets over the same serial
port the firmware uses for its log. Anything that is not a valid packet is log
text, so `Serial.print()` keeps working.

## Packet

| Bytes | Field |
|---|---|
| 0 | `0xA5` |
| 1 | `0x54` (`T`) |
| 2 | type |
| 3-4 | payload length, little-endian, at most 4096 (64 host to device) |
| 5.. | payload |
| last 2 | CRC-16/CCITT-FALSE of type, length and payload, little-endian |

The device writes each packet with a single write, so a log line printed
elsewhere can't land inside it. A packet with a bad CRC is read as log text
and the reader looks for the next `0xA5 0x54`. All numbers are little-endian.

## Host to device

| Type | Name | Payload |
|---|---|---|
| `0x01` | HELLO | u8 host protocol version |
| `0x02` | SHOT | u16 request id, u8 flags (bit 0: raw pixels instead of run-length; bit 1: only rows that changed), u16 base: the id of the last picture the host received whole; then optionally u16 x, y, width, height for a part of the screen (0.3) |
| `0x03` | TOUCH | u16 id, u8 kind (1 tap, 2 long press, 3 swipe), i16 x1, y1, x2, y2, u16 duration ms (0 = default: 80, 800, 250) |
| `0x04` | PING | up to 64 bytes, echoed back |
| `0x05` | BUTTON | u16 id, u8 button index, u16 duration ms (0 = 120) |
| `0x06` | UI | u16 id: list the objects on screen (0.3) |
| `0x07` | TEXT | u16 id, then up to 62 bytes of UTF-8 text to type (0.3) |

## Device to host

| Type | Name | Payload |
|---|---|---|
| `0x81` | INFO | u8 protocol, u16 width, u16 height, u8 pixel format (1 = RGB565), u8 caps (bit 0 screenshot, bit 1 touch, bit 2 buttons, bit 3 object list, bit 4 typing), u32 free heap, u32 free PSRAM, u8 length + firmware text, u8 length + board text, u8 button count, u16 frames per second × 10 (0 if the app doesn't report it) |
| `0x82` | SHOT_BEGIN | u16 id, u16 width, u16 height, u8 encoding (0 raw, 1 run-length), u8 changed-only (1: rows not sent are the same as in picture `base`), u16 x, u16 y of the picture's top-left corner on the screen (0.3; 0, 0 for the whole screen) |
| `0x83` | SHOT_ROWS | u16 id, u16 first row, u16 row count, encoded rows |
| `0x84` | SHOT_END | u16 id, u32 capture time in µs, u32 picture bytes sent, u8 status, u16 rows sent |
| `0x85` | ACK | u16 id, u8 status |
| `0x86` | UI_ITEMS | u16 id, u8 count, then per object: u8 depth, u8 flags, i16 x, i16 y, u16 width, u16 height, u8 length + kind text (24 bytes at most), u8 length + text (96 bytes at most, cut at a UTF-8 character boundary) |
| `0x87` | PONG | the PING payload |

Status: 0 ok, 1 busy (a touch is still playing), 2 not supported by this
firmware, 3 bad request, 4 no frame drawn yet, 5 the app never read the
injected touch or keys (no input device attached), 6 nothing has focus to
type into.

A SHOT is answered by SHOT_BEGIN, then SHOT_ROWS until every row has been
sent, then SHOT_END; or by a single ACK when there is nothing to send. A TOUCH
is answered by ACK when the gesture has finished and the app has seen the
finger lift. A UI is answered by as many UI_ITEMS as the list needs, then an
ACK (status 2 when the firmware has no object walker). Objects come in
depth-first order, the screen first at depth 0, so an object's parent is the
last one before it with a smaller depth. Flags: bit 0 hidden (its children are
left out), bit 1 checked, bit 2 disabled, bit 3 clickable, bit 4 focused.
Positions are in screen pixels, the same as for TOUCH. At most 1000 objects
are sent. A SHOT with a rectangle is clipped to the screen (bad request when nothing is
left) and always sends the part whole; it doesn't change which picture later
changed-rows requests compare against. Firmware before 0.3 ignores the
rectangle and sends the whole screen, which the host crops.

A TEXT hands the app its characters one at a time and is answered by ACK once
the app has taken them all (status 5 if it takes none for 2 s, 6 if nothing
has focus, 1 while an earlier TEXT is still being taken). Longer text goes in
several TEXT packets. Keys travel as control characters, the same codes as
LVGL's `LV_KEY_*`: 2 Home, 3 End, 8 Backspace, 9 next field (Tab), 10 Enter,
11 previous field, 17 up, 18 down, 19 right, 20 left, 27 Esc, 127 Delete.

A BUTTON holds the button down for the duration, then answers
30 ms after the release.

Fields may be added to the end of a payload in later versions; readers ignore
what they don't know.

## Changed rows only

When the firmware gives tapsight 4 bytes per row of scratch (the Arduino glue
does), the device keeps a hash of every row it last sent. A host that still
holds that picture sets flag bit 1 and names it in `base`; the device then
sends only rows whose hash changed and says so in SHOT_BEGIN. If `base` isn't
the last picture the device sent whole, it sends every row. SHOT_ROWS packets
then cover runs of changed rows, and SHOT_END says how many rows came.

## Pixels

RGB565, one 16-bit value per pixel, little-endian on the wire. With run-length
coding each row stands alone, so the device never needs more than one row of
scratch space:

- header `h < 0x80`: `h + 1` literal pixels follow, 2 bytes each
- header `h >= 0x80`: the next pixel repeats `h - 0x80 + 2` times (2 to 129)

A flat 240-pixel row is 6 bytes.

## Touch playback

The device holds the injected finger down for the requested time and until
the app has read it at least twice, then lifts it and waits until the app has
read the release before it answers. This keeps short taps from being missed by
an input device that polls every 30 ms. A swipe moves the finger in a straight
line from the start to the end point over the duration.

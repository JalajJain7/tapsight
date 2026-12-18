# Security

tapsight gives whoever holds the serial port the ability to read the screen
and send taps. That is the point of it during development, and the reason it
must not be in a shipped product.

- Everything is compiled out unless the build defines `TAPSIGHT_ENABLE`.
  Check your release build: `strings firmware.elf | grep tapsight` should
  print nothing.
- With it on, the firmware prints a warning at boot.
- `tapsight view` listens on 127.0.0.1 only and refuses requests from other
  host names and other sites.
- Screenshots contain whatever is on screen. Use demo data before you share
  them or save them as test references.

## Reporting a problem

Please report security problems privately with GitHub's
[private vulnerability reporting](https://github.com/JalajJain7/tapsight/security/advisories/new),
not in a public issue. You'll get an answer within a week.

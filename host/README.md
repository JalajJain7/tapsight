# tapsight (host)

The laptop side of tapsight: a command line and an MCP server that talk to a
board running the tapsight device component over USB serial.

```sh
uvx tapsight info                 # screen size, board, what it supports
uvx tapsight shot screen.png      # save a screenshot
uvx tapsight tap 120 200          # tap a point
uvx tapsight swipe 200 140 20 140 # swipe
claude mcp add tapsight -- uvx "tapsight[mcp]" mcp --port /dev/cu.usbmodem101
```

See the main README in the repository for the device side.

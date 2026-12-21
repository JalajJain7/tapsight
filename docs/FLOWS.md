# UI flows

A flow is a short YAML file of steps that tapsight runs against the board:
tap this, type that, check that the screen looks right. No Python needed, so
it suits firmware projects and CI jobs with a board on the runner.

```yaml
- tap: Settings             # the object that shows this text (LVGL apps)
- see: Wi-Fi                # waits up to 5 s for this text on screen
- tap: Wi-Fi password
- type: my-wifi
- key: enter
- wait: still               # until the screen stops changing
- expect: settings          # compare with tests/screens/settings.png
  tolerance: 8
- swipe: [200, 140, 20, 140]
- button: 0
- gone: Saving...
- expect: home
```

```sh
tapsight run flows/                    # every .yaml and .yml file in the folder
tapsight run flows/wifi.yaml --save-goldens   # first run: save the reference pictures
```

Each step prints `ok` or `FAIL` with its line number. A file stops at its
first failing step, the next file still runs, and the command exits 1 if any
flow failed. A failed `expect` writes `tapsight-diffs/<flow>-<name>-diff.png`
(differences in magenta) and `-actual.png` (change the folder with
`--diffs`). Reference pictures live in `tests/screens` unless you pass
`--goldens` or set `TAPSIGHT_GOLDENS`. Coding agents can run the same steps
with the MCP tool `run_flow`.

## Steps

| Step | Value | Options |
|---|---|---|
| `tap` | text of an object, or `[x, y]` | `kind` (e.g. `button`), `nth`, `ms` |
| `long_press` | text or `[x, y]` | `kind`, `nth`, `ms` (default 800) |
| `swipe` | `[x1, y1, x2, y2]` | `ms` |
| `type` | text to type into the focused field | `enter: true` |
| `key` | `enter`, `backspace`, `tab`, `shift+tab`, `esc`, `delete`, `up`, `down`, `left`, `right`, `home`, `end` | `times` |
| `button` | index of a physical button | `ms` |
| `wait` | `still`, or seconds | `timeout` (for still, default 5) |
| `see` | text that must appear | `timeout` (default 5), `kind` |
| `gone` | text that must go away | `timeout` (default 5), `kind` |
| `expect` | name of a reference picture | `tolerance` (0-255 per colour), `max_diff` (percent of pixels), `ignore` (list of `[x, y, w, h]`), `timeout` |
| `shot` | file to save the screen to | `region: [x, y, w, h]` |

Steps that use text (`tap: Settings`, `see`, `gone`) need an LVGL app or
firmware that lists its objects (`Tapsight.setUiWalker()`). Text matches the
exact text first, then the same text in any case, then text that contains it.
`type` and `key` need firmware 0.3 or newer.

## The format

tapsight reads a small part of YAML itself, so nothing else needs installing:

- the file is a list of steps, each `- action: value`;
- options go on lines indented under their step, `key: value`;
- values are numbers, text (quoted or not), `true`/`false`, `[a, b]` lists and
  `{key: value}` maps;
- `#` starts a comment, except inside quotes;
- in double quotes, `\n`, `\t`, `\b` and `\\` work as in most languages.

Unlike full YAML, `Yes`, `No`, `On` and `Off` stay text, because buttons say
them. Quote text that starts with `[`, `{` or a quote mark.

There's an example for the LVGL demo in
[examples/platformio/waveshare_s3_169_lvgl/flows](../examples/platformio/waveshare_s3_169_lvgl/flows).

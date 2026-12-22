"""UI flows: a short YAML file of steps, run against the device.

    - tap: Settings             # the object that shows this text (LVGL)
    - tap: [120, 200]           # or a point
    - wait: still               # until the screen stops changing (or seconds: 0.5)
    - see: Wi-Fi                # waits up to 5 s for this text on screen
    - tap: Wi-Fi password
    - type: my-wifi
    - key: enter
    - expect: settings          # compare with tests/screens/settings.png
      tolerance: 8
    - swipe: [200, 140, 20, 140]
    - button: 0
    - gone: Saving...
    - expect: home

`tapsight run flows/` runs each file, prints one line per step and stops a
file at its first failing step. The format is a small part of YAML, read
without any extra package: a list of `- action: value` items, where a step
may have more `key: value` lines indented under it. Values are numbers,
text (quoted or not), true/false, `[a, b]` lists and `{k: v}` maps. Unlike
full YAML, Yes, No, On and Off stay text, because buttons say them.
"""

from __future__ import annotations

import glob
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .compare import golden_path
from .device import Device, TapsightError


class FlowError(Exception):
    """The flow file can't be read."""


@dataclass
class Step:
    action: str
    value: Any
    options: Dict[str, Any] = field(default_factory=dict)
    line: int = 0

    def describe(self) -> str:
        v = self.value
        if isinstance(v, list):
            v = ", ".join(str(x) for x in v)
        return "%s %s" % (self.action, v) if v not in (None, "") else self.action


# ---- reading ---------------------------------------------------------------


def _strip_comment(text: str) -> str:
    quote = None
    for i, ch in enumerate(text):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#" and (i == 0 or text[i - 1] in " \t"):
            return text[:i].rstrip()
    return text.rstrip()


def _split_top(text: str, sep: str = ",") -> List[str]:
    """Splits on sep outside quotes and brackets."""
    out, depth, quote, cur = [], 0, None, ""
    for ch in text:
        if quote:
            cur += ch
            if ch == quote:
                quote = None
            continue
        if ch in "\"'":
            quote = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        elif ch == sep and depth == 0:
            out.append(cur)
            cur = ""
            continue
        cur += ch
    if cur.strip() or out:
        out.append(cur)
    return out


_NUM = re.compile(r"^[-+]?(\d+\.?\d*|\.\d+)$")


def parse_value(text: str, line: int = 0) -> Any:
    t = text.strip()
    if t == "":
        return None
    if t[0] in "\"'":
        if len(t) < 2 or t[-1] != t[0]:
            raise FlowError("line %d: a quote is not closed: %s" % (line, t))
        body = t[1:-1]
        if t[0] == '"':
            body = (
                body.replace("\\\\", "\0").replace('\\"', '"').replace("\\n", "\n").replace("\\t", "\t").replace("\\b", "\b")
            ).replace("\0", "\\")
        else:
            body = body.replace("''", "'")
        return body
    if t[0] == "[":
        if t[-1] != "]":
            raise FlowError("line %d: a list is not closed: %s" % (line, t))
        return [parse_value(p, line) for p in _split_top(t[1:-1])]
    if t[0] == "{":
        if t[-1] != "}":
            raise FlowError("line %d: a map is not closed: %s" % (line, t))
        out = {}
        for part in _split_top(t[1:-1]):
            k, sep, v = part.partition(":")
            if not sep or not k.strip():
                raise FlowError("line %d: expected key: value inside {}: %s" % (line, part.strip()))
            out[k.strip()] = parse_value(v, line)
        return out
    low = t.lower()
    # Only true and false: buttons labelled Yes, No, On and Off stay text.
    if low == "true":
        return True
    if low == "false":
        return False
    if low in ("null", "~"):
        return None
    if _NUM.match(t):
        return float(t) if "." in t else int(t)
    return t


def _key_value(text: str, line: int) -> Tuple[str, Any]:
    m = re.match(r"^([A-Za-z_][\w-]*)\s*:(\s+(.*))?$", text)
    if not m:
        raise FlowError("line %d: expected 'action: value', got: %s" % (line, text))
    return m.group(1).replace("-", "_"), parse_value(m.group(3) or "", line)


def parse_flow(text: str) -> List[Step]:
    steps: List[Step] = []
    item_indent: Optional[int] = None
    for n, raw in enumerate(text.splitlines(), 1):
        if raw.strip() in ("---", "..."):
            continue
        line = _strip_comment(raw.replace("\t", "    "))
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        body = line.strip()
        if body.startswith("- ") or body == "-":
            if item_indent is not None and indent != item_indent:
                raise FlowError("line %d: steps must line up under each other" % n)
            item_indent = indent
            rest = body[1:].strip()
            if not rest:
                raise FlowError("line %d: an empty step" % n)
            action, value = _key_value(rest, n)
            steps.append(Step(action, value, {}, n))
        else:
            if not steps or indent <= (item_indent or 0):
                raise FlowError("line %d: a flow is a list of steps, each starting with '- ': %s" % (n, body))
            k, v = _key_value(body, n)
            steps[-1].options[k] = v
    for s in steps:
        if s.action not in ACTIONS:
            raise FlowError("line %d: unknown step '%s'; steps are: %s" % (s.line, s.action, ", ".join(sorted(ACTIONS))))
    return steps


def load_flow(path: str) -> List[Step]:
    with open(path, encoding="utf-8") as f:
        return parse_flow(f.read())


def flow_files(paths: Sequence[str]) -> List[str]:
    """Files to run: each path as given, a folder's *.yaml and *.yml files, or a glob."""
    out: List[str] = []
    for p in paths:
        if os.path.isdir(p):
            out += sorted(glob.glob(os.path.join(p, "*.yaml")) + glob.glob(os.path.join(p, "*.yml")))
        elif any(c in p for c in "*?["):
            out += sorted(glob.glob(p))
        else:
            out.append(p)
    if not out:
        raise FlowError("no flow files found in: %s" % ", ".join(paths))
    return out


# ---- running ---------------------------------------------------------------


@dataclass
class StepResult:
    step: Step
    ok: bool
    message: str = ""
    seconds: float = 0.0
    diff_path: str = ""


@dataclass
class FlowResult:
    name: str
    steps: List[StepResult]
    error: str = ""  # the file couldn't be read

    @property
    def ok(self) -> bool:
        return not self.error and all(s.ok for s in self.steps)


class StepFailed(Exception):
    def __init__(self, message: str, diff_path: str = "") -> None:
        super().__init__(message)
        self.diff_path = diff_path


def _point(value: Any, what: str) -> Tuple[int, int]:
    if isinstance(value, list) and len(value) == 2 and all(isinstance(v, (int, float)) for v in value):
        return int(value[0]), int(value[1])
    raise StepFailed("%s needs [x, y] or the text of an object, got %r" % (what, value))


def _texts(d: Device) -> List[str]:
    return [o.text for o in d.objects() if o.text]


def _wait_for_text(d: Device, text: str, present: bool, timeout: float, kind: Optional[str]) -> None:
    deadline = time.monotonic() + timeout
    while True:
        found = bool(d.find(text, kind=kind))
        if found == present:
            return
        if time.monotonic() >= deadline:
            if present:
                shown = sorted(set(_texts(d)))
                raise StepFailed(
                    "%r never showed up in %.1f s%s"
                    % (text, timeout, "; on screen: " + ", ".join(repr(t) for t in shown[:15]) if shown else "")
                )
            raise StepFailed("%r was still on screen after %.1f s" % (text, timeout))
        time.sleep(0.2)


def run_step(d: Device, s: Step, goldens: Optional[str], diffs: str, save_goldens: bool, flow_name: str) -> str:
    """Runs one step; returns a short note, or raises StepFailed."""
    a, v, o = s.action, s.value, s.options
    kind = o.get("kind")
    try:
        if a in ("tap", "long_press"):
            ms = int(o.get("ms", 0))
            if isinstance(v, str):
                if a == "tap":
                    hit = d.tap_text(v, kind=kind, nth=int(o.get("nth", 0)), duration_ms=ms)
                else:
                    hits = d.find(v, kind=kind)
                    if not hits:
                        raise StepFailed("nothing on screen shows %r" % v)
                    hit = hits[int(o.get("nth", 0))]
                    d.long_press(*hit.center, duration_ms=ms or 800)
                return "at %d,%d" % hit.center
            x, y = _point(v, a)
            (d.tap if a == "tap" else d.long_press)(x, y, ms)
            return ""
        if a == "swipe":
            if not (isinstance(v, list) and len(v) == 4):
                raise StepFailed("swipe needs [x1, y1, x2, y2]")
            d.swipe(*(int(x) for x in v), duration_ms=int(o.get("ms", 0)))
            return ""
        if a == "type":
            d.type_text(str(v) + ("\n" if o.get("enter") else ""))
            return ""
        if a == "key":
            d.press_key(str(v), int(o.get("times", 1)))
            return ""
        if a == "button":
            d.press_button(int(v or 0), int(o.get("ms", 0)))
            return ""
        if a == "wait":
            if v in (None, "still"):
                d.wait_until_still(timeout=float(o.get("timeout", 5.0)))
            elif isinstance(v, (int, float)):
                time.sleep(float(v))
            else:
                raise StepFailed("wait takes 'still' or a number of seconds, got %r" % v)
            return ""
        if a in ("see", "gone"):
            if not isinstance(v, str) or not v:
                raise StepFailed("%s needs the text to look for" % a)
            _wait_for_text(d, v, a == "see", float(o.get("timeout", 5.0)), kind)
            return ""
        if a == "shot":
            region = o.get("region")
            f = d.screenshot(region=tuple(region) if region else None)
            path = str(v) if v else "%s-%d.png" % (flow_name, s.line)
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            f.save_png(path)
            return "saved " + path
        if a == "expect":
            name = str(v)
            frame = d.wait_until_still(timeout=float(o.get("timeout", 5.0)))
            if save_goldens:
                return "saved " + frame.save_golden(name, goldens)
            if not os.path.exists(golden_path(name, goldens)):
                raise StepFailed(
                    "no reference picture %s yet; run once with --save-goldens to make it" % golden_path(name, goldens)
                )
            ignore = [tuple(int(x) for x in r) for r in (o.get("ignore") or [])]
            r = frame.compare(name, int(o.get("tolerance", 0)), float(o.get("max_diff", 0.0)) / 100.0, ignore, goldens)
            if r.match:
                return r.summary()
            diff = ""
            if r.diff_png:
                os.makedirs(diffs, exist_ok=True)
                diff = os.path.join(diffs, "%s-%s-diff.png" % (flow_name, name))
                with open(diff, "wb") as fh:
                    fh.write(r.diff_png)
                with open(os.path.join(diffs, "%s-%s-actual.png" % (flow_name, name)), "wb") as fh:
                    fh.write(frame.png())
            raise StepFailed(r.summary(), diff)
    except TapsightError as e:
        raise StepFailed(str(e)) from e
    except (ValueError, TypeError, IndexError) as e:
        raise StepFailed("bad value in this step: %s" % e) from e
    raise StepFailed("unknown step %r" % a)


ACTIONS = {"tap", "long_press", "swipe", "type", "key", "button", "wait", "see", "gone", "shot", "expect"}


def run_flow(
    d: Device,
    steps: List[Step],
    name: str = "flow",
    goldens: Optional[str] = None,
    diffs: str = "tapsight-diffs",
    save_goldens: bool = False,
    on_step: Optional[Callable[[StepResult], None]] = None,
) -> FlowResult:
    """Runs the steps in order and stops at the first one that fails."""
    results: List[StepResult] = []
    for s in steps:
        t0 = time.monotonic()
        try:
            note = run_step(d, s, goldens, diffs, save_goldens, name)
            r = StepResult(s, True, note, time.monotonic() - t0)
        except StepFailed as e:
            r = StepResult(s, False, str(e), time.monotonic() - t0, e.diff_path)
        results.append(r)
        if on_step:
            on_step(r)
        if not r.ok:
            break
    return FlowResult(name, results)


def format_step(r: StepResult) -> str:
    head = "  %-4s line %-3d %s" % ("ok" if r.ok else "FAIL", r.step.line, r.step.describe())
    if r.message:
        head += "  (" + r.message + ")" if r.ok else "\n         " + r.message
    if r.diff_path:
        head += "\n         diff picture: " + r.diff_path
    return head

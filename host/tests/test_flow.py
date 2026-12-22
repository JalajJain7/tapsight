"""Flow files: the YAML subset, and running flows against the simulator."""

import pytest

from tapsight import Device
from tapsight.flow import FlowError, flow_files, parse_flow, parse_value, run_flow

FLOW = """\
# the sample app
---
- tap: Tap me          # by its text
- see: "Taps: 1"
- tap: [100, 120]
- see: 'Taps: 2'
  timeout: 2
- tap: [100, 215]      # the text field
- type: "caf\\u00e9"
- type: Wi-Fi
  enter: true
- wait: still
- expect: blue
  tolerance: 4
- gone: Taps: 1
- button: 0
- see: {kind: label}
"""


def test_values():
    assert parse_value("12") == 12 and parse_value("-1.5") == -1.5
    assert parse_value("[1, 2, [3, 4]]") == [1, 2, [3, 4]]
    assert parse_value('{a: 1, b: "x, y"}') == {"a": 1, "b": "x, y"}
    assert parse_value('"a # b\\n"') == "a # b\n"
    assert parse_value("'it''s'") == "it's"
    assert parse_value("true") is True and parse_value("Settings") == "Settings"
    assert parse_value("Off") == "Off" and parse_value("yes") == "yes"
    with pytest.raises(FlowError):
        parse_value('"open')


def test_parse():
    steps = parse_flow(FLOW)
    assert [s.action for s in steps][:4] == ["tap", "see", "tap", "see"]
    assert steps[0].value == "Tap me" and steps[0].line == 3
    assert steps[2].value == [100, 120]
    assert steps[3].options == {"timeout": 2}
    assert steps[6].options == {"enter": True}
    assert steps[9].value == "Taps: 1"  # a colon inside plain text is fine
    with pytest.raises(FlowError, match="unknown step 'clik'"):
        parse_flow("- clik: 1\n")
    with pytest.raises(FlowError, match="each starting with"):
        parse_flow("tap: [1, 2]\n")
    with pytest.raises(FlowError, match="line up"):
        parse_flow("- tap: a\n  - tap: b\n")


def test_flow_files(tmp_path):
    (tmp_path / "a.yaml").write_text("- wait: 0\n")
    (tmp_path / "b.yml").write_text("- wait: 0\n")
    (tmp_path / "c.txt").write_text("")
    assert [p.split("/")[-1] for p in flow_files([str(tmp_path)])] == ["a.yaml", "b.yml"]
    with pytest.raises(FlowError):
        flow_files([str(tmp_path / "*.json")])


def test_run_against_the_simulator(sim_port, tmp_path):
    flow = FLOW.replace('"caf\\u00e9"', '"caf\u00e9"').replace("- see: {kind: label}\n", "- see: \"Taps: 0\"\n")
    steps = parse_flow(flow)
    goldens = str(tmp_path / "screens")
    with Device(sim_port) as d:
        # first run saves the reference picture
        r = run_flow(d, steps, "sample", goldens, str(tmp_path / "diffs"), save_goldens=True)
        assert r.ok, [s.message for s in r.steps]
        assert (tmp_path / "screens" / "blue.png").exists()
        assert d.find("Wi-Fi", kind="textarea")[0].text == "caf\u00e9Wi-Fi"
    with Device(sim_port) as d:
        # the button reset the counter; a second run compares and passes
        steps2 = parse_flow("- tap: [100, 215]\n- key: backspace\n  times: 9\n" + flow)
        r = run_flow(d, steps2, "sample", goldens, str(tmp_path / "diffs"))
        assert r.ok, [s.message for s in r.steps]


def test_failures_stop_the_flow(sim_port, tmp_path):
    goldens = str(tmp_path / "screens")
    with Device(sim_port) as d:
        run_flow(d, parse_flow("- expect: start\n"), "x", goldens, save_goldens=True)
        steps = parse_flow("- tap: Tap me\n- expect: start\n- tap: Tap me\n")
        r = run_flow(d, steps, "x", goldens, str(tmp_path / "diffs"))
        assert not r.ok and len(r.steps) == 2
        assert "differs" in r.steps[1].message and r.steps[1].diff_path.endswith("x-start-diff.png")
        assert (tmp_path / "diffs" / "x-start-actual.png").exists()
        r = run_flow(d, parse_flow("- see: Nowhere\n  timeout: 0.3\n"), "x", goldens)
        assert not r.ok and "never showed up" in r.steps[0].message and "Tap me" in r.steps[0].message
        r = run_flow(d, parse_flow("- expect: missing\n"), "x", goldens)
        assert "--save-goldens" in r.steps[0].message
        r = run_flow(d, parse_flow("- tap: Off\n"), "x", goldens)
        assert "disabled" in r.steps[0].message


def test_run_command(sim_port, tmp_path, capsys):
    from tapsight.cli import main

    flows = tmp_path / "flows"
    flows.mkdir()
    (flows / "good.yaml").write_text("- tap: Tap me\n- see: Taps\n")
    (flows / "bad.yaml").write_text("- see: Nowhere\n  timeout: 0.2\n- tap: Tap me\n")
    rc = main(["run", "-p", sim_port, str(flows), "--goldens", str(tmp_path / "screens")])
    out = capsys.readouterr().out
    assert rc == 1
    assert "ok   line 1   tap Tap me" in out and "FAIL line 1   see Nowhere" in out
    assert "stopped: 1 later step(s) not run" in out and "1 of 2 flow(s) passed" in out
    assert main(["run", "-p", sim_port, str(flows / "good.yaml")]) == 0


def test_mcp_run_flow(sim_port, tmp_path):
    import asyncio

    mcp_server = pytest.importorskip("tapsight.mcp_server")

    async def go():
        server = mcp_server.build_server(sim_port, goldens=str(tmp_path))
        out = str(await server.call_tool("run_flow", {"flow": "- tap: Tap me\n- see: Taps\n"}))
        assert "ok   line 1" in out and "passed" in out
        path = tmp_path / "f.yaml"
        path.write_text("- see: Nowhere\n  timeout: 0.2\n- tap: Tap me\n")
        out = str(await server.call_tool("run_flow", {"flow": str(path)}))
        assert "FAIL line 1" in out and "stopped: 1 later step" in out and "failed" in out
        out = str(await server.call_tool("run_flow", {"flow": "- clik: 1\n"}))
        assert "can't read the flow" in out

    asyncio.run(go())

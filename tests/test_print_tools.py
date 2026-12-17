"""The print evidence tools (#208): tools/print_fixture_pages.py renders the two
evidence fixtures, and tools/print_pages.mjs prints and measures pages in Chrome.

The Chrome leg is opt-in (GANTRY_CHROME): it is evidence support, not a gate.
"""

import csv
import os
import re
import subprocess
from pathlib import Path

import pytest

import print_fixture_pages as pfp
from page_script.harness import find_node

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "print_pages.mjs"
USAGE = ("usage: node tools/print_pages.mjs --chrome PATH --out DIR [--state REQ] [--pin KEY] [--dark] "
         "[--no-script] PAGE.html...")
HEADER = ["page", "variant", "orientation", "pdf_pages", "figure", "width_px", "height_px", "rendered_px",
          "scale_pct", "min_text_px", "min_text_pt"]


@pytest.fixture
def node_only():
    """Node on PATH, without jsdom: these tests run the tool's own checks, not a page."""
    found = find_node()
    if found is None:
        pytest.skip("Node is not on PATH")
    return found


def run_tool(node, *args):
    return subprocess.run([node, str(TOOL), *map(str, args)], capture_output=True, text=True, encoding="utf-8",
                          timeout=300)


def net_size(path):
    return pfp.net_size(path.read_bytes().decode("utf-8"))


def test_fixture_pages_written(tmp_path, capsys):
    assert pfp.main(["--out", str(tmp_path)]) == 0
    wide, tall = tmp_path / "print_wide.html", tmp_path / "print_tall.html"
    assert wide.is_file() and tall.is_file()
    assert net_size(wide)[0] == 3612 and net_size(tall)[0] == 2082
    assert capsys.readouterr().out.splitlines() == [
        f"print_wide.html: network 3612 x {net_size(wide)[1]} px",
        f"print_tall.html: network 2082 x {net_size(tall)[1]} px",
    ]


def test_fixture_pages_usage(capsys):
    with pytest.raises(SystemExit) as stop:
        pfp.main([])
    assert stop.value.code == 2


def test_print_pages_usage(node_only):
    for args in ((), ("--no-script", "--state", "X", "--chrome", "c", "--out", "o", "p.html")):
        done = run_tool(node_only, *args)
        assert done.returncode == 2 and done.stderr.startswith(USAGE), (args, done.stderr)


def test_print_pages_missing_chrome(node_only, tmp_path):
    done = run_tool(node_only, "--chrome", tmp_path / "none.exe", "--out", tmp_path, tmp_path / "p.html")
    assert done.returncode == 2 and done.stderr.startswith("print_pages: chrome not found: "), done.stderr


def test_print_pages_never_builds_page_code():
    """A value from the command line reaches the page as a call argument, never pasted into
    script source: every expression the tool evaluates is a constant (#208, CodeQL)."""
    source = TOOL.read_text(encoding="utf-8")
    calls = re.findall(r'(?<!function )\bevaluate\(cdp, sessionId, ("[^"]*"|`[^`]*`|\w+)\)', source)
    assert calls and len(calls) == source.count("evaluate(cdp, sessionId, ") - 1
    for arg in calls:
        if re.fullmatch(r"[A-Z_]+", arg):
            arg = re.search(rf"const {arg} = (`[^`]*`)", source).group(1)
        assert arg[0] in "\"`" and "${" not in arg, arg


def test_print_pages_prints_and_measures(node_only, tmp_path):
    chrome = os.environ.get("GANTRY_CHROME", "")
    if not chrome or not Path(chrome).is_file():
        pytest.skip("set GANTRY_CHROME to a Chrome executable to print the evidence pages")
    assert pfp.main(["--out", str(tmp_path)]) == 0
    page, out = tmp_path / "print_wide.html", tmp_path / "out"
    for _ in range(2):
        done = run_tool(node_only, "--chrome", chrome, "--out", out, page)
        assert done.returncode == 0, done.stderr
        assert done.stdout.startswith("chrome: ")
    for orientation in ("portrait", "landscape"):
        assert (out / f"print_wide-plain-{orientation}.pdf").read_bytes().startswith(b"%PDF-")
    lines = (out / "print-summary.tsv").read_text(encoding="utf-8").splitlines()
    rows = list(csv.reader(lines, delimiter="\t"))
    assert rows[0] == HEADER and rows.count(HEADER) == 1 and len(rows) == 1 + 8
    nets = {r[2]: dict(zip(HEADER, r)) for r in rows[1:] if r[4] == "network"}
    for orientation, rendered, scale in (("portrait", 739, 20.5), ("landscape", 979, 27.1)):
        net = nets[orientation]
        assert int(net["width_px"]) == 3612
        assert abs(float(net["rendered_px"]) - rendered) <= 1, net
        assert abs(float(net["scale_pct"]) - scale) <= 0.2, net
        expected = float(net["min_text_px"]) * float(net["scale_pct"]) * 0.0075
        assert abs(float(net["min_text_pt"]) - expected) <= 0.01, net
    dark = run_tool(node_only, "--chrome", chrome, "--out", out, "--dark", page)
    assert dark.returncode == 0, dark.stderr
    assert "emulation: dark portrait prefers-color-scheme=dark" in dark.stdout.splitlines()
    assert "emulation: dark landscape prefers-color-scheme=dark" in dark.stdout.splitlines()
    pin = run_tool(node_only, "--chrome", chrome, "--out", out, "--pin", "Issue-2", page)
    assert pin.returncode == 0, pin.stderr
    assert (out / "print_wide-pin-landscape.pdf").read_bytes().startswith(b"%PDF-")
    odd = 'No"Such\\Leaf'
    missing = run_tool(node_only, "--chrome", chrome, "--out", out, "--pin", odd, page)
    assert missing.returncode == 1 and missing.stderr.startswith("print_pages: no element "), missing.stderr

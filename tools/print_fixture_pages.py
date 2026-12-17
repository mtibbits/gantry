"""Write the print evidence's fixture pages (#208).

    python3 tools/print_fixture_pages.py --out DIR

Renders the worksite pages of the two print fixtures in the committed
tests/fixtures/portfolio/written.json: print_wide (a 3,612 px wide network)
and print_tall (2,082 x 5,268 px). Writes DIR/print_wide.html and
DIR/print_tall.html, each a self-contained page, and prints one line per page:
`<file>: network <W> x <H> px`. tools/print_pages.mjs prints them.

Exit 0 done; 2 a usage error. docs/worksite-page.md#printing states the rules.
"""

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _path in (ROOT, ROOT / "tools"):  # tools/ too: `python -P` leaves it off
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import sample_portfolio  # noqa: E402
from gantry.config import KEYS  # noqa: E402
from gantry.portfolio_json import map_document  # noqa: E402
from gantry.views.worksite import render_page  # noqa: E402

PAGES = ("print_wide", "print_tall")
NET_SVG = re.compile(r'<svg class="net\b[^"]*"[^>]*?\bwidth="(\d+)"[^>]*?\bheight="(\d+)"')


def net_size(page):
    """The network figure's width and height attributes, in px."""
    (size,) = NET_SVG.findall(page)
    return tuple(int(v) for v in size)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="print_fixture_pages", description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True, type=Path, help="the folder the pages are written to")
    args = parser.parse_args(argv)
    unit = next(key.default for key in KEYS if key.name == "default_unit_hours")
    projects = {p.name: p for p in map_document(sample_portfolio.written_doc()).projects}
    args.out.mkdir(parents=True, exist_ok=True)
    for name in PAGES:
        page = render_page(name, projects[name].data, default_unit_hours=unit)
        (args.out / f"{name}.html").write_bytes(page.encode("utf-8"))
        width, height = net_size(page)
        print(f"{name}.html: network {width} x {height} px")
    return 0


if __name__ == "__main__":
    sys.exit(main())

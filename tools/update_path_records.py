"""Write the path-records golden from the current code (#136).

    python3 tools/update_path_records.py [--check]

The golden, tests/fixtures/path_records/records.json, holds what
tests/test_path_records.py's capture() reads from each page: every trace
row's key order, `path` and `threshold_path`, and every leaf's foreign texts,
on the sample installation (full and --site builds) and three fixtures. Its
`base` is the commit it was captured at.

--check writes nothing and says whether the capture matches the golden's cases.

Exit 0 done or matching; 1 a difference.
"""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _path in (ROOT, ROOT / "tools", ROOT / "tests"):  # tools/ too: `python -P` leaves it off
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from test_path_records import GOLDEN, capture  # noqa: E402


def dumps(doc) -> bytes:
    """The golden's bytes: LF JSON, one key per line."""
    return (json.dumps(doc, indent=1, ensure_ascii=False) + "\n").encode("utf-8")


def _head():
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, check=True, capture_output=True,
                          text=True).stdout.strip()


def run(check) -> int:
    with tempfile.TemporaryDirectory() as folder:
        cases = capture(Path(folder))
    if check:
        same = GOLDEN.is_file() and json.loads(GOLDEN.read_text(encoding="utf-8"))["cases"] == cases
        print(f"update_path_records: {len(cases)} cases {'match' if same else 'differ'}")
        return 0 if same else 1
    GOLDEN.parent.mkdir(parents=True, exist_ok=True)
    GOLDEN.write_bytes(dumps({"base": _head(), "cases": cases}))
    print(f"update_path_records: wrote {len(cases)} cases")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="update_path_records", description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    return run(parser.parse_args(argv).check)


if __name__ == "__main__":
    sys.exit(main())

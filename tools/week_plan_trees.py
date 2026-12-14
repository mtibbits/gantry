"""Make tests/fixtures/week_plan/trees.json with devagent's own aggregator (#206).

    python3 tools/week_plan_trees.py [--devagent DIR] [--check]

The file holds devagent's reading of every fixture tree the planner tests
install: the 14 tests/fixtures/week_plan/*/gantry.toml folders, then
tests/fixtures/capacity/install and install_dep. Each tree is read by
scripts/portfolio.sh of the devagent checkout --devagent (default:
GANTRY_DEVAGENT_DIR), run through tools/sample_portfolio.py on a byte copy of
the tree with its devagent.toml as the devagent config. Per tree (keyed by its
path under tests/fixtures) the file keeps each project's status, reason and
nodes in NODE_KEYS, and the parse_report less its actuals_unavailable entries
(#213: their messages would carry the throwaway devagent home's absolute
path). It adds the pin (tests/devagent.pin) and the sha256 of each tree's
devagent.toml and WBS.md files. Those are not every file the aggregator reads:
issue folders are not hashed, and the gated test that runs --check is the
guard there. The file has one node or report entry per line; never edit it by
hand, re-run this instead.

--check writes nothing: it regenerates the file and prints one line when it
differs or is missing. The tool is for Linux, where CI checks the fixtures
(macOS is untested; not Windows). It imports nothing from gantry.
docs/devagent-formats.md#fixtures-and-the-contract-test says when to run it.

Exit 0 done; 1 the aggregator failed, a scratch path would reach the file, or
--check found a difference; 2 a usage error, no bash, or --devagent is not a
devagent checkout at the pinned release.
"""

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "tools") not in sys.path:  # `python -P` leaves the script's folder off
    sys.path.insert(0, str(ROOT / "tools"))

import sample_portfolio as sp  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
TREES = FIXTURES / "week_plan" / "trees.json"
NODE_KEYS = ("id", "parent", "text", "state", "glyph", "source_line", "issue", "meta")
ACTUALS_KIND = sp.ACTUALS_KIND
PROG = "week_plan_trees"


def trees(fixtures=None) -> list[Path]:
    """The trees, in the file's order: the week_plan folders sorted, then capacity's install and install_dep."""
    fixtures = FIXTURES if fixtures is None else fixtures
    return sorted(p.parent for p in (fixtures / "week_plan").glob("*/gantry.toml")) + [
        fixtures / "capacity" / "install", fixtures / "capacity" / "install_dep"]


def tree_inputs(fixtures=None) -> dict[str, str]:
    """{path under `fixtures`: sha256} of each tree's devagent.toml and WBS.md files, in tree order."""
    fixtures = FIXTURES if fixtures is None else fixtures
    inputs = {}
    for tree in trees(fixtures):
        for f in [tree / "devagent.toml", *sorted(tree.rglob("WBS.md"))]:
            inputs[f.relative_to(fixtures).as_posix()] = hashlib.sha256(f.read_bytes()).hexdigest()
    return inputs


def reading(devagent, tree) -> dict:
    """devagent's reading of `tree`, run on a byte copy of it: its projects in the file's shape and the
    parse_report less the actuals_unavailable entries. Refused when the scratch path would reach the file."""
    with tempfile.TemporaryDirectory(prefix="week-plan-trees-") as scratch:
        cwd = Path(scratch) / tree.name
        shutil.copytree(tree, cwd)
        da = cwd / "da"
        (da / "home").mkdir(parents=True)
        shutil.copyfile(cwd / "devagent.toml", da / "config.toml")
        doc = json.loads(sp.run_aggregator(devagent, cwd, da).read_bytes().decode("utf-8"))
        result = {"projects": [{"project": p["project"], "status": p["status"], "status_reason": p["status_reason"],
                                "nodes": [{k: n[k] for k in NODE_KEYS} for n in p["nodes"]]}
                               for p in doc["projects"]],
                  # #213: at schema 1.3 devagent writes one actuals_unavailable entry per project when its
                  # home has no usable actuals.json, as here; the message starts with the throwaway home's
                  # absolute path. The entry belongs to the document's actuals wiring, not to a tree's WBS
                  # texts, and the build-side documents made from this file have no actuals key, so it is
                  # left out (tests/helpers_portfolio.py's _written_source leaves the kind out too).
                  "parse_report": [e for e in doc["parse_report"] if e["kind"] != ACTUALS_KIND]}
        # Compared as JSON writes it, so a path holding a quote or a backslash is found too.
        text = json.dumps(result, ensure_ascii=False)
        if any(json.dumps(form, ensure_ascii=False)[1:-1] in text for form in (scratch, sp.posix(scratch))):
            raise sp.Refused("a scratch path would reach trees.json")
    return result


def line(value):
    return json.dumps(value, ensure_ascii=False)


def render(pin, inputs, data) -> bytes:
    """The file's bytes; this exact line layout is the committed format."""
    out = ["{", f'  "pin": {line(pin)},', '  "inputs": {']
    out += [f"    {line(k)}: {line(v)}," for k, v in inputs.items()]
    out[-1] = out[-1].rstrip(",")
    out += ["  },", '  "trees": {']
    for i, (key, doc) in enumerate(data.items()):
        out.append(f"    {line(key)}: {{")
        out.append('      "projects": [')
        for j, p in enumerate(doc["projects"]):
            head = {k: p[k] for k in ("project", "status", "status_reason")}
            out.append(f"        {line(head)[:-1]}, \"nodes\": [")
            out += [f"          {line(n)}," for n in p["nodes"]]
            if p["nodes"]:
                out[-1] = out[-1].rstrip(",")
            out.append("        ]}" + ("," if j < len(doc["projects"]) - 1 else ""))
        out.append("      ],")
        out.append('      "parse_report": [')
        out += [f"        {line(e)}," for e in doc["parse_report"]]
        if doc["parse_report"]:
            out[-1] = out[-1].rstrip(",")
        out.append("      ]")
        out.append("    }" + ("," if i < len(data) - 1 else ""))
    out += ["  }", "}"]
    return ("\n".join(out) + "\n").encode("utf-8")


def made(devagent) -> tuple[bytes, int, int]:
    """(the file's bytes, tree count, input count) as devagent reads the trees now."""
    pin = sp.read_pin()
    inputs = tree_inputs()
    data = {tree.relative_to(FIXTURES).as_posix(): reading(devagent, tree) for tree in trees()}
    text = render(pin, inputs, data)
    if json.loads(text) != {"pin": pin, "inputs": inputs, "trees": data}:
        raise sp.Refused("trees.json would not read back as what was made")
    return text, len(data), len(inputs)


def run(devagent, check, target=None) -> int:
    target = TREES if target is None else target
    data, tree_count, input_count = made(devagent)
    counts = f"({tree_count} trees, {input_count} inputs)"
    if not check:
        target.write_bytes(data)
        print(f"{PROG}: wrote trees.json {counts}")
        return 0
    lines = sp.compare([("trees.json", target, data)], "differs from what devagent writes")
    for text in lines:
        print(f"{PROG}: {text}")
    if lines:
        return 1
    print(f"{PROG}: trees.json matches {counts}")
    return 0


def build_parser():
    parser = argparse.ArgumentParser(prog=PROG, description=__doc__.split("\n\n")[0])
    parser.add_argument("--devagent", help="a devagent checkout (default: GANTRY_DEVAGENT_DIR)")
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    return parser


def parse_args(argv=None):
    """The arguments; a usage error exits 2."""
    parser = build_parser()
    args = parser.parse_args(argv)
    # Read here, not at import: a test or a caller may set the variable later.
    args.devagent = args.devagent or os.environ.get("GANTRY_DEVAGENT_DIR")
    return parser, args


def main(argv=None):
    parser, args = parse_args(argv)
    if not args.devagent:
        parser.error("--devagent is required when GANTRY_DEVAGENT_DIR is not set")
    devagent = Path(os.path.abspath(args.devagent))
    try:
        sp.require_pinned(devagent)
        return run(devagent, args.check)
    except sp.Preflight as e:
        print(f"{PROG}: {e}", file=sys.stderr)
        return 2
    except sp.Refused as e:
        print(f"{PROG}: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

"""Every `uses:` in .github/workflows/ is pinned to a full commit SHA (#144).

The rule: each `uses` value is `owner/repo[/path]@<40 hex> # vX.Y.Z`, the form
the pages workflow already checks. The universe is every `*.yml` and `*.yaml`
file in .github/workflows/, so a workflow added later is covered without an
edit here. Each file is parsed with the pages workflow's reader, and every
`uses` key anywhere in the parsed tree (a step's or a job's) must pass that
workflow's `USES_RE`: this file has no second reader and no second pin form.
A `uses:` inside a `run:` value or a comment is not a key, so it is not read.

The trade: the reader reads a subset of YAML. A key it cannot read (quoted,
flow-mapping item, explicit `? uses`, escaped) makes the file unreadable, and
an unreadable file is a problem. Two forms the reader reads without raising
are refused here too, because it would misread them: a single-line value that
is a flow collection holding a mapping (the reader keeps `[{uses: ...}]` as an
opaque string), and a sequence dash followed by more than one space (the
reader takes the item's keys at the dash's column + 2). So the check fails
closed; a future workflow that uses such a construct is refused until the
reader grows. The UNREADABLE rows of `test_pin_check_flags` and the rows of
`test_pin_check_refuses_misread_forms` show it.
"""

import re
import shutil
from pathlib import Path

import pytest

from helpers_docs import markdown_text
from test_pages_workflow import SHA_LINE, USES_RE, Unreadable, _tree_difference, read_workflow
from test_samples import ROOT

WORKFLOWS = ROOT / ".github" / "workflows"

# A floor and a subset, never an equality: adding a workflow or a step needs no
# edit here; removing a known workflow, or a `uses:` step that takes the count
# below the floor, does.
KNOWN = {"commit-check.yml", "manifest-check.yml", "pages.yml", "quickstart.yml", "test.yml"}
USES_FLOOR = 12  # in KNOWN's order: 2 + 1 + 6 + 0 + 3

PROBLEM = "{name}: not pinned to a 40-character SHA with a # vX.Y.Z comment: uses: {value}"
UNREADABLE = "{name}: unreadable: {error}"
WIDE_DASH = re.compile(r"^[ \t]*-[ \t]{2,}\S", re.MULTILINE)


def _uses_values(node):
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "uses":
                yield value
            else:
                yield from _uses_values(value)
    elif isinstance(node, list):
        for item in node:
            yield from _uses_values(item)


def _flow_mappings(node):
    """Single-line values that are flow collections holding a mapping (`${{ }}` expressions aside)."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key != "uses":
                yield from _flow_mappings(value)
    elif isinstance(node, list):
        for item in node:
            yield from _flow_mappings(item)
    elif isinstance(node, str) and "\n" not in node:
        bare = node.replace("${{", "")
        if bare.startswith("{") or (bare.startswith("[") and "{" in bare):
            yield node


def _misread(text, tree):
    """Why the reader's tree cannot be trusted for this text, or None."""
    if (m := WIDE_DASH.search(text)):
        return f"a sequence dash followed by more than one space: {m.group(0).strip()!r}"
    if (flow := next(_flow_mappings(tree), None)) is not None:
        return f"a flow collection holding a mapping: {flow!r}"
    return None


def pin_problems(folder: Path) -> tuple[list[str], list[str], int]:
    """(problems, the sorted names of the files scanned, the count of `uses` keys read)."""
    files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix in (".yml", ".yaml"))
    problems, count = [], 0
    for path in files:
        text = path.read_bytes().decode("utf-8")
        try:
            tree = read_workflow(text)
        except Unreadable as e:
            problems.append(UNREADABLE.format(name=path.name, error=e))
            continue
        if (why := _misread(text, tree)):
            problems.append(UNREADABLE.format(name=path.name, error=why))
            continue
        for value in _uses_values(tree):
            count += 1
            if not USES_RE.match(f"uses: {value}"):
                problems.append(PROBLEM.format(name=path.name, value=value))
    return problems, [p.name for p in files], count


def assert_tree_pinned(folder):
    problems, scanned, count = pin_problems(folder)
    assert KNOWN <= set(scanned), f"scanned {scanned}, not every workflow in {sorted(KNOWN)}"
    assert count >= USES_FLOOR, f"{count} uses: lines, fewer than {USES_FLOOR}"
    assert problems == []


def test_every_workflow_uses_line_is_pinned():
    assert_tree_pinned(WORKFLOWS)


def test_tree_check_refuses_an_empty_folder(tmp_path):
    with pytest.raises(AssertionError, match="scanned"):
        assert_tree_pinned(tmp_path)


def test_tree_check_refuses_a_thin_folder(tmp_path):
    step = "jobs:\n  build:\n    runs-on: x\n    steps:\n      - uses: actions/checkout@" + "a" * 40 + " # v1.0.0\n"
    for name in KNOWN:
        (tmp_path / name).write_bytes(step.encode("utf-8"))
    with pytest.raises(AssertionError, match="fewer than"):
        assert_tree_pinned(tmp_path)


# --- planted controls on a copy of the real folder -------------------------------------------

EDITED = "manifest-check.yml"  # pinned before and after #144


def checkout_line(text):
    """The whole checkout line, indent and `- ` included."""
    return next(line for line in text.split("\n") if SHA_LINE.search(line))


def pin_of(line):
    """(sha, version) of a line checkout_line found, so already in the pin form."""
    return tuple(line.rsplit("@", 1)[1].split(" # "))


def on_line(new):
    """An edit replacing the checkout line with new(line, sha, version)."""
    def edit(text):
        line = checkout_line(text)
        return text.replace(line, new(line, *pin_of(line)), 1)
    return edit


def floating(text):
    return SHA_LINE.sub(r"\g<1>v4", text, 1)


def before_checkout(inserted):
    return on_line(lambda line, sha, version: inserted + "\n" + line)


def comment_on_a_plain_line(text):
    return text.replace("fetch-depth: 1\n", "fetch-depth: 1  # checkout uses: one commit\n", 1)


def edit_copy(tmp_path, edit):
    """Copy the workflows, edit the copy's manifest-check.yml; (before, after) pin_problems."""
    folder = tmp_path / "workflows"
    shutil.copytree(WORKFLOWS, folder)
    before = pin_problems(folder)
    target = folder / EDITED
    text = markdown_text(target)
    edited = edit(text)
    assert edited != text, "the edit changed nothing"
    target.write_bytes(edited.encode("utf-8"))
    return before, pin_problems(folder)


def checkout_v4(sha, version):
    return "actions/checkout@v4"


# id: (edit, the flagged uses value from (sha, version), or None for an unreadable file)
FLAGS = {
    "floating-tag": (floating, checkout_v4),
    "branch": (on_line(lambda line, sha, version: line.split("@")[0] + "@main"),
               lambda sha, version: "actions/checkout@main"),
    "short-sha": (on_line(lambda line, sha, version: line.replace(sha, sha[:7])),
                  lambda sha, version: f"actions/checkout@{sha[:7]} # {version}"),
    "sha-41": (on_line(lambda line, sha, version: line.replace(sha, sha + "0")),
               lambda sha, version: f"actions/checkout@{sha}0 # {version}"),
    "no-version": (on_line(lambda line, sha, version: line.replace(f" # {version}", "")),
                   lambda sha, version: f"actions/checkout@{sha}"),
    "major-only-version": (on_line(lambda line, sha, version: line.replace(f" # {version}", " # " + version.split(".")[0])),
                           lambda sha, version: f"actions/checkout@{sha} # {version.split('.')[0]}"),
    "quoted-value": (on_line(lambda *_: '      - uses: "actions/checkout@v4"'),
                     lambda sha, version: '"actions/checkout@v4"'),
    "name-first-step": (on_line(lambda *_: "      - name: Check out\n        uses: actions/checkout@v4"), checkout_v4),
    "local-action": (on_line(lambda *_: "      - uses: ./.github/actions/setup"),
                     lambda sha, version: "./.github/actions/setup"),
    "docker": (on_line(lambda *_: "      - uses: docker://alpine:3.20"),
               lambda sha, version: "docker://alpine:3.20"),
    "reusable-workflow": (lambda t: t.replace("\njobs:\n", "\njobs:\n  reuse:\n    uses: octo-org/ci/.github/workflows/ci.yml@main\n", 1),
                          lambda sha, version: "octo-org/ci/.github/workflows/ci.yml@main"),
    "crlf": (lambda t: floating(t).replace("\n", "\r\n"), checkout_v4),
    "quoted-key": (on_line(lambda *_: '      - "uses": actions/checkout@v4'), None),
    "flow-mapping": (on_line(lambda *_: "      - {uses: actions/checkout@v4}"), None),
    "explicit-key": (on_line(lambda *_: "      - ? uses\n        : actions/checkout@v4"), None),
    "escaped-key": (on_line(lambda *_: '      - "u\\x73es": actions/checkout@v4'), None),
}


@pytest.mark.parametrize("row", FLAGS)
def test_pin_check_flags(tmp_path, row):
    edit, value = FLAGS[row]
    sha, version = pin_of(checkout_line(markdown_text(WORKFLOWS / EDITED)))
    (problems, _, count), (after, _, after_count) = edit_copy(tmp_path, edit)
    added = set(after) - set(problems)
    if value is None:
        [problem] = added
        assert problem.startswith(f"{EDITED}: unreadable: not a key"), problem
    else:
        assert added == {PROBLEM.format(name=EDITED, value=value(sha, version))}
        assert after_count >= count


def test_pin_check_scans_every_yaml_file(tmp_path):
    folder = tmp_path / "workflows"
    shutil.copytree(WORKFLOWS, folder)
    problems, _, _ = pin_problems(folder)
    (folder / "extra.yaml").write_bytes(
        b"jobs:\n  build:\n    runs-on: x\n    steps:\n      - uses: actions/checkout@v4\n")
    after, scanned, _ = pin_problems(folder)
    assert "extra.yaml" in scanned
    assert set(after) - set(problems) == {PROBLEM.format(name="extra.yaml", value="actions/checkout@v4")}


# id: an edit the check must not flag
IGNORES = {
    "commented-out": before_checkout("      # - uses: actions/checkout@v4"),
    "word-ending-in-uses": before_checkout("      - run: |\n          echo refuses: none"),
    "uses-in-run-value": before_checkout("      - run: |\n          echo this step uses: nothing"),
    "expression-in-list": before_checkout("      - run: echo\n        env:\n          OS: ${{ matrix.os }}"),
    "uses-in-trailing-comment": comment_on_a_plain_line,
}


# id: a whole workflow GitHub reads with a floating `uses`, which the reader would misread
MISREAD = {
    "flow-steps": "jobs:\n  build:\n    runs-on: x\n    steps: [{uses: actions/checkout@v4}]\n",
    "flow-job": "jobs:\n  reuse: {uses: octo-org/ci/.github/workflows/ci.yml@main}\n",
    "flow-jobs": "on: [pull_request]\njobs: {build: {runs-on: x, steps: [{uses: actions/checkout@v4}]}}\n",
    "flow-escaped-key": 'jobs:\n  build:\n    runs-on: x\n    steps: [{"u\\x73es": actions/checkout@v4}]\n',
    "wide-dash": "jobs:\n  build:\n    runs-on: x\n    steps:\n      -   name: |\n            Check out\n          uses: actions/checkout@v4\n",
}


@pytest.mark.parametrize("row", MISREAD)
def test_pin_check_refuses_misread_forms(tmp_path, row):
    folder = tmp_path / "workflows"
    shutil.copytree(WORKFLOWS, folder)
    before = pin_problems(folder)
    (folder / "probe.yml").write_bytes(MISREAD[row].encode("utf-8"))
    after = pin_problems(folder)
    [problem] = set(after[0]) - set(before[0])
    assert problem.startswith("probe.yml: unreadable: a "), problem
    assert after[2] == before[2]


@pytest.mark.parametrize("row", IGNORES)
def test_pin_check_ignores(tmp_path, row):
    before, after = edit_copy(tmp_path, IGNORES[row])
    assert after == before


# --- .github/dependabot.yml keeps the pins current -------------------------------------------

DEPENDABOT = ROOT / ".github" / "dependabot.yml"
# Exact on purpose: a second ecosystem (out of scope, #144) or another interval fails.
EXPECTED_DEPENDABOT = {
    "version": "2",
    "updates": [{"package-ecosystem": "github-actions", "directory": "/", "schedule": {"interval": "weekly"}}],
}


def test_dependabot_updates_actions_weekly():
    assert _tree_difference(read_workflow(markdown_text(DEPENDABOT)), EXPECTED_DEPENDABOT) is None


# id: an edit to the committed file the shape check must refuse
DEPENDABOT_EDITS = {
    "daily": lambda t: t.replace("interval: weekly", "interval: daily", 1),
    "second-ecosystem": lambda t: t + "  - package-ecosystem: pip\n    directory: /\n    schedule:\n      interval: weekly\n",
}


@pytest.mark.parametrize("row", DEPENDABOT_EDITS)
def test_dependabot_check_refuses(row):
    text = markdown_text(DEPENDABOT)
    edited = DEPENDABOT_EDITS[row](text)
    assert edited != text, "the edit changed nothing"
    assert _tree_difference(read_workflow(edited), EXPECTED_DEPENDABOT) is not None

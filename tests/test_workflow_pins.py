"""Every `uses:` in .github/workflows/ is pinned to a full commit SHA (#144).

The rule: each `uses` value is `owner/repo[/path]@<40 hex> # vX.Y.Z`, the form
the pages workflow already checks. The universe is every `*.yml` and `*.yaml`
file in .github/workflows/, so a workflow added later is covered without an
edit here. Each file is parsed with the pages workflow's reader, and every
`uses` key anywhere in the parsed tree (a step's or a job's) must pass that
workflow's `USES_RE`: this file has no second reader and no second pin form.
A `uses:` inside a `run:` value or a comment is not a key, so it is not read.

The trade: the reader reads a subset of YAML. A key it cannot read (quoted,
flow-mapping, explicit `? uses`, escaped) makes the file unreadable, and an
unreadable file is a problem, so the check fails closed. A future workflow
that uses such a construct is refused until the reader grows; the
`test_pin_check_flags` UNREADABLE rows show it.
"""

import re
import shutil
from pathlib import Path

import pytest

from test_pages_workflow import SHA_LINE, USES_RE, Unreadable, read_workflow

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"

# A floor and a subset, never an equality: adding a workflow or a step needs no
# edit here; removing a known workflow, or any one `uses:` step, does.
KNOWN = {"commit-check.yml", "manifest-check.yml", "pages.yml", "quickstart.yml", "test.yml"}
USES_FLOOR = 12  # 1 + 2 + 6 + 0 + 3

PROBLEM = "{name}: not pinned to a 40-character SHA with a # vX.Y.Z comment: uses: {value}"
UNREADABLE = "{name}: unreadable: {error}"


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


def pin_problems(folder: Path) -> tuple[list[str], list[str], int]:
    """(problems, the sorted names of the files scanned, the count of `uses` keys read)."""
    files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix in (".yml", ".yaml"))
    problems, count = [], 0
    for path in files:
        try:
            tree = read_workflow(path.read_bytes().decode("utf-8"))
        except Unreadable as e:
            problems.append(UNREADABLE.format(name=path.name, error=e))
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
    return re.search(r"@([0-9a-f]{40}) # (v[\d.]+)$", line).groups()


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
    lines = text.split("\n")
    for key in ("fetch-depth:", "runs-on:"):
        hits = [n for n, line in enumerate(lines) if line.strip().startswith(key)]
        if hits:
            lines[hits[0]] += "  # checkout uses: one commit"
            return "\n".join(lines)
    raise AssertionError("no fetch-depth: or runs-on: line to comment on")


def edit_copy(tmp_path, edit):
    """Copy the workflows, edit the copy's manifest-check.yml; (before, after) pin_problems."""
    folder = tmp_path / "workflows"
    shutil.copytree(WORKFLOWS, folder)
    before = pin_problems(folder)
    target = folder / EDITED
    text = target.read_bytes().decode("utf-8").replace("\r\n", "\n")
    edited = edit(text)
    assert edited != text, "the edit changed nothing"
    target.write_bytes(edited.encode("utf-8"))
    return before, pin_problems(folder)


def V4(sha, version):
    return "actions/checkout@v4"

# id: (edit, the flagged uses value from (sha, version), or None for an unreadable file)
FLAGS = {
    "floating-tag": (floating, V4),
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
    "name-first-step": (on_line(lambda *_: "      - name: Check out\n        uses: actions/checkout@v4"), V4),
    "local-action": (on_line(lambda *_: "      - uses: ./.github/actions/setup"),
                     lambda sha, version: "./.github/actions/setup"),
    "docker": (on_line(lambda *_: "      - uses: docker://alpine:3.20"),
               lambda sha, version: "docker://alpine:3.20"),
    "reusable-workflow": (lambda t: t.replace("\njobs:\n", "\njobs:\n  reuse:\n    uses: octo-org/ci/.github/workflows/ci.yml@main\n", 1),
                          lambda sha, version: "octo-org/ci/.github/workflows/ci.yml@main"),
    "crlf": (lambda t: floating(t).replace("\n", "\r\n"), V4),
    "quoted-key": (on_line(lambda *_: '      - "uses": actions/checkout@v4'), None),
    "flow-mapping": (on_line(lambda *_: "      - {uses: actions/checkout@v4}"), None),
    "explicit-key": (on_line(lambda *_: "      - ? uses\n        : actions/checkout@v4"), None),
    "escaped-key": (on_line(lambda *_: '      - "u\\x73es": actions/checkout@v4'), None),
}


@pytest.mark.parametrize("row", FLAGS)
def test_pin_check_flags(tmp_path, row):
    edit, value = FLAGS[row]
    sha, version = pin_of(checkout_line((WORKFLOWS / EDITED).read_bytes().decode("utf-8").replace("\r\n", "\n")))
    (problems, _, count), (after, _, after_count) = edit_copy(tmp_path, edit)
    added = set(after) - set(problems)
    if value is None:
        assert len(added) == 1 and added.pop().startswith(f"{EDITED}: unreadable:"), added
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
    "word-ending-in-uses": before_checkout("      - run: echo refuses: none"),
    "uses-in-run-value": before_checkout("      - run: echo this step uses: nothing"),
    "uses-in-trailing-comment": comment_on_a_plain_line,
}


@pytest.mark.parametrize("row", IGNORES)
def test_pin_check_ignores(tmp_path, row):
    before, after = edit_copy(tmp_path, IGNORES[row])
    assert after[0] == before[0] and after[2] == before[2]


# --- .github/dependabot.yml keeps the pins current -------------------------------------------

DEPENDABOT = ROOT / ".github" / "dependabot.yml"
# Exact on purpose: a second ecosystem (out of scope, #144) or another interval fails.
EXPECTED_DEPENDABOT = {
    "version": "2",
    "updates": [{"package-ecosystem": "github-actions", "directory": "/", "schedule": {"interval": "weekly"}}],
}


def dependabot_text():
    return DEPENDABOT.read_bytes().decode("utf-8").replace("\r\n", "\n")


def test_dependabot_updates_actions_weekly():
    assert read_workflow(DEPENDABOT.read_bytes().decode("utf-8")) == EXPECTED_DEPENDABOT


# id: an edit to the committed file the shape check must refuse
DEPENDABOT_EDITS = {
    "daily": lambda t: t.replace("interval: weekly", "interval: daily", 1),
    "second-ecosystem": lambda t: t + "  - package-ecosystem: pip\n    directory: /\n    schedule:\n      interval: weekly\n",
}


@pytest.mark.parametrize("row", DEPENDABOT_EDITS)
def test_dependabot_check_refuses(row):
    text = dependabot_text()
    edited = DEPENDABOT_EDITS[row](text)
    assert edited != text, "the edit changed nothing"
    assert read_workflow(edited) != EXPECTED_DEPENDABOT

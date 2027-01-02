"""The public docs keep their promises (#46).

Every relative link in README.md and under docs/ resolves, with its anchor
by GitHub's heading rule; every doc under docs/ is listed once in the docs
index; each view's README line links what the view's own issue adds, or
reads "(planned)" until then. Each planted test calls the same helper the
real-tree test calls (tests/helpers_docs.py), so the guard and its probe
share one predicate.
"""

import json
import re
from pathlib import Path

import pytest

import quickstart as qs
from helpers_docs import (
    doc_files,
    heading_anchors,
    index_links,
    index_problems,
    link_report,
    markdown_text,
    privacy_link_problems,
    relative_links,
    section,
    unfenced_lines,
    view_item,
    view_line_problems,
)
from gantry import config as cfg
from gantry import live_snapshot, machine_health
from test_own_requirements import own_set
from test_samples import md_tables

ROOT = Path(__file__).resolve().parents[1]

# Each target is what the view's own issue adds, never a doc an earlier issue creates.
VIEW_MAP = {
    "Worksite page": "docs/worksite-page.md",                        # #8, #9, #11
    "Strategic page": "docs/strategic-page.md",                      # #23 creates it with strategic.html
    "Daily screen": "docs/daily-screen.md#the-page",                 # #34 adds "The page"; #32 creates the file
    "Week view": "docs/week-plan.md#the-week-view-page",             # #38 adds the section; #36 creates the file
    "Requirements trace": "docs/worksite-page.md#reading-the-trace", # #20 (landed)
}


def plant(root, files):
    """Write each {relative path: text} under root; a path ending in / is a folder."""
    for rel, text in files.items():
        path = root / rel
        if rel.endswith("/"):
            path.mkdir(parents=True, exist_ok=True)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    return root


# --- heading anchors -----------------------------------------------------------


@pytest.mark.parametrize("text, anchors", [
    ("## Reading `WBS.md`", ["reading-wbsmd"]),
    ("### `h:`", ["h"]),
    ("### `depends_on`", ["depends_on"]),
    ("### P0 and devagent's `wbs order`", ["p0-and-devagents-wbs-order"]),
    ("### `[site.<project>]` here and `[site.<name>]` in the installation config",
     ["siteproject-here-and-sitename-in-the-installation-config"]),
    ("## Two limits, the summary and the marks", ["two-limits-the-summary-and-the-marks"]),
    ("## X ##", ["x"]),
    ("## A\n## A\n## A", ["a", "a-1", "a-2"]),
    ("## See [the doc](x.md) now", ["see-the-doc-now"]),
    ("## In\n```\n## Fenced\n```\n~~~\n## Tilde\n~~~\n## Out", ["in", "out"]),
    ("    # Indented\n## Real", ["real"]),
    # An unclosed fence makes the rest of the file code (CommonMark).
    ("## A\n```\n## B\n", ["a"]),
    # A backtick opener whose info string holds a backtick is no fence.
    ("``` a`b\n## C\n", ["c"]),
    # A closing fence followed by CR LF still closes (Windows working tree).
    ("```\r\ncode\r\n```\r\n## After\r\n", ["after"]),
])
def test_heading_anchors_follow_githubs_rule(text, anchors):
    assert heading_anchors(text) == anchors


# --- relative links ------------------------------------------------------------

LINKS_TEXT = """\
[a](x.md) ![i](img.png) [h](#here) [u](../up/)
`[t](code.md)` and `span
[w](wrapped.md)` end

```
[f](fenced.md)
```

[s](https://e.example/) [m](mailto:a@e.example) [n](//host)
[b](<sp ace.md>) [t](t.md "title")

- `open
- [y](y.md)
- close`

[ref]: ref.md
"""


def test_relative_links_skip_code_and_absolute():
    assert relative_links(LINKS_TEXT) == [
        "x.md", "img.png", "#here", "../up/", "sp ace.md", "t.md", "y.md", "ref.md"]
    # An unclosed fence hides every later link.
    assert relative_links("[a](a.md)\n```\n[b](b.md)\n") == ["a.md"]
    # A CRLF text reads as its LF twin.
    assert relative_links(LINKS_TEXT.replace("\n", "\r\n")) == relative_links(LINKS_TEXT)


def test_every_relative_link_resolves():
    checked, problems = link_report(ROOT)
    assert problems == []
    assert checked >= 50
    docs = doc_files(ROOT)
    assert len(docs) >= 10
    assert set(docs) <= {p.relative_to(ROOT).as_posix() for p in (ROOT / "docs").rglob("*.md")}


def test_planted_broken_link_fails(tmp_path):
    root = plant(tmp_path / "r", {"README.md": "[x](docs/nope.md)\n", "docs/a.md": "# A\n"})
    assert link_report(root)[1] == ["README.md: docs/nope.md: no such file or folder"]
    plant(root, {"docs/nope.md": "# Nope\n"})
    assert link_report(root) == (1, [])


def test_planted_bad_anchor_fails(tmp_path):
    root = plant(tmp_path / "r", {"README.md": "", "docs/a.md": "## Real\n",
                                  "docs/b.md": "[r](a.md#real)\n"})
    assert link_report(root)[1] == []
    for fragment in ("unreal", "real-1"):
        plant(root, {"docs/b.md": f"[r](a.md#{fragment})\n"})
        assert link_report(root)[1] == [f"docs/b.md: a.md#{fragment}: no heading with that anchor"]
    plant(root, {"docs/a.md": "## Real\n\n## Real\n", "docs/b.md": "[r](a.md#real-1)\n"})
    assert link_report(root)[1] == []
    plant(root, {"docs/b.md": "[r](a.md#real-2)\n"})
    assert link_report(root)[1] == ["docs/b.md: a.md#real-2: no heading with that anchor"]
    plant(root, {"docs/pic.png": "x", "docs/sub/c.md": "# C\n",
                 "docs/b.md": "[p](pic.png#x) [d](sub/#x)\n"})
    assert link_report(root)[1] == [
        "docs/b.md: pic.png#x: a fragment needs a Markdown target",
        "docs/b.md: sub/#x: a fragment needs a Markdown target",
    ]


def test_planted_link_case_and_root(tmp_path):
    root = plant(tmp_path / "r", {"README.md": "", "docs/config.md": "# C\n",
                                  "samples/x.txt": "x", "docs/b.md": "[c](Config.md)\n"})
    assert link_report(root)[1] == ["docs/b.md: Config.md: no such file or folder (exact case)"]
    plant(root, {"docs/b.md": "[c](config.md) [s](../samples/)\n"})
    assert link_report(root) == (2, [])
    plant(root, {"docs/b.md": "[o](../../out.md) [r](/abs.md)\n"})
    assert link_report(root)[1] == [
        "docs/b.md: ../../out.md: leaves the tree",
        "docs/b.md: /abs.md: leaves the tree",
    ]


# --- the docs index ------------------------------------------------------------


def test_every_doc_is_listed_in_the_index():
    assert index_problems(ROOT) == []
    assert len([d for d in doc_files(ROOT) if d != "docs/README.md"]) >= 11


def test_index_lists_config_first():
    assert index_links(markdown_text(ROOT / "docs" / "README.md"))[0] == "config.md"


def test_planted_unlisted_doc_fails(tmp_path):
    root = plant(tmp_path / "r", {"docs/README.md": "# Index\n\n- [a.md](a.md): A\n",
                                  "docs/a.md": "# A\n", "docs/sub/b.md": "# B\n"})
    assert index_problems(root) == ["docs/sub/b.md: not listed in docs/README.md"]
    plant(root, {"docs/README.md": "# Index\n\nSee [a](a.md#a).\n\n- [a.md](a.md): A\n- [b](sub/b.md): B\n"})
    assert index_problems(root) == []
    plant(root, {"docs/README.md": "- [a.md](a.md): A\n- [again](a.md#a)\n- [b](sub/b.md)\n"})
    assert index_problems(root) == ["docs/a.md: listed 2 times in docs/README.md"]
    (root / "docs" / "README.md").unlink()
    assert index_problems(root) == ["docs/README.md: missing"]


# --- the README's view lines ---------------------------------------------------


def test_view_lines_match_their_targets():
    assert view_line_problems(ROOT, VIEW_MAP) == []
    readme = markdown_text(ROOT / "README.md")
    assert [len(view_item(readme, label)) for label in VIEW_MAP] == [1] * len(VIEW_MAP)


STRATEGIC = {"Strategic page": "docs/strategic-page.md"}
PLANNED = "- **Strategic page**: across all projects (planned)\n"
LINKED = "- **Strategic page**: across all projects, see\n  [the doc](docs/strategic-page.md)\n"


def test_planted_view_planned_but_target_exists(tmp_path):
    root = plant(tmp_path / "r", {"README.md": PLANNED, "docs/strategic-page.md": "# S\n"})
    assert view_line_problems(root, STRATEGIC) == [
        "Strategic page: docs/strategic-page.md exists, so the line must link it"]
    plant(root, {"README.md": LINKED})
    assert view_line_problems(root, STRATEGIC) == []


def test_planted_view_links_missing_target(tmp_path):
    root = plant(tmp_path / "r", {"README.md": LINKED})
    assert view_line_problems(root, STRATEGIC) == [
        "Strategic page: docs/strategic-page.md does not exist, so the line must read (planned) with no link"]
    plant(root, {"README.md": PLANNED})
    assert view_line_problems(root, STRATEGIC) == []


def test_daily_screen_doc_without_the_page_stays_planned(tmp_path):
    daily = {"Daily screen": "docs/daily-screen.md#the-page"}
    linked = "- **Daily screen**: [the page](docs/daily-screen.md#the-page)\n"
    planned = "- **Daily screen**: on a phone (planned)\n"
    root = plant(tmp_path / "r", {"README.md": linked, "docs/daily-screen.md": "# Daily\n\n## Fires\n"})
    assert view_line_problems(root, daily) == [
        "Daily screen: docs/daily-screen.md#the-page does not exist, so the line must read (planned) with no link"]
    plant(root, {"README.md": planned})
    assert view_line_problems(root, daily) == []
    plant(root, {"docs/daily-screen.md": "# Daily\n\n## Fires\n\n## The page\n"})
    assert view_line_problems(root, daily) == [
        "Daily screen: docs/daily-screen.md#the-page exists, so the line must link it"]
    plant(root, {"README.md": linked})
    assert view_line_problems(root, daily) == []


@pytest.mark.parametrize("count", [0, 2])
def test_view_label_found_once(tmp_path, count):
    week = {"Week view": "docs/week-plan.md#the-week-view-page"}
    root = plant(tmp_path / "r", {"README.md": "- **Week view**: the week (planned)\n" * count})
    assert view_line_problems(root, week) == [
        f"Week view: README.md needs exactly one '- **Week view**' item, found {count}"]


# --- the privacy section -------------------------------------------------------

PRIVACY = "# G\n\n## Your data stays private\n\n{body}\n\n## Next\n\n{after}\n"
REFRESH_LINK = "[serving](docs/refresh-and-serve.md)"


@pytest.mark.parametrize("present, body, after, problems", [
    (False, "Text.", "", []),
    (True, "Text.", REFRESH_LINK,
     ["Your data stays private: docs/refresh-and-serve.md exists, so the section must link it"]),
    (True, f"See {REFRESH_LINK}.", "", []),
    (False, f"See {REFRESH_LINK}.", "",
     ["Your data stays private: docs/refresh-and-serve.md does not exist, so the section must not link it"]),
])
def test_planted_privacy_link(tmp_path, present, body, after, problems):
    files = {"README.md": PRIVACY.format(body=body, after=after)}
    if present:
        files["docs/refresh-and-serve.md"] = "# Refresh\n"
    assert privacy_link_problems(plant(tmp_path / "r", files)) == problems


def test_planted_privacy_section_missing(tmp_path):
    root = plant(tmp_path / "r", {"README.md": "# G\n"})
    assert privacy_link_problems(root) == ["README.md: no '## Your data stays private' section"]


def test_privacy_section_links_refresh_and_serve_when_it_exists():
    assert privacy_link_problems(ROOT) == []


# --- the README quickstart (tools/quickstart.py) --------------------------------

QS_BEGIN = "<!-- quickstart:begin -->"
QS_END = "<!-- quickstart:end -->"
GET_CODE_BLOCK = "```sh\ngit clone https://github.com/mtibbits/gantry.git\ncd gantry\n```\n"
BUILD_BLOCK = "```sh\npython3 tools/demo_build.py\n```\n"
GOOD_README = f"# R\n\n{QS_BEGIN}\n\n{GET_CODE_BLOCK}\nThen:\n\n{BUILD_BLOCK}\n{QS_END}\n"
MARKERS = 'quickstart: the README needs one "<!-- quickstart:begin -->" line and one "<!-- quickstart:end -->" line after it'
NOT_GET_CODE = 'quickstart: the "get the code" block is not exactly: git clone https://github.com/mtibbits/gantry.git / cd gantry'


@pytest.mark.parametrize("text, message", [
    (GOOD_README.replace(QS_BEGIN + "\n", ""), MARKERS),
    (GOOD_README.replace(QS_END + "\n", ""), MARKERS),
    (GOOD_README.replace(QS_BEGIN, "@@").replace(QS_END, QS_BEGIN).replace("@@", QS_END), MARKERS),
    (QS_BEGIN + "\n" + GOOD_README, MARKERS),
    (GOOD_README.replace(BUILD_BLOCK, ""), "quickstart: found 1 fenced blocks between the markers, not 2"),
    (GOOD_README.replace(BUILD_BLOCK, BUILD_BLOCK + "\n" + BUILD_BLOCK),
     "quickstart: found 3 fenced blocks between the markers, not 2"),
    (GOOD_README.replace(BUILD_BLOCK, "```sh\npython3 tools/demo_build.py\n"),
     "quickstart: a fenced block between the markers is not closed"),
    (GOOD_README.replace("cd gantry\n", "cd gantry\nls\n"), NOT_GET_CODE),
    (GOOD_README.replace("cd gantry\n", "cd gantry2\n"), NOT_GET_CODE),
    (GOOD_README.replace("cd gantry\n", "cd gantry  \n"), NOT_GET_CODE),
    (GOOD_README.replace("cd gantry\n", ""), NOT_GET_CODE),
    (GOOD_README.replace("python3 tools/demo_build.py\n", "\n"), 'quickstart: the "build the demo" block is empty'),
])
def test_quickstart_refuses(tmp_path, capsys, text, message):
    readme = tmp_path / "README.md"
    readme.write_text(text, encoding="utf-8", newline="\n")
    assert text != GOOD_README
    out = tmp_path / "b.sh"
    with pytest.raises(qs.Refused, match="^" + re.escape(message.removeprefix("quickstart: ")) + "$"):
        qs.blocks(text)
    assert qs.main(["blocks", str(readme), str(out)]) == 1
    assert capsys.readouterr().err.strip() == message
    assert not out.exists()


def test_quickstart_writes_the_block_verbatim(tmp_path):
    text = GOOD_README.replace("python3 tools/demo_build.py\n", "line one\nline two\n").replace("\n", "\r\n")
    readme = tmp_path / "README.md"
    readme.write_bytes(text.encode("utf-8"))
    out = tmp_path / "b.sh"
    assert qs.main(["blocks", str(readme), str(out)]) == 0
    assert out.read_bytes() == b"line one\nline two\n"
    assert qs.blocks(GOOD_README) == (qs.GET_CODE, ["python3 tools/demo_build.py"])


def test_quickstart_output_check(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    plant(tmp_path, {"out/index.html": "<p>", "out/sites/a.html": "<p>"})
    assert qs.main(["output", "out"]) == 0
    assert capsys.readouterr().out.strip() == "quickstart: ok: out holds index.html and 1 site pages"
    plant(tmp_path, {"bare/sites/a.txt": "x", "bare/index.html": "<p>", "noindex/sites/a.html": "<p>"})
    for folder, message in [("noindex", "quickstart: noindex has no index.html"),
                            ("bare", "quickstart: bare has no sites/<name>.html"),
                            ("nope", "quickstart: nope is not a folder"),
                            ("", "quickstart: no output folder was named")]:
        assert qs.main(["output", folder]) == 1
        assert capsys.readouterr().err.strip() == message


@pytest.mark.parametrize("argv", [[], ["frob"], ["blocks", "README.md"], ["output"], ["output", "a", "b"]])
def test_quickstart_usage(argv):
    with pytest.raises(SystemExit) as exc:
        qs.main(argv)
    assert exc.value.code == 2


WINDOWS_LINE = r"`py -3 tools\demo_build.py`"  # gone since #12; the test proves it stays gone
PREREQUISITES = ("Prerequisites: Python 3.11 or later as `python3`, git, bash, and network access to github.com: "
                 "the demo build fetches devagent at a pinned release and runs it (see [docs/demo.md](docs/demo.md)).")


def test_readme_quickstart():
    import demo_build

    readme = markdown_text(ROOT / "README.md")
    first, second = qs.blocks(readme)
    assert first == qs.GET_CODE == ["git clone https://github.com/mtibbits/gantry.git", "cd gantry"]
    assert second == ["python3 tools/demo_build.py"]
    lines = readme.split("\n")
    begin = lines.index(QS_BEGIN)
    note = lines[begin - 1]
    assert note.startswith("<!--") and ".github/workflows/quickstart.yml" in note and "tests/test_docs.py" in note
    prerequisites = [line for line in lines[:begin] if line.startswith("Prerequisites:")]
    assert len(prerequisites) == 1
    assert prerequisites[0] == PREREQUISITES
    # The demo build runs devagent's aggregator, which Windows cannot run (#12): no Windows line.
    assert not any(WINDOWS_LINE in line for line in unfenced_lines(readme) if line)
    assert "py -3 tools" not in readme
    assert demo_build.output_folder(ROOT).relative_to(ROOT).as_posix() in readme


# --- the quickstart workflow ----------------------------------------------------

QUICKSTART_WORKFLOW = ROOT / ".github" / "workflows" / "quickstart.yml"
_CLONE_DIR = "${{ runner.temp }}/clone"
QUICKSTART_TREE = {
    "name": "quickstart",
    "on": {"push": None, "pull_request": None, "workflow_dispatch": None},
    "permissions": {"contents": "read"},
    "jobs": {
        "quickstart": {
            "runs-on": "ubuntu-latest",
            "timeout-minutes": "15",
            "permissions": {"contents": "read"},
            "steps": [
                {"shell": "bash", "run": "\n".join([
                    "command -v python3",
                    "python3 -c 'import sys; print(sys.version); sys.exit(sys.version_info < (3, 11))'"])},
                {"shell": "bash", "run": "\n".join([
                    'test ! -e "$RUNNER_TEMP/clone"',
                    'git init -q "$RUNNER_TEMP/clone"',
                    'git -C "$RUNNER_TEMP/clone" fetch -q --depth 1 "$GITHUB_SERVER_URL/$GITHUB_REPOSITORY" "$GITHUB_SHA"',
                    'git -C "$RUNNER_TEMP/clone" checkout -q --detach FETCH_HEAD',
                    'test "$(git -C "$RUNNER_TEMP/clone" rev-parse HEAD)" = "$GITHUB_SHA"'])},
                {"shell": "bash", "working-directory": _CLONE_DIR,
                 "run": 'python3 tools/quickstart.py blocks README.md "$RUNNER_TEMP/build-demo.sh"'},
                {"shell": "bash", "working-directory": _CLONE_DIR, "run": "\n".join([
                    "set -o pipefail",
                    'bash -e "$RUNNER_TEMP/build-demo.sh" | tee "$RUNNER_TEMP/build-demo.out"',
                    'python3 tools/quickstart.py output "$(tail -n 1 "$RUNNER_TEMP/build-demo.out")"'])},
            ],
        },
    },
}


def quickstart_workflow_problems(text):
    """Every problem with quickstart.yml's shape, each `<rule>: <what>`; [] when it has none."""
    from test_pages_workflow import Unreadable, _tree_difference, read_workflow

    try:
        tree = read_workflow(text)
    except Unreadable as e:
        return [f"readable: {e}"]
    problems = []
    where = _tree_difference(tree, QUICKSTART_TREE)
    if where:
        problems.append(f"exact: differs at {where}")
    on = tree.get("on")
    if not isinstance(on, dict) or set(on) != {"push", "pull_request", "workflow_dispatch"} \
            or "pull_request_target" in text:
        problems.append("triggers: on must be exactly push, pull_request and workflow_dispatch")
    jobs = tree.get("jobs") if isinstance(tree.get("jobs"), dict) else {}
    job_permissions = [j.get("permissions") for j in jobs.values() if isinstance(j, dict)]
    if tree.get("permissions") != {"contents": "read"} \
            or any(p != {"contents": "read"} for p in job_permissions) \
            or "write-all" in text or "read-all" in text:
        problems.append("permissions: workflow and job must be contents: read")
    if "secrets" in text or "environment" in text:
        problems.append("no-secrets: no secrets and no environment")
    if any(re.match(r"^(- )?uses:", line.strip()) for line in text.split("\n")):
        problems.append("no-setup-action: no uses: step")
    steps = [s for j in jobs.values() if isinstance(j, dict) for s in (j.get("steps") or [])]
    if "continue-on-error" in text or any(isinstance(n, dict) and "if" in n for n in [*jobs.values(), *steps]):
        problems.append("no-bypass: no continue-on-error and no if")
    return problems


def test_quickstart_workflow_has_no_problems():
    assert quickstart_workflow_problems(markdown_text(QUICKSTART_WORKFLOW)) == []


def _insert_after(anchor, *new):
    return ("after", anchor, list(new))


def _replace(anchor, *new):
    return ("replace", anchor, list(new))


def mutate(text, op):
    """Apply a line-anchored edit: the anchor must be exactly one whole line."""
    kind, anchor, new = op
    lines = text.split("\n")
    hits = [n for n, line in enumerate(lines) if line == anchor]
    assert len(hits) == 1, f"anchor {anchor!r} is on {len(hits)} lines"
    n = hits[0]
    lines[n:n + 1] = [anchor, *new] if kind == "after" else new
    return "\n".join(lines)


BLOCKS_RUN = '        run: python3 tools/quickstart.py blocks README.md "$RUNNER_TEMP/build-demo.sh"'


@pytest.mark.parametrize("op, rule", [
    (_insert_after("  pull_request:", "  pull_request_target:"), "triggers"),
    (_replace("  workflow_dispatch:"), "triggers"),
    (_insert_after("    steps:", "      - uses: actions/setup-python@v5"), "no-setup-action"),
    (_replace("      contents: read", "      contents: write"), "permissions"),
    (_insert_after("    runs-on: ubuntu-latest", "    environment: x"), "no-secrets"),
    (_insert_after(BLOCKS_RUN, "        env:", "          T: ${{ secrets.X }}"), "no-secrets"),
    (_replace('          bash -e "$RUNNER_TEMP/build-demo.sh" | tee "$RUNNER_TEMP/build-demo.out"',
              '          bash "$RUNNER_TEMP/build-demo.sh" | tee "$RUNNER_TEMP/build-demo.out"'), "exact"),
    (_replace('          test "$(git -C "$RUNNER_TEMP/clone" rev-parse HEAD)" = "$GITHUB_SHA"'), "exact"),
    (_insert_after(BLOCKS_RUN, "        continue-on-error: true"), "no-bypass"),
])
def test_quickstart_workflow_mutations(op, rule):
    from test_pages_workflow import content_lines

    text = markdown_text(QUICKSTART_WORKFLOW)
    mutated = mutate(text, op)
    assert content_lines(mutated) != content_lines(text)
    problems = quickstart_workflow_problems(mutated)
    assert any(p.startswith(rule + ":") for p in problems), problems


# --- the README's promises ------------------------------------------------------

DEMO_URL = "https://mtibbits.github.io/gantry/demo/"


def test_readme_names_its_promises():
    readme = markdown_text(ROOT / "README.md")
    for needed in (DEMO_URL, "](docs/README.md)", "](docs/concepts.md)", "claude --plugin-dir",
                   "pip install .", "python3 -m gantry", "python3 -m venv", "MIT"):
        assert needed in readme, needed
    privacy = section(readme, "## Your data stays private")
    shows = section(readme, "## What it shows")
    assert privacy is not None and shows is not None
    for link in ("](docs/config.md)", "](docs/demo.md)", "](docs/commit-check.md)"):
        assert link in privacy, link
    for label in VIEW_MAP:
        assert f"- **{label}**" in shows, label


# --- the concepts page ----------------------------------------------------------

CONCEPT_HEADINGS = (
    "## Worksites and the crane",
    "## Installations and the installation config",
    "## Sites come from devagent",
    "## Leaves, estimates and the default unit",
    "## Two schedules",
    "## Fires",
    "## Requirements and the trace",
    "## The as-of date and sample mode",
    "## Two scarce resources",
    "## Records already kept",
    "## Where the ideas come from",
)
BOOKS = {
    "*Getting Things Done*": ("Allen",),
    "*Making Work Visible*": ("DeGrandis",),
    "*The DevOps Handbook*": ("Kim", "Humble", "Debois", "Willis"),
    "*Software Requirements*": ("Wiegers", "Beatty"),
}


def test_concepts_page():
    text = markdown_text(ROOT / "docs" / "concepts.md")
    lines = text.split("\n")
    assert [line for line in lines if line.startswith("## ")] == list(CONCEPT_HEADINGS)
    for needed in ("unestimated", "default unit", "agent capacity", "attention", "sample mode", "as of"):
        assert needed in text, needed
    credits = section(text, "## Where the ideas come from")
    for title, authors in BOOKS.items():
        line = next(item for item in re.split(r"\n(?=- )", credits) if title in item)
        for author in authors:
            assert author in line, (title, author)
    assert "](config.md)" in text and "](../README.md" in text
    for status in ("(planned)", "not built"):
        assert status not in text, status


def test_view_item_matches_the_whole_label():
    readme = "- **Week view page**: another item\n- **Week view**: the week (planned)\n"
    assert view_item(readme, "Week view") == ["- **Week view**: the week (planned)"]


# --- the refresh job's doc (#35) -----------------------------------------------------

REFRESH_DOC = ROOT / "docs" / "refresh-and-serve.md"
REFRESH_ANCHORS = ("what-one-run-does", "the-refresh-folder", "the-update-record", "exit-codes", "scheduling",
                   "the-update-list", "first-day-failures")


def _exit_rows(text):
    """{code: meaning} from the doc's exit-code table."""
    (table,) = md_tables(section(text, "## Exit codes"))
    return {int(code): meaning for code, meaning in table.rows}


def test_refresh_doc_covers_the_setup_points():
    import dataclasses

    from gantry.refresh import READ_STATUSES, FailedStep, LastBuild, UpdateRecord

    text = markdown_text(REFRESH_DOC)
    assert [a for a in REFRESH_ANCHORS if a not in heading_anchors(text)] == []
    folder = section(text, "## The refresh folder")
    for entry in ("`lock`", "`update.json`", "`last-run.log`", "`current`", "`generations/<id>`"):
        assert entry in folder, entry
    record = section(text, "## The update record")
    for cls in (UpdateRecord, FailedStep, LastBuild):
        for field in dataclasses.fields(cls):
            assert f"`{field.name}`" in record, (cls.__name__, field.name)
    for status in READ_STATUSES:
        assert f"`{status}`" in record, status
    assert "`interval_minutes`" in text
    for needed in ("--ff-only", "index.lock", "--depth"):
        assert needed in section(text, "## The update list") + section(text, "## First-day failures"), needed
    rows = _exit_rows(text)
    assert sorted(rows) == [0, 1, 2]
    assert "skipped" in rows[0] and "swapped in" in rows[0]
    assert "config error" in rows[1] and "failed update" in rows[1] and "swap" in rows[1]
    assert "usage error" in rows[2]


def _command_lines(text, word):
    """Every `gantry <word>` command line in the doc's fenced blocks, as
    (kind, line): ("systemd", the text after ExecStart=), ("schtasks", the
    text inside /TR "...") or ("plain", the whole line)."""
    found, fence = [], None
    for line in text.split("\n"):
        if line.startswith("```"):
            fence = None if fence else line
            continue
        if not fence or f"gantry {word}" not in line:
            continue
        kind = "plain"
        if "ExecStart=" in line:
            kind, line = "systemd", line.split("ExecStart=", 1)[1]
        elif '/TR "' in line:
            kind, line = "schtasks", line.split('/TR "', 1)[1].rsplit('"', 1)[0].replace('\\"', '"')
        found.append((kind, line))
    return found


def _commands_parse(word, doc=REFRESH_DOC, placeholders=None):
    """[(line, its parsed arguments)] of every `gantry <word>` line in the page's code blocks. With
    `placeholders`, each is filled in from there, and one that is not there fails."""
    import shlex

    from gantry.cli import _parser

    found, parsed = _command_lines(markdown_text(doc), word), []
    assert {kind for kind, _ in found} == {"plain", "systemd", "schtasks"}, found
    for _, line in found:
        for placeholder, value in (placeholders or {}).items():
            line = line.replace(placeholder, value)
        assert placeholders is None or not re.search(r"<[^>]*>", line), line
        words = shlex.split(line)
        args = _parser().parse_args(words[words.index("gantry") + 1:])
        assert args.command == word, line
        parsed.append((line, args))
    return parsed


def test_refresh_doc_commands_parse():
    for line, args in _commands_parse("refresh"):
        assert args.config == "<config>", line


def _examples_hold_no_path_or_host(heading, doc=REFRESH_DOC, placeholders=("<python>", "<config>")):
    """The section's service examples use the placeholders, and hold no path form or host."""
    from commit_check import path_form_hits

    text = section(markdown_text(doc), heading)
    assert "ExecStart=" in text and "schtasks /Create" in text and "/TR " in text
    for placeholder in placeholders:
        assert placeholder in text, placeholder
    assert path_form_hits(text) == []
    assert not re.search(r"https?://|\\\\|@[a-z]", text)


def test_refresh_doc_scheduler_examples_hold_no_path_or_host():
    _examples_hold_no_path_or_host("## Scheduling")


def test_refresh_doc_record_examples_read():
    from gantry.refresh import parse_update_record

    text = markdown_text(REFRESH_DOC)
    blocks = re.findall(r"^```json\n(.*?)^```$", section(text, "## The update record"), flags=re.M | re.S)
    assert len(blocks) == 2
    reads = [parse_update_record(block.encode("utf-8")) for block in blocks]
    assert [r.status for r in reads] == ["ok", "ok"], reads
    assert reads[1].record.last_ok_at is None and reads[1].record.last_build is None


PROMISE_HOMES = {
    "README.md": lambda text: section(text, "## Your data stays private"),
    "docs/requirements.md": lambda text: next(line for line in text.split("\n\n") if "BRule-3:" in line),
    "SECURITY.md": lambda text: text.split("\n## ", 1)[0],
}


# The operator's sentence of 2026-12-22 (#282), the same words in every home; #281 added
# `gantry machine-serve` to it.
PROMISE = ("Gantry itself connects only to addresses the installation config names, and only from `gantry serve`. "
           "It answers only on the address `gantry serve` or `gantry machine-serve` is given. It has no telemetry and "
           "no update check. "
           "`gantry refresh` runs the update commands the config lists, which connect only where the operator "
           "points them.")
# What each home says the promise rests on: a git that does not fetch by itself.
GIT_CONDITION = {
    "README.md": f"{PROMISE} The promise needs git 2.45 or later: history reads tell git not to fetch missing objects",
    "docs/requirements.md": f"With supported tools, {PROMISE}",
    "SECURITY.md": f"With a supported git (see the README's Support section), {PROMISE}",
}


@pytest.mark.verifies("gantry:BRule-3")
def test_network_promise_names_refresh():
    assert set(GIT_CONDITION) == set(PROMISE_HOMES)
    for name, part in PROMISE_HOMES.items():
        whole = markdown_text(ROOT / name)
        text = _flat(part(whole))
        assert text.count(PROMISE) == 1 and GIT_CONDITION[name] in text, name
        # The promises that this one replaced, anywhere in the file.
        for old in ("opens no network connection", "sends nothing anywhere", "make no network connection",
                    "makes no network connection"):
            assert old not in _flat(whole), (name, old)
    in_scope = _flat(section(markdown_text(ROOT / "SECURITY.md"), "## What is in scope"))
    (bullet,) = [item for item in in_scope.split("- **") if item.startswith("Network use.**")]
    assert bullet.startswith("Network use.** With supported tools, anything that makes a Gantry command connect to an "
                             "address the installation config does not name, and anything that makes a command other "
                             "than `gantry serve` open a connection of its own")


@pytest.mark.verifies("gantry:BRule-3")
def test_build_and_pages_connect_nowhere():
    for name in ("README.md", "docs/requirements.md"):
        text = _flat(PROMISE_HOMES[name](markdown_text(ROOT / name)))
        assert "`gantry build` opens no connection, and a page loads nothing from outside itself." in text, name


def test_network_promise_names_serve():
    for name, part in PROMISE_HOMES.items():
        text = " ".join(part(markdown_text(ROOT / name)).split())
        for clause in ("`gantry serve` listens only on the address", "answers only requests addressed to it"):
            assert clause in text, (name, clause)
        # What starts `claude`, not the page server.
        assert text.count("open no connection of their own") == 1, name
    security = markdown_text(ROOT / "SECURITY.md")
    in_scope = " ".join(section(security, "## What is in scope").split())
    out_of_scope = " ".join(section(security, "## What is out of scope").split())
    assert "`gantry serve`" in in_scope and "`Host`" in in_scope
    assert "private network" in out_of_scope and "How an operator serves their own pages" not in out_of_scope


MACHINE_SERVE_CLAIM = ("`gantry machine-serve` answers readers on the one address it is given, and only requests "
                       "addressed to it.")


@pytest.mark.verifies("gantry:BRule-3", "gantry:FR-39")
def test_network_promise_names_machine_serve():
    for name, part in PROMISE_HOMES.items():
        assert MACHINE_SERVE_CLAIM in _flat(part(markdown_text(ROOT / name))), name
    security = markdown_text(ROOT / "SECURITY.md")
    items = _flat(section(security, "## What is in scope")).split("- **")
    (network,) = [item for item in items if item.startswith("Network use.**")]
    assert ("anything that makes a command other than `gantry serve` and `gantry machine-serve` listen for one, except "
            "as the next two items set out for those two.") in network
    assert "when `gantry snapshot` or `gantry machine-serve` starts it" in network
    at = items.index(network)
    assert items[at + 1].startswith("The page server.**")
    service = items[at + 2]
    assert service.startswith("The machine service.**")
    for phrase in ("another address", "`Host` it should refuse", "`/snapshot.json`", "a request change what is reported",
                   "text of a snapshot"):
        assert phrase in service, phrase
    (files,) = [item for item in items if item.startswith("File access outside the configured roots.**")]
    assert "`gantry snapshot` or `gantry machine-serve`" in files and "what only those two may" in files
    assert "machine service" in _flat(section(security, "## What is out of scope"))
    own = _flat(section(security, "## The machine service"))
    for phrase in ("no login", "other users of the same machine", "private network that encrypts traffic",
                   "only the reading server", "docs/machine-service.md"):
        assert phrase in own, phrase


def test_unreleased_changelog_quotes_the_promise():
    """One release states the promise once: #282's fragment, until a release takes it, has today's words."""
    fragment = ROOT / "changelog.d" / "282.changed.md"
    if fragment.exists():
        said = "It answers only on the address `gantry serve` or `gantry machine-serve` is given."
        assert said in PROMISE and said in _flat(markdown_text(fragment))


def test_no_provisional_for_35_left():
    for name in ("gantry/roots.py", "gantry/sites.py"):
        text = " ".join(markdown_text(ROOT / name).split())
        assert "provisional for #35" not in text, name
    roots = markdown_text(ROOT / "gantry" / "roots.py")
    # A build removes an earlier live-data.json (#290); nothing calls the other.
    for function, says in (("replace_confined", "No Gantry command calls it today"),
                           ("remove_confined", "A build removes an earlier live-data.json with it")):
        body = roots.split(f"def {function}(", 1)[1].split("\ndef ", 1)[0]
        assert says in " ".join(body.split()), function


def test_no_provisional_for_64_left():
    """#64 makes serving real: nothing still calls it provisional or later. Each file's leg
    lands with the task that removes its needle."""
    needles = ("provisional for #64", "a later `gantry serve`", "#64 adds serving")
    for name in ("gantry/sites.py", "docs/config.md", "docs/refresh-and-serve.md"):
        text = " ".join(markdown_text(ROOT / name).split())
        assert [needle for needle in needles if needle in text] == [], name


def test_no_stale_29_claim_left():
    """#29 binds #28's history reader and shows it: nothing still says it will (#29's sweep)."""
    stale = ("provisional until #29", "until #29 binds", "history yet", "time thieves (#29) will",
             "#29 (derive the five time thieves) reads")
    paths = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md")), *sorted((ROOT / "gantry").rglob("*.py"))]
    for path in paths:
        text = " ".join(markdown_text(path).split()).lower()
        for phrase in stale:
            assert phrase not in text, (path.name, phrase)


def test_refresh_doc_install_step_uses_the_release_tag_and_survives_a_reboot():
    scheduling = section(markdown_text(REFRESH_DOC), "## Scheduling")
    tag = re.search(r"`(gantry--v<version>)`", markdown_text(ROOT / "README.md")).group(1)
    assert f"checkout {tag}" in scheduling
    assert "loginctl enable-linger" in scheduling and "/RU" in scheduling


# --- the serving half of the doc (#64) ---------------------------------------------------

SERVE_ANCHORS = ("serving-the-pages", "starting-the-server-at-boot", "who-can-reach-the-pages")


def test_serve_doc_covers_the_setup_points():
    text = markdown_text(REFRESH_DOC)
    assert [a for a in SERVE_ANCHORS if a not in heading_anchors(text)] == []
    serving = _flat(section(text, "## Serving the pages"))
    for token in ("serving on <address> port <port>", "`[serve] address`", "421", "405", "`Allow: GET, HEAD`",
                  "503", "404", "`Cache-Control: no-store`", "`X-Content-Type-Options: nosniff`",
                  "`Referrer-Policy: no-referrer`", "`HEAD`", "`current`", "no HTTP version", "read timeout",
                  "SIGTERM", "Ctrl+C", "exit 0", "exit 1", "exit 2", "`start_server(config, port=0)`"):
        assert token in serving, token
    boot = _flat(section(text, "## Starting the server at boot"))
    for token in ("Restart=on-failure", "RestartSec=", "StartLimitIntervalSec=0", "loginctl enable-linger",
                  "[Scheduling](#scheduling)", "/SC ONSTART", "/DELAY", "/RU <user>", "restart",
                  "<python>", "<config>"):
        assert token in boot, token
    # Only the Linux service restarts a server that exits 1; on Windows it stays down (#64 review).
    assert "both examples restart" not in boot
    assert "stays down until the next boot or a hand start" in boot
    reach = _flat(section(text, "## Who can reach the pages"))
    for token in ("private network", "`[serve] hostnames`", "DNS rebinding", "proxy", "`Host`", "unchanged",
                  "421", "access rules", "port forwarding", "public route", "GitHub Pages", "per installation",
                  "organization"):
        assert token in reach, token
    first = _flat(section(text, "## First-day failures"))
    for token in ("`gantry serve`", "cannot listen on", "the private network is up", "every request is 421",
                  "`[serve] hostnames`", "readable"):
        assert token in first, token
    folder = _flat(section(text, "## The refresh folder"))
    assert "live generation" in folder
    for name in ("`lock`", "`update.json`", "`last-run.log`", "`current`"):
        assert name in folder.split("serves", 1)[1], name


def test_serve_doc_commands_parse():
    for line, args in _commands_parse("serve"):
        assert args.config == "<config>", line


def test_serve_doc_service_examples_hold_no_path_or_host():
    _examples_hold_no_path_or_host("## Starting the server at boot")


def test_serve_doc_states_the_code_values():
    import tomllib

    from gantry import serve
    from gantry.config import SERVE_KEYS

    text = markdown_text(REFRESH_DOC)
    blocks = [block for block in re.findall(r"^```toml\n(.*?)^```$", text, flags=re.M | re.S) if "[serve]" in block]
    assert len(blocks) == 1, blocks
    example = tomllib.loads(blocks[0])["serve"]
    defaults = {key.name: key.default for key in SERVE_KEYS}
    assert set(example) <= set(defaults) and example["port"] == defaults["port"] == 8080
    serving = _flat(section(text, "## Serving the pages"))
    (seconds,) = re.findall(r"read timeout of ([0-9]+) seconds", serving)
    assert int(seconds) == serve.READ_TIMEOUT_SECONDS


def test_serve_doc_states_the_live_page():
    from gantry import live_data, live_page
    from gantry.views import lanes

    text = markdown_text(REFRESH_DOC)
    said = _flat(section(text, "### The live lane board"))
    for token in ("`live_pages = true`", f"`{live_data.FILE}`", f"for {live_page.KEEP_SECONDS} seconds",
                  "`[live] fetch_timeout_seconds`", "`max_age_seconds`", "404", "restart"):
        assert token in said, token
    rows = [cells[0].strip("`") for table in md_tables(section(text, "### The live lane board")) for cells in table.rows]
    assert [row for row in rows if row in live_page.REASONS] == list(live_page.REASONS)
    files = _flat(section(text, "## The refresh folder"))
    assert f"`{live_data.FILE}`" in files and "[the live lane board](#the-live-lane-board)" in files
    board = _flat(section(markdown_text(ROOT / "docs" / "lane-board.md"), "### When a server draws it"))
    for form in (live_page.READ_LINE + live_page.UPDATED, live_page.NOT_KNOWN, live_page.COPY_LINE):
        assert "`" + form.strip() + "`" in board, form
    assert lanes.PAGE in said


def test_no_doc_says_that_live_pages_are_still_to_come():
    """#290 makes them real: nothing still says that no command fetches or asks."""
    stale = ("comes with #290", "until `gantry serve` uses them", "no command fetches one yet",
             "nothing asks prometheus yet", "no command fetches it yet", "no command asks it yet",
             "no gantry command fetches a snapshot from an address yet")
    paths = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md")), *sorted((ROOT / "gantry").rglob("*.py"))]
    for path in paths:
        text = " ".join(markdown_text(path).split()).lower()
        for phrase in stale:
            assert phrase not in text, (path.name, phrase)


def test_readme_and_index_list_serve():
    from test_plugin_versioning import UNINSTALL_BEGIN, UNINSTALL_END, UPGRADE_BEGIN, UPGRADE_END, marked_block

    index = markdown_text(ROOT / "docs" / "README.md")
    (item,) = [item for item in index.split("\n- ") if item.startswith("[refresh-and-serve.md]")]
    assert "`gantry serve`" in _flat(item)
    readme = markdown_text(ROOT / "README.md")
    runs = _flat(readme.split("What a run does", 1)[1].split("<!--", 1)[0])
    assert "`gantry serve --config <file>`" in runs
    contract = _flat(readme.split("a command's contract:", 1)[1].split(";", 1)[0])
    assert "`gantry serve`" in contract
    upgrade = _flat(marked_block(readme, UPGRADE_BEGIN, UPGRADE_END))
    uninstall = _flat(marked_block(readme, UNINSTALL_BEGIN, UNINSTALL_END))
    assert "`gantry serve`" in upgrade and "gantry-serve.service" in uninstall and '"Gantry serve"' in uninstall


STRATEGIC_DOC = ROOT / "docs" / "strategic-page.md"


def test_strategic_doc_covers_the_thieves_points():
    """#29's explanatory limbs, one pinned phrase each, in the page doc's thieves section."""
    text = " ".join(section(markdown_text(STRATEGIC_DOC), "## Time thieves").split())
    for phrase in (
        "the only labelled parts that count toward a flag",  # STUCK and an uncommitted WBS.md
        "STUCK markers",
        "uncommitted `WBS.md`",
        "read per leaf",  # the parked rule
        "absent at `HEAD` is not parked",
        "`<history directory>/<issue>/checklist.md`",
        "`~` alone overcounts",
        "a pending leaf whose committed checklist shows progress counts",
        "`[A-Za-z0-9][A-Za-z0-9_.-]*`",  # the issue-id rule
        "not checked against a commit",
        "7 × N days ending on the as-of date",
        "as-of − 7N + 1",
        "`read_with_problems`", "`not_read`", "`not_configured`", "`absent`",
        "`ls-tree` prefilter",
        "fires on a site that is not built",
        "[wbs-history.md](wbs-history.md)",
    ):
        assert phrase in text, phrase


def test_docs_state_what_29_shows():
    """No doc says a page has yet to show fires, or that `wbs update` writes `P` for a parked checklist (#29)."""
    thieves_section = " ".join(section(markdown_text(STRATEGIC_DOC), "## Time thieves").split())
    assert "`history read failed: <Type>`" in thieves_section
    assert "until `wbs update` writes `P`" not in thieves_section
    assert "it never writes `P` for a parked checklist" in thieves_section
    assert "shallow history does not affect" in thieves_section
    config = markdown_text(ROOT / "docs" / "config.md")
    (row,) = [line for line in config.splitlines() if line.startswith("| `fires_list` |")]
    assert "no page shows them yet" not in row and "strategic page" in row
    assert "no page shows the fires list yet" not in markdown_text(ROOT / "docs" / "fires-list.md")


EFFORT_HEADING = "## Effort share and attention per finished issue"


def test_strategic_doc_covers_the_actuals_points():
    """#25's explanatory limbs (AC14), one pinned phrase each, in the page doc's effort section; then
    each cause word with devagent's text behind it, each of the six states and each limit."""
    doc = markdown_text(STRATEGIC_DOC)
    part = section(doc, EFFORT_HEADING)
    assert part is not None, EFFORT_HEADING
    text = " ".join(part.split())
    for phrase in (
        "its operator time as a percent of the built sites' operator time, each site once",  # effort share
        "Token share leaves out every token devagent charged to no issue",  # token share and what it leaves out
        "`thresholds.effort_window_weeks`",  # the window's key
        "7 × N whole days ending on the as-of date, both ends included",  # the window
        "as-of − 7N + 1",  # its first day; its last is the as-of date
        "of any kind but `opened` and `log`",  # the last work event
        "dated by its last close",  # the finish date
        "its latest `mr_merged` row on or before the as-of date",
        "A row dated after the as-of date is ignored too",  # rows after the as-of date
        "the first ten characters of its time",  # the date rule
        "No time zone is converted",
        "A skipped leaf (`[-]`) is not finished here, although devagent counts it as finished",
        "one of six states, the first that applies",  # the per-site states
        "**Effort share is complete** when operator-time shares are shown and every built site is complete or "
        "has no recorded work",
        "a host not seen here",  # the two causes of a missing session
        "a session devagent did not attribute to the issue",
        "At the release `tests/devagent.pin` names",  # the fork-key limit, at the pinned release
        "its total is understated, and the missing part is charged to that other key",
        "mtibbits/devagent#891",
        "every shown share and effort gap, on every panel, a complete site's included, carries the mark "
        "`, incomplete`",
        "on the model the page and the index are both written from, as the **gap basis**",
        "The effort gap is worked out once as well, on the same model",
        '`data-unestimated="0"`',  # the headline's effort form and attributes
        "its `data-source` names the actuals",
        "listed too, as `no actuals here` in place of its figures",  # the details list
        "the as-of date's month and the five before it",  # the six months
        "The as-of date's month is partial",
        "divided by their count, with the count shown",  # attention per finished issue
        "The two counts never overlap",  # the two side counts
        "its done leaves that hold no `issue:` id",
        "its first leaf in line order, when several leaves hold its id",
        "sorted by code point",  # the coverage line
        "In sample mode, and when the document names no time, the line leaves the time out",
        "devagent's report wins when both apply",  # the no-data cases and which reason wins
        "`no data: actuals stale`",
        "actuals reach the build machine only where session archives are gathered there",
        "a devagent-side gap",
    ):
        assert phrase in text, phrase
    # The four cause words, each with devagent's text behind it; the message is never shown.
    for cause, message in (
        ("invalid", "{path} is not a usable actuals document: {detail}; actuals are empty; run /devagent:actuals"),
        ("unreadable", "{path} could not be read: {detail}; actuals are empty"),
        ("missing", "{path} does not exist; actuals are empty; run /devagent:actuals"),
        ("stale", "{path} was generated at {at}, more than {days} days before this document; actuals are empty; "
                  "run /devagent:actuals"),
    ):
        assert f"| `{cause}` | `{message}` |" in text, cause
    assert "the forms tried in this order" in text and "The message itself is never shown" in text
    assert "read `unreadable`" in text  # a message in no form, and entries that differ
    # From devagent's schema 1.6 the entry's `cause` is read (#260); the forms above are below 1.6.
    for phrase in ("From devagent's schema 1.6 the cause is the entry's `cause`", "`unusable` reads `invalid`",
                   "a value Gantry does not know reads `unreadable`"):
        assert phrase in text, phrase
    # The six states, in the order they are tried: each after the first says so.
    states = ("**No actuals.**", "**Event history not read**", "**No sessions in the window**", "**Partial**",
              "**No recorded work**", "**Complete**")
    assert [text.count(state) for state in states] == [1] * 6
    assert [text.index(state) for state in states] == sorted(text.index(state) for state in states)
    for state in states[1:]:
        assert f"{state}, unless an earlier reason applies." in text, state
    assert text.count("unless an earlier reason applies") == 5
    # The limits: the issue's three, then what devagent's document cannot show.
    limits = " ".join(part.split("\n### Limits\n")[1].split())
    for number, limit in enumerate((
        "**The count of issues worked without actuals here is a lower bound.**",
        "**Attention per finished issue is a lower bound.**",
        "**A late `closed` row moves an issue's whole time.**",
        "**A tracker outage on devagent's side is not shown.**",
        "**Seen time that no row places is in no share.**",
        "**The actuals' age is not judged against the as-of date.**",
        "**Fork-tracker issues are understated at the pinned release.**",
    ), 1):
        assert f"{number}. {limit}" in limits, limit
    assert "so the document cannot show it" in limits and "the coverage line states the time" in limits
    # One section: the earlier parts are folded into it, with the anchors other sections link.
    lines = doc.split("\n")
    assert lines.count(EFFORT_HEADING) == 1
    for folded in ("Effort and attention figures", "When there are no actuals", "The effort gap and the gap basis"):
        assert f"## {folded}" not in lines, folded
    for kept in ("### When there are no actuals", "### The effort gap and the gap basis"):
        assert part.split("\n").count(kept) == 1 and lines.count(kept) == 1, kept
    anchors = heading_anchors(doc)
    for anchor in ("effort-share-and-attention-per-finished-issue", "when-there-are-no-actuals",
                   "the-effort-gap-and-the-gap-basis"):
        assert anchors.count(anchor) == 1, anchor


# What the effort section must say of an actuals object that is on no built site's leaf, and what it
# must not: the code reads such an object for the coverage hosts and for whether the document holds
# any actuals (gantry.actuals: effort_summary's hosts, no_data_reason), and for nothing else.
OFF_SITE_NEEDED = (
    "is in no sum, share, list or count",
    "its sessions' hosts are named on the coverage line",
    "it counts when the page asks whether the document holds any actuals at all",
    "no object anywhere in it has actuals here",
    "The check is over the whole document, not over the built sites' issues",
    "a site none of whose issues has an object reads `no data: no actuals for this site`",
    "No site reads `no data: no actuals in the portfolio JSON`",
)
OFF_SITE_FALSE = (
    "is in no figure",  # it is in the coverage figure, and can change the page's reason
    "or no issue in it has actuals here",  # the check is over every object, not a built site's issues
)


def off_site_object_problems(doc):
    """What the page doc's effort section gets wrong about an object off the built sites' leaves:
    one line per needed statement it lacks and per false one it holds."""
    part = section(doc, EFFORT_HEADING)
    if part is None:
        return [f"no '{EFFORT_HEADING}' section"]
    text = " ".join(part.split())
    return ([f"missing: {phrase}" for phrase in OFF_SITE_NEEDED if phrase not in text]
            + [f"false: {phrase}" for phrase in OFF_SITE_FALSE if phrase in text])


def test_strategic_doc_scopes_objects_off_the_built_sites():
    """An object on no built site's leaf is in no sum, share, list or count, but it is read: its
    hosts are on the coverage line, and one such object with actuals makes the page one with
    actuals: no site reads `no actuals in the portfolio JSON`, and a built site with no object of
    its own reads its state's reason. The doc says so, and never that such an object is in no
    figure (#25, review of the docs)."""
    assert off_site_object_problems(markdown_text(STRATEGIC_DOC)) == []


def test_planted_false_scope_of_an_off_site_object_fails():
    # The two sentences as they first stood, with nothing of what is needed.
    planted = (f"{EFFORT_HEADING}\n\nAn object for any other id, or for a leaf of a site that is\n"
               "not built, is in no figure.\n\n2. The document was written without actuals, or no issue in it has\n"
               "   actuals here: `no data: no actuals in the portfolio JSON`.\n\n## Next\n\nis in no sum, share, "
               "list or count\n")
    assert off_site_object_problems(planted) == ([f"missing: {phrase}" for phrase in OFF_SITE_NEEDED]
                                                 + [f"false: {phrase}" for phrase in OFF_SITE_FALSE])
    # A statement after the section does not count, and a doc without the section says so.
    assert off_site_object_problems("# S\n") == [f"no '{EFFORT_HEADING}' section"]


def test_no_stale_25_claim_left():
    """#25 shows actual effort on the strategic page: nothing still says it will join later, that no
    page uses the reader's actuals part, or that the committed fixtures hold no filled slot (#25's sweep)."""
    stale = ("effort joins later", "no page uses the part yet", "no page uses it yet",
             "no page says why actuals are unavailable yet", "the committed fixtures hold only null actuals slots",
             "when the sample devagent config or a sample `wbs.md` changes",
             "the sha256 of the devagent config and of each configured `wbs.md` it read",
             "is devagent's own and keeps that path")
    paths = [ROOT / "README.md", ROOT / "samples" / "README.md", *sorted((ROOT / "docs").glob("*.md")),
             *sorted((ROOT / "gantry").rglob("*.py")), *sorted((ROOT / "tools").glob("*.py"))]
    assert len(paths) > 40
    for path in paths:
        text = " ".join(markdown_text(path).split()).lower()
        for phrase in stale:
            assert phrase not in text, (path.name, phrase)


def test_docs_state_what_25_shows():
    """What #25 changed outside the page doc's effort section: each place that described the page,
    the thief, the reader's actuals part or the sample tool before it says what they do now."""
    def flat(*parts):
        return " ".join(markdown_text(ROOT.joinpath(*parts)).split())

    # The README's view line and the docs index name the effort figures.
    (item,) = view_item(markdown_text(ROOT / "README.md"), "Strategic page")
    assert "its backlog share, not effort" in item and "per finished issue" in item and "actuals" in item
    assert "attention per finished issue" in flat("docs", "README.md")
    # FR-14: conflicting priorities follow the gap basis.
    (fr14,) = [block for block in markdown_text(ROOT / "docs" / "requirements.md").split("\n- ")
               if block.startswith("FR-14:")]
    fr14 = " ".join(fr14.split())
    assert "effort share when it is complete" in fr14 and "backlog share otherwise" in fr14
    assert "(intended share against backlog share)" not in fr14
    # The page doc outside the effort section: the stale cause, the thief's source and the data block.
    page = flat("docs", "strategic-page.md")
    assert "more than devagent's limit of days older" not in page
    assert page.count("when the gap basis has one") == 2  # the figure table's row and the thief's texts
    assert "with `; {reason}` appended, the reason being the gap basis's" not in page
    assert "#effort-and-attention-figures" not in page
    # The reader's doc: who uses the actuals part, and what the sample tool and the fixtures do now.
    worksite = flat("docs", "worksite-page.md")
    for phrase in ("`--without-actuals`", "`samples/actuals/actuals.json`", "of the sample actuals file",
                   "the run's time by the system clock", "strategic-page.md#when-there-are-no-actuals",
                   "strategic-page.md#effort-share-and-attention-per-finished-issue",
                   "or the sample actuals file changes", "`samples.json` is made with the sample actuals"):
        assert phrase in worksite, phrase
    # devagent's four message wordings are a format Gantry depends on, held by a gated test.
    formats = flat("docs", "devagent-formats.md")
    for phrase in ("`actuals_unavailable`", "`test_causes_match_the_pinned_aggregator`", "`ACTUALS_MISSING`",
                   "`ACTUALS_UNREADABLE`", "`ACTUALS_UNUSABLE`", "`ACTUALS_STALE`"):
        assert phrase in formats, phrase
    # The sample tool: a samples folder with no actuals file is refused unless told to go without.
    import sample_portfolio

    tool = " ".join(sample_portfolio.__doc__.split())
    assert "the sample actuals file is missing or cannot be read" in tool.split("Exit 0 done;")[1].split("; 2 ")[0]
    samples = flat("samples", "README.md")
    assert "`--samples`" in samples and "needs `--without-actuals`" in samples


def test_windows_installations_are_told_how_to_make_the_portfolio_json():
    """portfolio_json is required (#12) and devagent's aggregator needs bash and GNU coreutils: the
    platform section and the update list say how a Windows installation gets the document."""
    config = " ".join(markdown_text(ROOT / "docs" / "config.md").split())
    refresh = " ".join(markdown_text(ROOT / "docs" / "refresh-and-serve.md").split())
    for text in (config, refresh):
        assert "WSL" in text and "portfolio_json" in text
    # A native-Windows Gantry and a WSL aggregator resolve no absolute devdoc_dir to the same folder.
    assert "run Gantry under WSL" in config and "native-Windows Gantry cannot" in config
    assert "`gantry refresh` itself under WSL" in refresh
    assert "wsl.exe" not in refresh


# --- #148: the Python end-of-life rule, migration notes, the estimates file -----------

def _flat(text):
    """`text` with every run of whitespace read as one space."""
    return " ".join(text.split())


def _subsection(text, heading):
    """The lines after a whole-line `heading` up to the next `## ` or `### `
    heading, or "" without it; `text` comes from markdown_text."""
    lines = text.split("\n")
    if heading not in lines:
        return ""
    lines = lines[lines.index(heading) + 1:]
    end = next((i for i, line in enumerate(lines) if line.startswith(("## ", "### "))), len(lines))
    return "\n".join(lines[:end])


PYTHON_RULE = "only after Python's own support for it has ended"


def test_python_end_of_life_rule_in_both_homes():
    readme = _flat(_subsection(markdown_text(ROOT / "README.md"), "### Supported versions"))
    qa7 = own_set().requirements["gantry:QA-7"].text
    for name, text in (("README.md", readme), ("QA-7", qa7)):
        assert PYTHON_RULE in text, name
        assert "in a release that says so, as a break" in text, name
    assert "October 2027" in readme
    assert "https://peps.python.org/pep-0664/" in readme
    # The date's one home is the README.
    assert "2027" not in qa7


def test_version_rules_require_a_migration_note():
    config = _flat(_subsection(markdown_text(ROOT / "docs" / "config.md"), "## The version rule"))
    plan = _flat(_subsection(markdown_text(ROOT / "docs" / "week-plan.md"), "### The version rule"))
    assert "bumps `config_version` carries a migration note in its CHANGELOG section" in config
    assert "bumps `plan_version` carries a migration note in its CHANGELOG section" in plan


def test_estimates_file_is_a_format_gantry_defines():
    release = _flat(section(markdown_text(ROOT / "README.md"), "## Versioning & releases") or "")
    assert "names or finds" in release
    assert "](docs/worksite-page.md#the-estimates-file)" in release
    assert "such as `WBS.md` and the estimates file" not in release
    ei3 = own_set().requirements["gantry:EI-3"].text
    assert "format Gantry defines" in ei3
    assert "devagent's estimates file" not in ei3


# --- #176: FR-9 owns the P0 match ------------------------------------------------------

def test_fr9_owns_the_p0_match():
    """FR-9 says the P0 match and the P0-above-P1 order are Gantry's own on any devagent, and when
    the match changes; the daily screen still points at FR-9 (#176)."""
    fr9 = own_set().requirements["gantry:FR-9"]
    text = _flat(fr9.text)
    # #109 removed the disagreement notes, so FR-9 no longer promises them.
    assert "notes where" not in text
    assert "until devagent" not in text
    assert "even while devagent reports that value as invalid" in text
    assert "orders P0 above P1" in text
    assert "on any devagent" in text
    assert "`wbs order`" in text
    assert "its own match" in text
    assert "as devagent reads it" in text
    assert "The match changes only with this requirement" in text
    assert str(fr9.refines) == "gantry:SR-7"
    daily = _flat(markdown_text(ROOT / "docs" / "daily-screen.md"))
    assert "Gantry keeps its own rule; FR-9 says when that changes." in daily


# --- the snapshot command's documentation (#279) ------------------------------------------

SNAPSHOT_DOC = ROOT / "docs" / "live-snapshot.md"
# One claim in the same words in each home, so a home that drifts fails here.
SNAPSHOT_CLAIM = (
    "Only `gantry snapshot` and `gantry machine-serve` read without an installation config. They find devagent's folder "
    "and Claude Code's through the environment or the home folder, and read devagent's config, the state files and "
    "planning folders of the projects they are given, the session list that `claude agents --json` prints, and a part "
    "of the transcript of each session in that list. No other command finds either folder by itself, reads devagent's state files or a "
    "transcript, or starts `claude`; the others read only what an installation config names."
)
SNAPSHOT_HOMES = {
    "README.md": lambda text: section(text, "## Your data stays private"),
    "SECURITY.md": lambda text: text.split("\n## ", 1)[0],
    "docs/config.md": lambda text: text.split("\n## ", 1)[0],
    "docs/requirements.md": lambda text: text.split("\n- SR-3:", 1)[1].split("\n- SR-4:", 1)[0],
    "docs/live-snapshot.md": lambda text: text,
}


@pytest.mark.verifies("gantry:SR-3")
@pytest.mark.parametrize("name", SNAPSHOT_HOMES)
def test_snapshot_reads_are_stated_in_every_home(name):
    assert SNAPSHOT_CLAIM in _flat(SNAPSHOT_HOMES[name](markdown_text(ROOT / name)))


# What the first claim leaves open: a transcript is opened before its project is known (#280).
TRANSCRIPT_CLAIM = (
    "They open the transcript of every listed session, whatever its project, since that is where the issue it works on "
    "is found. Of a session they find to be in a project that is not named, they give the state alone."
)


@pytest.mark.verifies("gantry:SR-3")
@pytest.mark.parametrize("name", SNAPSHOT_HOMES)
def test_transcript_reads_are_stated(name):
    text = markdown_text(ROOT / name)
    if name != "docs/config.md":  # there it is in a later section
        text = SNAPSHOT_HOMES[name](text)
    assert TRANSCRIPT_CLAIM in _flat(text)


def test_confine_scan_says_no_other_command_does():
    import test_confine_scan as scan

    for reason in (scan.SNAPSHOT_CLAUDE, scan.SNAPSHOT_STATE, scan.SNAPSHOT_TRANSCRIPTS, scan.SNAPSHOT_COMMAND):
        assert "gantry snapshot and gantry machine-serve" in reason, reason
        assert "no other command" in reason or "alone" in reason, reason


def test_network_promise_names_snapshot():
    for name, part in PROMISE_HOMES.items():
        text = _flat(part(markdown_text(ROOT / name)))
        assert ("`gantry snapshot` and `gantry machine-serve` run `claude agents --json`, which may connect as Claude "
                "Code does, and open no connection of their own.") in text, name


def test_snapshot_doc_says_what_a_forced_end_does():
    limits = _flat(section(markdown_text(SNAPSHOT_DOC), "### Limits"))
    assert "On Windows, `claude` and the processes it started end too." in limits
    assert ("On Linux Gantry does not stop them, neither after a SIGKILL nor after any other signal but Ctrl+C, such as "
            "the SIGTERM that `timeout` sends: use `--timeout` instead.") in limits
    assert "systemd itself ends them with the unit, unless the unit sets `KillMode=process` or `KillMode=none`." in limits
    assert "nothing stops `claude`: use" not in limits


def test_readme_and_index_list_snapshot():
    index = markdown_text(ROOT / "docs" / "README.md")
    (item,) = [item for item in index.split("\n- ") if item.startswith("[live-snapshot.md]")]
    assert "`gantry snapshot`" in _flat(item)
    readme = markdown_text(ROOT / "README.md")
    runs = _flat(readme.split("What a run does", 1)[1].split("<!--", 1)[0])
    assert "`gantry snapshot --project <name>`" in runs
    contract = _flat(readme.split("a command's contract:", 1)[1].split(";", 1)[0])
    assert "`gantry snapshot`" in contract


def test_snapshot_doc_says_the_commit_check_refuses_one():
    assert ("`tools/commit_check.py` refuses a snapshot outside `samples/`"
            in _flat(markdown_text(SNAPSHOT_DOC)))


def test_snapshot_doc_commands_parse():
    import shlex

    from gantry import cli

    text = section(markdown_text(SNAPSHOT_DOC), "## Writing one: gantry snapshot")
    found = _command_lines(text, "snapshot")
    assert len(found) >= 2
    for _, line in found:
        words = shlex.split(line.split(" > ")[0])
        args = cli._parser().parse_args(words[words.index("gantry") + 1:])
        assert args.command == "snapshot" and args.project, line
    flat = _flat(text)
    assert f"from {cli.TIMEOUT_MIN} to {cli.TIMEOUT_MAX}, {cli.TIMEOUT_DEFAULT} by default" in flat
    (flags,) = [table.rows for table in md_tables(text) if table.header == ["Flag", "Meaning"]]
    assert [row[0].strip("`").split()[0] for row in flags] == ["--project", "--machine", "--timeout", "--no-text"]
    (meaning,) = [row[1] for row in flags if row[0] == "`--no-text`"]
    for word in ("what sessions said", "names", "waits for", "STUCK"):
        assert word in meaning, word


def test_snapshot_doc_reasons_and_states():
    """The page's state table, read back through the code; each of its fixed reasons is one the code gives."""
    import json

    from gantry import claude_sessions, devagent_state, snapshot_writer

    text = section(markdown_text(SNAPSHOT_DOC), "## Writing one: gantry snapshot")
    (rows,) = [table.rows for table in md_tables(text) if table.header == ["What `claude` lists", "State"]]
    assert [row[1] for row in rows] == ["`needs_operator`", "`working`", "[the transcript](#what-a-transcript-tells) decides"]
    for says, state in rows[:-1]:
        pairs = re.findall(r"`(status|state)` is `([a-z]+)`", says)
        assert len(pairs) == 2, says
        for key, value in pairs:
            got = claude_sessions.parse_sessions(json.dumps([{key: value}]).encode())
            assert f"`{got.sessions[0].state}`" == state, (key, value)
    reasons = {*claude_sessions.REASONS, *devagent_state.REASONS, *snapshot_writer.REASONS}
    for reason in ("claude was not found on PATH", snapshot_writer.CHANGED, snapshot_writer.TIME_LIMIT):
        assert reason in reasons and f"`{reason}`" in _flat(text), reason


TELLS = "### What a transcript tells"


@pytest.mark.verifies("gantry:FR-34")
def test_snapshot_doc_states_the_transcript_rules():
    """The page's second state table, against the code: one row stops holding at a time, from the top."""
    from dataclasses import replace
    from datetime import datetime, timedelta, timezone

    from gantry import snapshot_writer as sw
    from gantry.claude_sessions import ClaudeSession
    from gantry.claude_transcripts import Facts, Job
    from gantry.live_snapshot import StoppedBefore

    text = section(markdown_text(SNAPSHOT_DOC), TELLS)
    (rows,) = [table.rows for table in md_tables(text) if table.header == ["What the transcript says", "State"]]
    now = datetime(2026, 1, 19, 12, tzinfo=timezone.utc)
    live, silent = Job(now, now), Job(now, now - sw.SILENT_AFTER - timedelta(minutes=1))
    facts = Facts(last_said="made up", said_at=now, asks=True, answered=True, jobs=(live, silent), project=None,
                  issue=None, from_start=False, stopped_before=StoppedBefore(9, "implement"), break_dropped=False, last_line_whole=True,
                  last_activity=now)
    steps = [facts]
    for change in ({"asks": False}, {"jobs": (silent,)}, {"stopped_before": None}, {"jobs": ()}, {"answered": False}):
        steps.append(replace(steps[-1], **change))
    found = ClaudeSession(id=None, name=None, cwd=None, state="unknown", waiting_for=None, at_rest=True)
    assert [row[1] for row in rows] == [f"`{sw._doing(found, step, now)[0]}`" for step in steps]
    assert rows[-1][0] == "anything else"
    for row, words in zip(rows, ("asks", "within three hours", "phase break", "longer", "operator's last message")):
        assert words in row[0], words


@pytest.mark.verifies("gantry:EI-14")
def test_snapshot_doc_states_what_is_read():
    from datetime import timedelta

    from gantry import claude_transcripts as ct
    from gantry import snapshot_writer as sw

    text = _flat(section(markdown_text(SNAPSHOT_DOC), TELLS))
    mb = 1024 * 1024
    assert f"the first {ct.START_BYTES // mb} MB and the last {ct.END_BYTES // mb} MB" in text
    assert (ct.START_BYTES % mb, ct.END_BYTES % mb) == (0, 0)
    assert sw.SILENT_AFTER == timedelta(hours=3) and "three hours" in text
    assert f"the last {sw.SAID_CHARACTERS:,} characters" in text
    for phrase in ("2.1.211 to 2.1.358", "made up", "`CLAUDE_CONFIG_DIR`", "no promised interface"):
        assert phrase in text, phrase
    whole = _flat(section(markdown_text(SNAPSHOT_DOC), "## Writing one: gantry snapshot"))
    assert f"{sw.CLAUDE_SHARE:.0%} of it" in whole and f"{sw.TRANSCRIPT_SHARE:.0%} of it" in whole


@pytest.mark.verifies("gantry:FR-34")
def test_snapshot_doc_states_the_asks_rule():
    """Each example on the page, judged by the code; `\\n` in one is a line end."""
    from gantry.claude_transcripts import asks

    text = section(markdown_text(SNAPSHOT_DOC), TELLS)
    (rows,) = [table.rows for table in md_tables(text) if table.header == ["The message ends with", "Asks"]]
    assert {row[1] for row in rows} == {"yes", "no"} and len(rows) >= 6
    for example, verdict in rows:
        said = example.strip("`").strip(" ").replace("\\n", "\n")
        assert asks("The crane is up.\n\n" + said) == (verdict == "yes"), example


def test_snapshot_doc_states_its_limits():
    text = _flat(section(markdown_text(SNAPSHOT_DOC), "## Writing one: gantry snapshot"))
    for phrase in ("private text", "ssh", "a session of its own", "Python 3.13", "does not answer",
                   "Exit 0", "Exit 2", "Gantry itself changes nothing", "`DA_HOME`", "larger than 8 MB",
                   "another project's too", "outside its `worktree_root`", "typed by hand", "may be an old one",
                   "is missed", "a timer of its own", "no question mark", "in devagent's form", "by its folder alone",
                   "ended with its session's process", "a list of options after it", "said for the other project",
                   "or a session's transcript names", "in a linked subfolder"):
        assert phrase in text, phrase


def test_no_stale_snapshot_statement():
    paths = [ROOT / "README.md", ROOT / "SECURITY.md", *sorted((ROOT / "docs").glob("*.md")),
             *sorted((ROOT / "gantry").rglob("*.py"))]
    for path in paths:
        text = _flat(markdown_text(path))
        for stale in ("#279 adds", "nothing here reads the environment", "is the only Gantry code that reads them",
                      "No default config is ever read", "reads no transcript", "#280 reads them",
                      "It opens nothing of any other project", "Only `gantry snapshot` reads",
                      "`gantry snapshot` alone reads", "#281 is to be", "alone finds devagent's folder",
                      "no other command starts claude", "when `gantry snapshot` starts it"):
            assert stale not in text, (path.name, stale)


# --- the machine service's documentation (#281) ------------------------------------------

SERVICE_DOC = ROOT / "docs" / "machine-service.md"
SERVICE_SECTIONS = ("What it answers", "The flags", "One snapshot for many readers", "The metrics", "Who can reach it",
                    "Starting it at boot", "Stopping it", "Exit codes", "Limits")
# What fills the placeholders of the page's commands; one that is not here fails the test.
SERVICE_PLACEHOLDERS = {"<python>": "python3", "<address>": "127.0.0.1", "<port>": "8377", "<hostname>": "gannet.example",
                        "<machine>": "gannet", "<project>": "harbor"}


def _service(heading):
    return section(markdown_text(SERVICE_DOC), f"## {heading}")


@pytest.mark.verifies("gantry:FR-39")
def test_machine_service_doc_states_the_code_values():
    import argparse

    from gantry import cli, http_rules, machine_serve, snapshot_keeper

    answers = _service("What it answers")
    assert f"`{machine_serve.SNAPSHOT_PATH}`" in answers
    (rows,) = [table.rows for table in md_tables(answers) if table.header == ["Status", "When"]]
    # In the order of the checks; each refusal is one the service has a body for.
    assert [int(row[0]) for row in rows] == [421, 405, 404, 503, 200]
    assert {int(row[0]) for row in rows} - {200} == set(machine_serve.BODIES)
    for name, value in http_rules.HEADERS:
        assert f"`{name}: {value}`" in answers, name
    shared, limits = _flat(_service("One snapshot for many readers")), _flat(_service("Limits"))
    assert snapshot_keeper.RECENT_SECONDS == 120
    for said, where in (
            (f"at most {machine_serve.KEEP_SECONDS} seconds old", shared),
            (f"waits {snapshot_keeper.WAIT_SECONDS} seconds at most", shared),
            ("less than two minutes old", shared),
            (f"gets {cli.TIMEOUT_DEFAULT} seconds", shared),
            (f"{machine_serve.MAX_CONNECTIONS} connections at a time", limits),
            (f"{http_rules.READ_TIMEOUT_SECONDS} seconds in all", limits),
            (f"{machine_serve.STOP_SECONDS} seconds at most", _flat(_service("Stopping it")))):
        assert said in where, said
    (flags,) = [table.rows for table in md_tables(_service("The flags")) if table.header == ["Flag", "Meaning"]]
    (commands,) = [a for a in cli._parser()._actions if isinstance(a, argparse._SubParsersAction)]
    own = [a.option_strings[-1] for a in commands.choices["machine-serve"]._actions if a.dest != "help"]
    assert sorted(row[0].strip("`").split()[0] for row in flags) == sorted(own)


@pytest.mark.verifies("gantry:FR-39")
def test_machine_service_doc_covers_the_setup_points():
    text = markdown_text(SERVICE_DOC)
    headings = [line[3:] for line in unfenced_lines(text) if line and line.startswith("## ")]
    assert headings == list(SERVICE_SECTIONS)
    drive = ("A read from a drive that does not answer blocks every later snapshot until it ends or the service is "
             "restarted.")
    for heading, phrases in {
        "What it answers": ("`GET` and `HEAD`", "`Host`", "`taken_at`", "true time", "no query",
                             "missing, malformed or not supported",
                             "otherwise malformed or too long gets the error of Python's own server"),
        "The flags": ("`[machine.<name>]`", "`url`", "never listens on every interface"),
        "Who can reach it": ("no login", "other users of the same machine", "what sessions said",
                             "private network that encrypts traffic", "only the reading server", "`--hostname`",
                             "`gantry serve` fetches the snapshot", "live-snapshot.md#fetching-one"),
        "Starting it at boot": ("the user whose sessions it reports", "`DA_HOME`", "`CLAUDE_CONFIG_DIR`", "`claude was not found on PATH`",
                                "Restart=on-failure", "RestartSec=10s", "StartLimitIntervalSec=0",
                                'Environment="PATH=<PATH>"', "loginctl enable-linger", "/SC ONSTART", "/DELAY 0001:00",
                                "/RU <user>", "260 characters", "gantry-machine-serve.service",
                                '"Gantry machine-serve"', "stays down until the next boot or a hand start"),
        "Stopping it": ("Ctrl+C", "SIGTERM", "the processes it started", "by force", "live-snapshot.md#limits"),
        "Exit codes": ("130",),
        "Limits": (drive, "503", "two minutes", "cut off", "8 MB", "`UnknownProject`", "standard error"),
    }.items():
        said = _flat(_service(heading))
        for phrase in phrases:
            assert phrase in said, (heading, phrase)
    assert set(_exit_rows(text)) == {0, 1, 2, 130}


def test_machine_service_doc_commands_parse():
    assert "test_machine_service_doc_commands_parse" in markdown_text(SERVICE_DOC)  # the editor's note
    for line, args in _commands_parse("machine-serve", SERVICE_DOC, SERVICE_PLACEHOLDERS):
        assert args.project, line


def test_machine_service_examples_hold_no_path_or_host():
    _examples_hold_no_path_or_host("## Starting it at boot", SERVICE_DOC, (*SERVICE_PLACEHOLDERS, "<PATH>", "<user>"))
    assert not re.search(r"\b[0-9]{1,3}(\.[0-9]{1,3}){3}\b", _service("Starting it at boot"))


def test_readme_and_index_list_machine_serve():
    from test_plugin_versioning import UNINSTALL_BEGIN, UNINSTALL_END, UPGRADE_BEGIN, UPGRADE_END, marked_block

    index = markdown_text(ROOT / "docs" / "README.md")
    (item,) = [item for item in index.split("\n- ") if item.startswith("[machine-service.md]")]
    assert "`gantry machine-serve`" in _flat(item)
    readme = markdown_text(ROOT / "README.md")
    runs = _flat(readme.split("What a run does", 1)[1].split("<!--", 1)[0])
    assert "`gantry machine-serve`" in runs and "docs/machine-service.md" in runs
    contract = _flat(readme.split("a command's contract:", 1)[1].split(";", 1)[0])
    assert "`gantry machine-serve`" in contract
    upgrade = _flat(marked_block(readme, UPGRADE_BEGIN, UPGRADE_END))
    uninstall = _flat(marked_block(readme, UNINSTALL_BEGIN, UNINSTALL_END))
    assert "`gantry machine-serve`" in upgrade
    assert "gantry-machine-serve.service" in uninstall and '"Gantry machine-serve"' in uninstall


# --- the machine service's metrics (#339) ---------------------------------------------


@pytest.mark.verifies("gantry:EI-15")
def test_metrics_doc_lists_every_metric():
    """The code's side is an answer with nothing left out, so neither list can miss a name of the other."""
    from gantry import metrics
    from test_metrics import given as metrics_of
    from test_metrics import snapshot

    given = metrics_of(snapshot())
    (rows,) = [table.rows for table in md_tables(_service("The metrics"))
               if table.header == ["Metric", "Value", "Left out when"]]
    names = [row[0].strip("`").split("{")[0] for row in rows]
    assert names == list(dict.fromkeys(name for name, _, _ in given)) == list(metrics.HELP)
    labelled = {name: label for name, label, _ in given if label}
    assert labelled == {metrics.SESSIONS: "state"}
    assert [row[0] for row in rows if "{" in row[0]] == [f'`{metrics.SESSIONS}{{state="<state>"}}`']


@pytest.mark.verifies("gantry:FR-40")
def test_metrics_doc_says_when_each_is_left_out():
    from gantry import machine_serve, metrics

    said = _flat(_service("The metrics"))
    (sentence,) = re.findall(r"Only (`[^.]*) hide no question\.", said)
    assert sorted(re.findall(r"`([a-z_]+)`", sentence)) == sorted(metrics.HIDE_NO_QUESTION)
    for phrase in ("counts as `unknown`", "until devagent moves its file", "`gantry_snapshot_ok` can be 1 for a snapshot "
                   "up to two minutes old", "`gantry_snapshot_taken_timestamp_seconds` too",
                   "(machine-health.md#setting-it-up)", "a count above 0 is given and can be too low",
                   "A question in such a folder is not counted, and the count can then be 0"):
        assert phrase in said, phrase
    shared = _flat(_service("One snapshot for many readers"))
    assert (f"at most {machine_serve.KEEP_SECONDS} seconds old for `{machine_serve.SNAPSHOT_PATH}`, or "
            f"{machine_serve.METRICS_KEEP_SECONDS} seconds for `{machine_serve.METRICS_PATH}`") in shared
    assert "`gantry_snapshot_ok 0`" in shared
    answers = _flat(_service("What it answers"))
    assert f"`{machine_serve.METRICS_PATH}`" in answers and f"`{metrics.CONTENT_TYPE}`" in answers


def test_metrics_example_scrapes():
    from gantry import machine_serve, snapshot_keeper

    part = _service("The metrics")
    (example,) = re.findall(r"^```yaml\n(.*?)^```$", part, re.MULTILINE | re.DOTALL)
    assert re.findall(r"targets: (.*)", example) == ['["<hostname>:<port>"]']
    assert "metrics_path" not in example and machine_serve.METRICS_PATH == "/metrics"  # Prometheus's own default
    (interval,) = map(int, re.findall(r"scrape_interval: ([0-9]+)s$", example, re.MULTILINE))
    assert interval < machine_serve.METRICS_KEEP_SECONDS and interval * 4 <= snapshot_keeper.RECENT_SECONDS
    said = _flat(part)
    assert "`Host`" in said and "with `--hostname`, without the port" in said


@pytest.mark.verifies("gantry:FR-40")
def test_who_may_reach_the_port():
    security = markdown_text(ROOT / "SECURITY.md")
    for part in (_service("Who can reach it"), section(security, "## The machine service")):
        said = _flat(part)
        assert "only the reading server and the Prometheus server reach the port" in said
        assert "The Prometheus server can then read `/snapshot.json` too" in said
    (service,) = [item for item in _flat(section(security, "## What is in scope")).split("- **")
                  if item.startswith("The machine service.**")]
    assert "answer anything but `/snapshot.json` and `/metrics`" in service
    assert "put any text of a snapshot in the metrics" in service


def test_the_metric_names_are_kept_stable():
    kept = _flat(markdown_text(ROOT / "README.md").split("a command's contract:", 1)[1].split("One exception covers", 1)[0])
    assert "the names of the metrics that `gantry machine-serve` gives" in kept
    assert "docs/machine-service.md#the-metrics" in kept
    fragment = ROOT / "changelog.d" / "339.added.md"
    if fragment.exists():
        assert "`/metrics`" in markdown_text(fragment)


def test_no_stale_machine_service_statement():
    """What was true while the service answered one path only."""
    files = [*ROOT.glob("*.md"), *(ROOT / "docs").glob("*.md"), *(ROOT / "gantry").glob("*.py"),
             *(ROOT / "changelog.d").glob("*.md")]
    assert len(files) > 40
    for path in files:
        said = _flat(markdown_text(path)).lower()
        for stale in ("one path, `/snapshot.json`", "answers one path", "answer anything but `/snapshot.json`,",
                      "let only the reading server reach"):
            assert stale not in said, (path.name, stale)


# --- machine health (#287) -----------------------------------------------------------


def _health_doc():
    return markdown_text(ROOT / "docs" / "machine-health.md")


def test_health_doc_lists_every_query():
    """Each part of the query, once, and no other: a changed query and a stale page both fail."""
    blocks = re.findall(r"^```promql\n(.*?)\n```$", _health_doc(), re.MULTILINE | re.DOTALL)
    parts = machine_health._parts("host", "gannet", 90)
    assert blocks == [part for _, part in parts]
    queries = section(_health_doc(), "## The queries")
    assert [tag for tag, _ in parts if f"\n`{tag}`, " not in queries] == []


def test_health_doc_lists_every_limit():
    figures = section(_health_doc(), "## The figures and their limits")
    (table,) = md_tables(figures)
    defaults = {key.name: key.default for key in cfg.PROMETHEUS_KEYS}
    assert [(row[0], row[2], row[3]) for row in table.rows] == [
        (kind, f"`{key}`", str(defaults[key])) for kind, key in machine_health.FIGURES.values()]
    assert {key for _, key in machine_health.FIGURES.values()} == {key for key in defaults if key.endswith("_limit")}


def test_health_doc_says_how_to_name_a_sensor():
    """The query that lists the sensors reads the metric that the health query reads (#348)."""
    metric = 'node_hwmon_temp_celsius{host="gannet"}'
    figures = section(_health_doc(), "## The figures and their limits")
    assert "`leave_out_sensors`" in figures and f"`count by (chip, sensor) ({metric})`" in figures
    assert metric in dict(machine_health._parts("host", "gannet", 90))["sensor"]


def test_health_doc_names_the_tested_releases():
    """A release is claimed when an answer was recorded from it, and only then."""
    made = [json.loads(path.read_bytes()) for path in (ROOT / "tests" / "fixtures" / "machine_health").glob("*.json")]
    recorded = {f"Prometheus {one['prometheus']}" for one in made} | {one["exporter"] for one in made} - {"none"}
    listed = re.findall(r"^- (.+)$", section(_health_doc(), "## What was tested"), re.MULTILINE)
    assert sorted(listed) == sorted(recorded) and len(recorded) == 4


def test_health_doc_lists_every_reason_and_health():
    healths, reasons = (section(_health_doc(), f"## {title}") for title in ("The healths", "The reasons"))
    (table,) = md_tables(healths)
    assert [row[0] for row in table.rows] == [f"`{health}`" for health in machine_health.HEALTHS]
    # Every text of the module with a space in it is a reason, or a part of one.
    texts = [value for name, value in vars(machine_health).items()
             if name.isupper() and isinstance(value, str) and " " in value]
    assert len(texts) > 15
    filled = [text.format(n="<n>", way="before", limit="<limit>", reason="<reason>", figure="<figure>")
              for text in (*texts, live_snapshot.BY_SERVER)]
    assert [text for text in filled if text not in _health_doc()] == []
    assert " or ".join(machine_health.MISSING["load"]) in reasons


def test_requirements_name_prometheus():
    (line,) = [line for line in _flat(markdown_text(ROOT / "docs" / "requirements.md")).split(" - ")
               if line.startswith("EI-16: ")]
    assert "machine-health.md" in line and "never good" in line


def test_readme_lists_the_health_file_as_private():
    """It is a file a config names, so both README lists of those have it."""
    readme = markdown_text(ROOT / "README.md")
    uninstall = readme[readme.index("Uninstalling removes only the program"):readme.index("<!-- uninstall:end -->")]
    versions = readme[readme.index("the private files that config names or finds"):readme.index("the output folder: its page paths")]
    for part in (uninstall, versions):
        assert "docs/machine-health.md" in part

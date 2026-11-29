"""The plugin's release files follow devagent's release policy (#47).

`.claude-plugin/plugin.json` carries the plugin's version, a plain `X.Y.Z`
semver string (`pyproject.toml` mirrors it; tests/test_cli.py keeps the two
equal). The marketplace entry carries no version, because Claude Code uses
plugin.json's value when both are set, so a copy there can only go stale.
`CHANGELOG.md` opens with `## [Unreleased]` and has a dated section for
plugin.json's version. Both manifests name their author or owner by a name
and a profile url only, and hold no email.

Each check takes a root folder and returns a list of problem strings. The
real-tree tests call it on the repository root; the planted tests call the
same function on a temporary copy of the release files, so no planted test
edits a tracked file. The README pins at the bottom keep the release commands,
the plugin install lines and the upgrade and uninstall steps for each way to
run Gantry that the README promises.
"""

import copy
import json
import re
import shutil
from pathlib import Path

import pytest

from helpers_docs import markdown_text, section, unfenced_lines

ROOT = Path(__file__).resolve().parents[1]

SEMVER = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")  # fullmatch only; ASCII digits
RELEASE_HEADING = re.compile(r"## \[(?P<version>[^\]]+)\](?: — (?P<date>[0-9]{4}-[0-9]{2}-[0-9]{2}))?")  # fullmatch
UNRELEASED = "## [Unreleased]"
PLUGIN = ".claude-plugin/plugin.json"
MARKETPLACE = ".claude-plugin/marketplace.json"
CHANGELOG = "CHANGELOG.md"
RELEASE_FILES = (PLUGIN, MARKETPLACE, CHANGELOG)
AT = chr(64)  # the planted mailto is built at run time, so no address sits in this source


# --- the checks ----------------------------------------------------------------

def _manifest(root, rel):
    """(document, None), or (None, the one problem that stops reading it)."""
    path = Path(root) / rel
    if not path.is_file():
        return None, f"{rel}: missing"
    try:
        doc = json.loads(path.read_bytes().decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None, f"{rel}: not valid JSON"
    if not isinstance(doc, dict):
        return None, f"{rel}: not a JSON object"
    return doc, None


def _semver(value):
    return isinstance(value, str) and SEMVER.fullmatch(value) is not None


def version_problems(root):
    doc, problem = _manifest(root, PLUGIN)
    if problem:
        return [problem]
    version = doc.get("version")
    if not _semver(version):
        return [f"{PLUGIN}: version {version!r} is not a semver string"]
    return []


def marketplace_problems(root):
    doc, problem = _manifest(root, MARKETPLACE)
    if problem:
        return [problem]
    plugins = doc.get("plugins")
    if not isinstance(plugins, list) or not plugins:
        return [f"{MARKETPLACE}: plugins is empty or not a list, so no entry is checked"]
    problems = []
    for i, entry in enumerate(plugins):
        if not isinstance(entry, dict):
            problems.append(f"{MARKETPLACE}: plugins[{i}] is not an object")
        elif "version" in entry:
            name = entry.get("name") if isinstance(entry.get("name"), str) else "?"
            problems.append(f"{MARKETPLACE}: plugins[{i}] ({name}) has a version; "
                            "plugin.json carries the version")
    return problems


def _changelog_lines(root):
    """(unfenced lines, None), or (None, the one problem that stops reading it)."""
    path = Path(root) / CHANGELOG
    if not path.is_file():
        return None, f"{CHANGELOG}: missing"
    try:
        text = path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        return None, f"{CHANGELOG}: not UTF-8"
    return unfenced_lines(text), None


def release_headings(lines, version):
    """The unfenced lines that are a dated release heading for `version`."""
    found = []
    for line in lines:
        m = RELEASE_HEADING.fullmatch(line) if line is not None else None
        if m and m.group("version") == version and m.group("date"):
            found.append(line)
    return found


def changelog_problems(root):
    lines, problem = _changelog_lines(root)
    if problem:
        return [problem]
    problems = []
    first = next((line for line in lines if line is not None and line.startswith("## ")), None)
    if first != UNRELEASED:
        problems.append(f"{CHANGELOG}: the first section is not '{UNRELEASED}'")
    plugin, unreadable = _manifest(root, PLUGIN)
    if unreadable:
        return problems  # version_problems reports the manifest once
    version = plugin.get("version")
    if not isinstance(version, str):
        problems.append(f"{CHANGELOG}: plugin.json has no version to find a section for")
    elif not release_headings(lines, version):
        problems.append(f"{CHANGELOG}: no '## [{version}] — <date>' section for plugin.json's version")
    return problems


def _person_ok(value):
    return (isinstance(value, dict) and set(value) == {"name", "url"}
            and all(isinstance(value[k], str) and value[k] for k in ("name", "url"))
            and value["url"].startswith("https://"))


def authorship_problems(root):
    problems = []
    for rel, field in ((PLUGIN, "author"), (MARKETPLACE, "owner")):
        doc, unreadable = _manifest(root, rel)
        if unreadable:
            continue  # version_problems or marketplace_problems reports it once
        if not _person_ok(doc.get(field)):
            problems.append(f"{rel}: {field} must hold exactly a name and a url")
        plugins = doc.get("plugins") if rel == MARKETPLACE else None
        for i, entry in enumerate(plugins if isinstance(plugins, list) else []):
            if isinstance(entry, dict) and "author" in entry and not _person_ok(entry["author"]):
                problems.append(f"{rel}: plugins[{i}].author must hold exactly a name and a url")
        if AT in (Path(root) / rel).read_bytes().decode("utf-8"):
            problems.append(f"{rel}: holds '{AT}'; owner and author carry no email")
    return problems


def release_problems(root):
    return (version_problems(root) + marketplace_problems(root)
            + changelog_problems(root) + authorship_problems(root))


# --- the real tree -----------------------------------------------------------------

def test_release_files_have_no_problems():
    assert release_problems(ROOT) == []
    plugin = json.loads((ROOT / PLUGIN).read_text(encoding="utf-8"))
    market = json.loads((ROOT / MARKETPLACE).read_text(encoding="utf-8"))
    assert len(market["plugins"]) == 1
    assert market["plugins"][0]["name"] == plugin["name"] == "gantry"
    lines = unfenced_lines(markdown_text(ROOT / CHANGELOG))
    assert len(release_headings(lines, plugin["version"])) == 1


# --- planted cases on a copy ---------------------------------------------------------

@pytest.fixture
def release_tree(tmp_path):
    root = tmp_path / "r"
    for rel in RELEASE_FILES:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        if (ROOT / rel).is_file():  # a missing one is reported by the assert below
            shutil.copyfile(ROOT / rel, root / rel)
    assert release_problems(root) == []
    return root


def plant_json(root, rel, change):
    """Parse the copy's `rel`, apply `change` to it, write it back; assert it changed."""
    path = root / rel
    before = json.loads(path.read_text(encoding="utf-8"))
    doc = copy.deepcopy(before)
    change(doc)
    path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8", newline="\n")
    assert json.loads(path.read_text(encoding="utf-8")) != before


def plant_changelog(root, change):
    """Rewrite the copy's CHANGELOG from its LF text through `change`; assert it changed."""
    path = root / CHANGELOG
    before = markdown_text(path)
    after = change(before)
    assert after != before
    path.write_text(after, encoding="utf-8", newline="\n")


def plugin_version(root):
    return json.loads((root / PLUGIN).read_text(encoding="utf-8"))["version"]


def _set(key, value):
    return lambda doc: doc.__setitem__(key, value)


def test_planted_copy_is_clean(release_tree):
    assert release_problems(release_tree) == []


ABSENT = object()


@pytest.mark.parametrize("value", ["0.1", "v0.1.0", "01.0.0", "0.1.0.0", "0.1.0\n", "0.1.0-rc.1",
                                   "1\u0662.0.0", 1, ABSENT],  # U+0662 ARABIC-INDIC DIGIT TWO
                         ids=["two-part", "v-prefix", "leading-zero", "four-part", "trailing-newline",
                              "prerelease", "non-ascii-digit", "not-a-string", "absent"])
def test_planted_bad_version(release_tree, value):
    if value is ABSENT:
        plant_json(release_tree, PLUGIN, lambda doc: doc.pop("version"))
    else:
        plant_json(release_tree, PLUGIN, _set("version", value))
    shown = None if value is ABSENT else value
    assert version_problems(release_tree) == [f"{PLUGIN}: version {shown!r} is not a semver string"]


def test_planted_marketplace_entry_version(release_tree):
    plant_json(release_tree, MARKETPLACE, lambda doc: doc["plugins"][0].__setitem__("version", "0.1.0"))
    assert marketplace_problems(release_tree) == [
        f"{MARKETPLACE}: plugins[0] (gantry) has a version; plugin.json carries the version"]


@pytest.mark.parametrize("plugins", [[], ABSENT, {}], ids=["empty-list", "absent", "object"])
def test_planted_empty_plugins(release_tree, plugins):
    if plugins is ABSENT:
        plant_json(release_tree, MARKETPLACE, lambda doc: doc.pop("plugins"))
    else:
        plant_json(release_tree, MARKETPLACE, _set("plugins", plugins))
    assert marketplace_problems(release_tree) == [
        f"{MARKETPLACE}: plugins is empty or not a list, so no entry is checked"]


def test_planted_non_object_entry(release_tree):
    plant_json(release_tree, MARKETPLACE, _set("plugins", ["gantry"]))
    assert marketplace_problems(release_tree) == [f"{MARKETPLACE}: plugins[0] is not an object"]
    assert authorship_problems(release_tree) == []


@pytest.mark.parametrize("version", ["0.0.0", "99.0.0"])
def test_planted_version_without_changelog_section(release_tree, version):
    plant_json(release_tree, PLUGIN, _set("version", version))
    assert changelog_problems(release_tree) == [
        f"{CHANGELOG}: no '## [{version}] — <date>' section for plugin.json's version"]


def test_planted_non_string_version_has_no_section(release_tree):
    plant_json(release_tree, PLUGIN, lambda doc: doc.pop("version"))
    assert changelog_problems(release_tree) == [
        f"{CHANGELOG}: plugin.json has no version to find a section for"]


def _fenced(line):
    return f"```\n{line}\n```"


def _undated(line):
    return line.split(" — ")[0]


def _h3(line):
    return "#" + line


@pytest.mark.parametrize("disguise", [_fenced, _undated, _h3], ids=["fenced", "undated", "h3"])
def test_planted_changelog_heading_not_counted(release_tree, disguise):
    version = plugin_version(release_tree)
    lines = unfenced_lines(markdown_text(release_tree / CHANGELOG))
    [real] = release_headings(lines, version)
    plant_changelog(release_tree, lambda text: text.replace(real, disguise(real)))
    assert changelog_problems(release_tree) == [
        f"{CHANGELOG}: no '## [{version}] — <date>' section for plugin.json's version"]


def test_planted_unreleased_not_first(release_tree):
    def move(text):
        text = text.replace(UNRELEASED + "\n\n", "", 1)
        return text.rstrip("\n") + "\n\n" + UNRELEASED + "\n"
    plant_changelog(release_tree, move)
    assert changelog_problems(release_tree) == [f"{CHANGELOG}: the first section is not '{UNRELEASED}'"]


def test_planted_changelog_missing(release_tree):
    (release_tree / CHANGELOG).unlink()
    assert changelog_problems(release_tree) == [f"{CHANGELOG}: missing"]


def test_planted_changelog_not_utf8(release_tree):
    (release_tree / CHANGELOG).write_bytes(b"# Changelog\n\n\xff\xfe\n")
    assert changelog_problems(release_tree) == [f"{CHANGELOG}: not UTF-8"]


def _mailto_owner(doc):
    doc["owner"]["url"] = "mailto:" + "someone" + AT + "example.org"


AUTHORSHIP_CASES = {
    "author-email": (PLUGIN, lambda doc: doc["author"].__setitem__("email", "x"),
                     [f"{PLUGIN}: author must hold exactly a name and a url"]),
    "owner-mailto": (MARKETPLACE, _mailto_owner,
                     [f"{MARKETPLACE}: owner must hold exactly a name and a url",
                      f"{MARKETPLACE}: holds '{AT}'; owner and author carry no email"]),
    "author-absent": (PLUGIN, lambda doc: doc.pop("author"),
                      [f"{PLUGIN}: author must hold exactly a name and a url"]),
    "entry-author-string": (MARKETPLACE, lambda doc: doc["plugins"][0].__setitem__("author", "x"),
                            [f"{MARKETPLACE}: plugins[0].author must hold exactly a name and a url"]),
}


@pytest.mark.parametrize("case", list(AUTHORSHIP_CASES))
def test_planted_authorship(release_tree, case):
    rel, change, expected = AUTHORSHIP_CASES[case]
    plant_json(release_tree, rel, change)
    assert authorship_problems(release_tree) == expected


@pytest.mark.parametrize("rel, content, expected", [
    (MARKETPLACE, None, f"{MARKETPLACE}: missing"),
    (PLUGIN, "[]", f"{PLUGIN}: not a JSON object"),
    (PLUGIN, '{"name": "gantry", "vers', f"{PLUGIN}: not valid JSON"),
], ids=["marketplace-missing", "plugin-array", "plugin-truncated"])
def test_planted_unreadable_manifest(release_tree, rel, content, expected):
    path = release_tree / rel
    if content is None:
        path.unlink()
    else:
        path.write_text(content, encoding="utf-8", newline="\n")
    check = version_problems if rel == PLUGIN else marketplace_problems
    assert check(release_tree) == [expected]
    # The manifest's own check reports it once; the others say nothing about it.
    assert authorship_problems(release_tree) == []
    if rel == PLUGIN:
        assert changelog_problems(release_tree) == []


def test_release_keeps_versioning_checks(release_tree):
    """tools/changelog.py's release writes a section changelog_problems accepts (#160).

    It runs on a copy of the real CHANGELOG.md, so it also fails, naming the
    line, when the real ## [Unreleased] gains a line release cannot place."""
    import changelog  # here, not at the top: this module still collects when the tool is broken

    plant_json(release_tree, PLUGIN, _set("version", "9.9.9"))
    (release_tree / "changelog.d").mkdir()
    (release_tree / "changelog.d" / "1.added.md").write_bytes(b"- A planted entry.\n")
    assert changelog_problems(release_tree) == [
        f"{CHANGELOG}: no '## [9.9.9] — <date>' section for plugin.json's version"]
    changelog.release(release_tree, "9.9.9", "2026-12-01")
    assert release_problems(release_tree) == []
    lines = markdown_text(release_tree / CHANGELOG).split("\n")
    at = lines.index(UNRELEASED)
    assert lines[at + 1:at + 5] == ["", changelog.POINTER, "", "## [9.9.9] — 2026-12-01"]


# --- the README's release section and plugin install block ------------------------------

RELEASE_SECTION = "## Versioning & releases"
INSTALL_SECTION = "## Install"
PLUGIN_BEGIN = "<!-- plugin-install:begin -->"
PLUGIN_END = "<!-- plugin-install:end -->"
UPGRADE_BEGIN = "<!-- upgrade:begin -->"
UPGRADE_END = "<!-- upgrade:end -->"
UNINSTALL_BEGIN = "<!-- uninstall:begin -->"
UNINSTALL_END = "<!-- uninstall:end -->"
OLD_PROMISE = "comes with the first release"
OLD_CAVEAT = "not yet exercised"

INSTALL_LINES = (
    "claude plugin marketplace add mtibbits/gantry",
    "claude plugin install gantry@gantry",
    "/gantry:build <installation config>",
    "claude --plugin-dir <clone>",
    "Python 3.11 or later",
)
RELEASE_LINES = (
    "claude plugin validate --strict .",
    "claude plugin tag --push",
    'gh release create gantry--v<version> --verify-tag --title "gantry <version>" --notes-file "<section file>"',
    "gh workflow run quickstart.yml --ref gantry--v<version>",
    "claude plugin marketplace update gantry",
    "claude plugin update gantry@gantry",
    "claude plugin list",
    'git clone --branch gantry--v<version> https://github.com/mtibbits/gantry.git "<clone>"',
    "python3 tools/demo_build.py",
    'git -C "<clone>/samples" rev-parse --show-toplevel',
    "/gantry:build <clone>/samples/gantry.sample.toml",
    'python3 tools/commit_check.py names --text "<file>"',
    "python3 tools/changelog.py release <version> <date>",
    "python3 tools/changelog.py preview",
    # Only the history-less sample site loses its history with <clone>/.git.
    "the history-less sample site",
)

# Each way to run Gantry is one `- **<label>**` item in the upgrade and the
# uninstall block. Its fenced commands must be exactly its pinned commands, in
# order, so a command dropped, reordered or moved to another way's item is
# reported; its prose literals are pinned inside its own item (#148).
CLONE_WAY = "From a clone, in place:"
PIP_WAY = "With pip, in a virtual environment:"
PLUGIN_WAY = "As a marketplace plugin:"
PLUGIN_DIR_WAY = "As a clone loaded with `--plugin-dir`:"
UPGRADE_WAYS = (  # (label, fenced commands in order, prose literals)
    (CLONE_WAY, ("git pull",), ()),
    # `rm -rf build` first: a stale build/lib keeps a module main deleted installed.
    (PIP_WAY, ("git pull", "rm -rf build", "pip install --upgrade ."), ()),
    (PLUGIN_WAY, ("claude plugin marketplace update gantry", "claude plugin update gantry@gantry"),
     ("#174", "](#checks-every-release-runs)")),
    (PLUGIN_DIR_WAY, ("git pull",), ()),
)
UNINSTALL_WAYS = (
    (CLONE_WAY, (), ()),
    (PIP_WAY, ("pip uninstall gantry",), ()),
    (PLUGIN_WAY, ("claude plugin uninstall gantry@gantry", "claude plugin marketplace remove gantry --scope user"),
     ("Claude Code 2.1.332",)),
    (PLUGIN_DIR_WAY, (), ("stop passing `--plugin-dir`",)),
)
# Block-wide prose literals: the refresh job's tag is fetched before its
# checkout; uninstalling leaves the folders Gantry writes, and the refresh job
# is stopped before its folder is deleted, or its next run makes it again.
UPGRADE_LINES = ("git -C <clone> fetch --tags",)
UNINSTALL_LINES = ("`output_dir`", "`[refresh] dir`", "its next run would create it again")
BLOCKS = (
    ("upgrade", UPGRADE_BEGIN, UPGRADE_END, UPGRADE_WAYS, UPGRADE_LINES),
    ("uninstall", UNINSTALL_BEGIN, UNINSTALL_END, UNINSTALL_WAYS, UNINSTALL_LINES),
)
# Every fenced claude and pip command in the blocks was checked against its
# tool's `--help` when it was written; a new one joins a way's commands.
WAY_COMMANDS = tuple(c for _, _, _, ways, _ in BLOCKS for _, commands, _ in ways for c in commands)


def marked_block(text, begin_marker, end_marker):
    """The `## Install` lines between one whole-line begin marker and one end
    marker after it, or None."""
    install = section(text, INSTALL_SECTION)
    lines = install.split("\n") if install is not None else []
    if lines.count(begin_marker) != 1 or lines.count(end_marker) != 1:
        return None
    begin, end = lines.index(begin_marker), lines.index(end_marker)
    return "\n".join(lines[begin + 1:end]) if begin < end else None


def plugin_block(text):
    """The `## Install` lines between the plugin-install markers, or None."""
    return marked_block(text, PLUGIN_BEGIN, PLUGIN_END)


def way_items(block, label):
    """Every item of `block` whose first line starts `- **<label>**`, up to the
    next line that starts `- ` or is not indented."""
    items, current = [], None
    for line in block.split("\n"):
        if current is not None and (not line.strip() or line[:1] in (" ", "\t")):
            current.append(line)
            continue
        if current is not None:
            items.append("\n".join(current))
            current = None
        if line.startswith(f"- **{label}**"):
            current = [line]
    if current is not None:
        items.append("\n".join(current))
    return items


def fenced_commands(block):
    """The non-blank lines inside the block's code fences, stripped, fence lines left out."""
    return [line.strip() for line, plain in zip(block.split("\n"), unfenced_lines(block))
            if plain is None and line.strip() and not line.strip().startswith("```")]


def way_problems(text):
    """The upgrade and uninstall blocks: each way's item and its literals."""
    problems = []
    for name, begin, end, ways, lines in BLOCKS:
        block = marked_block(text, begin, end)
        if block is None:
            problems.append(f"README.md: no {name} block between '{begin}' and '{end}' "
                            f"under '{INSTALL_SECTION}'")
            continue
        for label, commands, literals in ways:
            items = way_items(block, label)
            if len(items) != 1:
                problems.append(f"README.md: the {name} block has {len(items)} items "
                                f"starting '- **{label}**', not 1")
                continue
            fenced = tuple(fenced_commands(items[0]))
            if fenced != commands:
                problems.append(f"README.md: the {name} block's {label!r} item runs {fenced!r}, not {commands!r}")
            for literal in literals:
                if literal not in items[0]:
                    problems.append(f"README.md: the {name} block's {label!r} item lacks {literal!r}")
        for literal in lines:
            if literal not in block:
                problems.append(f"README.md: the {name} block lacks {literal!r}")
    upgrade = marked_block(text, UPGRADE_BEGIN, UPGRADE_END) or ""
    release = section(text, RELEASE_SECTION) or ""
    if OLD_CAVEAT in (upgrade + "\n" + release).lower():
        problems.append(f"README.md: still says the plugin's update path is {OLD_CAVEAT}")
    return problems


def readme_problems(text):
    problems = []
    count = text.split("\n").count(RELEASE_SECTION)
    if count != 1:
        problems.append(f"README.md: '{RELEASE_SECTION}' is a whole line {count} times, not once")
    release = section(text, RELEASE_SECTION)
    for literal in RELEASE_LINES if release is not None else ():
        if literal not in release:
            problems.append(f"README.md: the release section lacks {literal!r}")
    block = plugin_block(text)
    if block is None:
        problems.append(f"README.md: no plugin install block between '{PLUGIN_BEGIN}' and "
                        f"'{PLUGIN_END}' under '{INSTALL_SECTION}'")
    for literal in INSTALL_LINES if block is not None else ():
        if literal not in block:
            problems.append(f"README.md: the plugin install block lacks {literal!r}")
    if OLD_PROMISE in text:
        problems.append(f"README.md: still says a marketplace install {OLD_PROMISE}")
    return problems + way_problems(text)


@pytest.fixture
def readme():
    text = markdown_text(ROOT / "README.md")
    assert readme_problems(text) == []
    return text


def test_readme_release_section():
    assert readme_problems(markdown_text(ROOT / "README.md")) == []


CUTTING = "### Cutting a release"


def release_step(text, n):
    """"Cutting a release" step n's list item, from `n. ` to `n+1. `, whitespace
    collapsed; "" when the step cannot be found once."""
    lines = (section(text, RELEASE_SECTION) or "").split("\n")
    if lines.count(CUTTING) != 1:
        return ""
    lines = lines[lines.index(CUTTING) + 1:]
    lines = lines[:next((i for i, line in enumerate(lines) if line.startswith("### ")), len(lines))]
    starts = [i for i, line in enumerate(lines) if line.startswith(f"{n}. ")]
    ends = [i for i, line in enumerate(lines) if line.startswith(f"{n + 1}. ")]
    if len(starts) != 1 or len(ends) != 1 or ends[0] < starts[0]:
        return ""
    return " ".join(" ".join(lines[starts[0]:ends[0]]).split())


def test_readme_release_steps_name_the_tool(readme):
    # Anchored on the steps, so the convention line repeating a command cannot
    # keep these green after a step loses it (#160).
    assert "python3 tools/changelog.py release <version> <date>" in release_step(readme, 1)
    step2 = release_step(readme, 2)
    assert "python3 tools/changelog.py preview" in step2
    assert "python3 tools/changelog.py release <version> --fold" in step2


def test_release_tag_literals_use_plugin_name():
    name = json.loads((ROOT / PLUGIN).read_text(encoding="utf-8"))["name"]
    prefixes = [p for line in RELEASE_LINES for p in re.findall(r"(?<![\w-])([\w-]+?)--v<version>", line)]
    assert len(prefixes) >= 3
    assert set(prefixes) == {name}


def test_install_literals_use_marketplace_name():
    """`<plugin>@<marketplace>` and `marketplace update <marketplace>` name the real marketplace."""
    market = json.loads((ROOT / MARKETPLACE).read_text(encoding="utf-8"))
    lines = INSTALL_LINES + RELEASE_LINES + WAY_COMMANDS
    named = [m for line in lines for m in re.findall(r"\bgantry" + AT + r"([\w-]+)", line)]
    named += [m for line in lines for m in re.findall(r"marketplace (?:update|remove) ([\w-]+)", line)]
    assert len(named) >= 6
    assert set(named) == {market["name"]}


def test_planted_readme_release_literal_dropped(readme):
    literal = RELEASE_LINES[0]
    assert readme_problems(readme.replace(literal, "")) == [f"README.md: the release section lacks {literal!r}"]


def test_planted_readme_install_literal_dropped(readme):
    literal = INSTALL_LINES[0]
    assert readme_problems(readme.replace(literal, "")) == [
        f"README.md: the plugin install block lacks {literal!r}"]


def test_planted_readme_python_rule_only_outside_block(readme):
    """The plain-CLI sentence above the block cannot stand in for the plugin's Python rule."""
    literal = "Python 3.11 or later"
    head, tail = readme.split(PLUGIN_BEGIN)
    block, rest = tail.split(PLUGIN_END)
    planted = head + PLUGIN_BEGIN + block.replace(literal, "Python") + PLUGIN_END + rest
    assert literal in section(planted, INSTALL_SECTION)
    assert readme_problems(planted) == [f"README.md: the plugin install block lacks {literal!r}"]


def test_planted_readme_old_promise_restored(readme):
    planted = readme.replace(PLUGIN_END, f"A marketplace install {OLD_PROMISE}.\n{PLUGIN_END}")
    assert readme_problems(planted) == [f"README.md: still says a marketplace install {OLD_PROMISE}"]


def test_planted_readme_release_heading_duplicated(readme):
    planted = readme.rstrip("\n") + f"\n\n{RELEASE_SECTION}\n"
    assert readme_problems(planted) == [f"README.md: '{RELEASE_SECTION}' is a whole line 2 times, not once"]


def test_planted_readme_release_heading_missing(readme):
    planted = readme.replace(f"{RELEASE_SECTION}\n", "## Versioning and releases\n")
    assert readme_problems(planted) == [f"README.md: '{RELEASE_SECTION}' is a whole line 0 times, not once"]


def test_planted_readme_markers_missing(readme):
    planted = readme.replace(PLUGIN_END + "\n", "")
    assert readme_problems(planted) == [
        f"README.md: no plugin install block between '{PLUGIN_BEGIN}' and '{PLUGIN_END}' under '{INSTALL_SECTION}'"]


# --- the upgrade and uninstall blocks (#148) ---------------------------------------------

def _in_block(text, begin, end, change):
    """`text` with `change` applied to the lines between the markers only."""
    head, tail = text.split(begin)
    block, rest = tail.split(end)
    return head + begin + change(block) + end + rest


def _in_item(text, begin, end, label, change):
    """`text` with `change` applied to one way's item inside a marked block only."""
    def edit(block):
        (item,) = way_items(block, label)
        return block.replace(item, change(item))
    return _in_block(text, begin, end, edit)


LITERAL_CASES = [(name, begin, end, label, literal)
                 for name, begin, end, ways, _ in BLOCKS for label, _, literals in ways for literal in literals]
COMMAND_CASES = [(name, begin, end, label, commands, i)
                 for name, begin, end, ways, _ in BLOCKS for label, commands, _ in ways for i in range(len(commands))]


@pytest.mark.parametrize("name,begin,end,label,literal", LITERAL_CASES,
                         ids=[f"{c[0]}:{c[3]}:{c[4]}" for c in LITERAL_CASES])
def test_planted_readme_way_literal_dropped(readme, name, begin, end, label, literal):
    planted = _in_item(readme, begin, end, label, lambda item: item.replace(literal, ""))
    assert readme_problems(planted) == [f"README.md: the {name} block's {label!r} item lacks {literal!r}"]


def _drop_fenced_line(item, command):
    lines = item.split("\n")
    (at,) = [i for i, line in enumerate(lines) if line.strip() == command]
    return "\n".join(lines[:at] + lines[at + 1:])


def _runs(name, label, got, want):
    return f"README.md: the {name} block's {label!r} item runs {tuple(got)!r}, not {tuple(want)!r}"


@pytest.mark.parametrize("name,begin,end,label,commands,i", COMMAND_CASES,
                         ids=[f"{c[0]}:{c[3]}:{c[4][c[5]]}" for c in COMMAND_CASES])
def test_planted_readme_way_command_dropped(readme, name, begin, end, label, commands, i):
    """A command dropped from its way's fence is reported, even when the item's
    prose, another way's item or the release section still holds it."""
    planted = _in_item(readme, begin, end, label, lambda item: _drop_fenced_line(item, commands[i]))
    want = commands[:i] + commands[i + 1:]
    assert readme_problems(planted) == [_runs(name, label, want, commands)]


def test_planted_readme_pip_rm_build_prose_cannot_stand_in(readme):
    planted = _in_item(readme, UPGRADE_BEGIN, UPGRADE_END, PIP_WAY,
                       lambda item: _drop_fenced_line(item, "rm -rf build"))
    assert "rm -rf build" in marked_block(planted, UPGRADE_BEGIN, UPGRADE_END)
    assert readme_problems(planted) == [
        _runs("upgrade", PIP_WAY, ("git pull", "pip install --upgrade ."), UPGRADE_WAYS[1][1])]


@pytest.mark.parametrize("name,begin,end,label,commands",
                         [(n, b, e, label, cmds) for n, b, e, ways, _ in BLOCKS
                          for label, cmds, _ in ways if len(cmds) > 1],
                         ids=lambda v: v if isinstance(v, str) and not v.startswith("<!--") else None)
def test_planted_readme_way_commands_reordered(readme, name, begin, end, label, commands):
    """`pip install --upgrade .` before `rm -rf build` keeps a deleted module installed."""
    def swap(item):
        a, b = commands[-2], commands[-1]
        lines = item.split("\n")
        ia = next(i for i, line in enumerate(lines) if line.strip() == a)
        ib = next(i for i, line in enumerate(lines) if line.strip() == b)
        lines[ia], lines[ib] = lines[ib], lines[ia]
        return "\n".join(lines)
    planted = _in_item(readme, begin, end, label, swap)
    want = commands[:-2] + (commands[-1], commands[-2])
    assert readme_problems(planted) == [_runs(name, label, want, commands)]


def test_planted_readme_command_moved_to_another_way(readme):
    planted = _in_item(readme, UPGRADE_BEGIN, UPGRADE_END, PIP_WAY,
                       lambda item: _drop_fenced_line(item, "rm -rf build"))
    planted = _in_item(planted, UPGRADE_BEGIN, UPGRADE_END, CLONE_WAY,
                       lambda item: item.replace("  git pull\n", "  git pull\n  rm -rf build\n", 1))
    assert readme_problems(planted) == [
        _runs("upgrade", CLONE_WAY, ("git pull", "rm -rf build"), ("git pull",)),
        _runs("upgrade", PIP_WAY, ("git pull", "pip install --upgrade ."), UPGRADE_WAYS[1][1])]


def test_planted_readme_git_pull_of_another_way_cannot_stand_in(readme):
    planted = _in_item(readme, UPGRADE_BEGIN, UPGRADE_END, CLONE_WAY,
                       lambda item: _drop_fenced_line(item, "git pull"))
    assert "git pull" in marked_block(planted, UPGRADE_BEGIN, UPGRADE_END)
    assert readme_problems(planted) == [_runs("upgrade", CLONE_WAY, (), ("git pull",))]


@pytest.mark.parametrize("literal", UPGRADE_LINES)
def test_planted_readme_upgrade_literal_dropped(readme, literal):
    planted = _in_block(readme, UPGRADE_BEGIN, UPGRADE_END, lambda block: block.replace(literal, ""))
    assert readme_problems(planted) == [f"README.md: the upgrade block lacks {literal!r}"]


@pytest.mark.parametrize("literal", UNINSTALL_LINES)
def test_planted_readme_uninstall_literal_dropped(readme, literal):
    planted = _in_block(readme, UNINSTALL_BEGIN, UNINSTALL_END, lambda block: block.replace(literal, ""))
    assert readme_problems(planted) == [f"README.md: the uninstall block lacks {literal!r}"]


def test_planted_readme_release_copy_cannot_stand_in(readme):
    literal = "claude plugin update gantry@gantry"
    planted = _in_item(readme, UPGRADE_BEGIN, UPGRADE_END, PLUGIN_WAY, lambda item: _drop_fenced_line(item, literal))
    assert literal in section(planted, RELEASE_SECTION)
    assert readme_problems(planted) == [
        _runs("upgrade", PLUGIN_WAY, ("claude plugin marketplace update gantry",), UPGRADE_WAYS[2][1])]


@pytest.mark.parametrize("name,begin,end", [(b[0], b[1], b[2]) for b in BLOCKS], ids=[b[0] for b in BLOCKS])
def test_planted_readme_way_markers_missing(readme, name, begin, end):
    planted = readme.replace(end + "\n", "")
    assert readme_problems(planted) == [
        f"README.md: no {name} block between '{begin}' and '{end}' under '{INSTALL_SECTION}'"]


@pytest.mark.parametrize("name,begin,end,ways", [(b[0], b[1], b[2], b[3]) for b in BLOCKS],
                         ids=[b[0] for b in BLOCKS])
def test_planted_readme_way_item_missing(readme, name, begin, end, ways):
    label = ways[0][0]
    planted = _in_block(readme, begin, end, lambda block: block.replace(f"- **{label}**", f"- {label}"))
    assert readme_problems(planted) == [
        f"README.md: the {name} block has 0 items starting '- **{label}**', not 1"]


@pytest.mark.parametrize("where", ["upgrade", "release"])
def test_planted_readme_caveat_restored(readme, where):
    caveat = "The update path is Not Yet Exercised."
    if where == "upgrade":
        planted = readme.replace(UPGRADE_END, f"{caveat}\n{UPGRADE_END}")
    else:
        planted = readme.replace("\n### Cutting a release\n", f"\n{caveat}\n\n### Cutting a release\n")
    assert readme_problems(planted) == [f"README.md: still says the plugin's update path is {OLD_CAVEAT}"]


@pytest.mark.parametrize("begin,end", [(UPGRADE_BEGIN, UPGRADE_END), (UNINSTALL_BEGIN, UNINSTALL_END)],
                         ids=["upgrade", "uninstall"])
def test_way_block_fenced_commands_are_the_checked_ones(readme, begin, end):
    """No fenced command sits in a block outside every way's item."""
    block = marked_block(readme, begin, end)
    in_items = [c for _, b, _, ways, _ in BLOCKS if b == begin
                for label, _, _ in ways for c in fenced_commands(way_items(block, label)[0])]
    assert sorted(fenced_commands(block)) == sorted(in_items)

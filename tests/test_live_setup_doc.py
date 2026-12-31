"""The section that sets up the live lane board (#335), in docs/refresh-and-serve.md, against the code.

`name_problems` sorts each code span of a text into the words a reader sees, a `gantry` command or a
config key, and asks the real parser and the real loader about the last two. `_seen` lists the words,
each read from the code that writes it. The planted texts and the real section go through the same
function.
"""

import argparse
import dataclasses
import re
import textwrap
from pathlib import Path

import pytest

import gantry.config
from gantry import cli, http_rules, live_fetch, live_page, live_snapshot, machine_serve, refresh
from gantry.config import ConfigError, live_pages_on, load_config
from gantry.requirements import FENCE_RE, fence_spans
from gantry.views import lanes
from helpers_config import write_config
from helpers_docs import CODE_SPAN, _blocks, markdown_text, relative_links, section, unfenced_lines
from test_lane_board import full_value

DOC = Path(__file__).resolve().parent.parent / "docs" / "refresh-and-serve.md"
HEADING = "## Setting up the live lane board"
MACHINE = "gannet"  # stands for <name>
KEY = re.compile(r"\[(?P<table>[a-z_]+(?:\.<name>)?)\](?: (?P<key>[a-z_]+))?|(?P<top>[a-z]+(?:_[a-z]+)+)")
COMMENT = re.compile(r"<!--.*?-->", re.S)
ITEM = re.compile(r"^([0-9]+)\. ")

GOOD = """\
Set `lane_plan` and `[serve] live_pages`, name the machine in `[machine.<name>] url`, leave
`[prometheus]` out, and run `gantry machine-serve --hostname`.

```toml
lane_plan = "lane-plan.toml"

[machine.gannet]
url = "http://gannet.example:8377/snapshot.json"

[serve]
live_pages = true
```
"""


def _problems_heading() -> str:
    """The heading over the lane board's list of plan problems, from a page drawn with one."""
    value = full_value()
    value["problems"] = [{"where": None, "message": "a fault"}]
    return re.search(r'id="problems"><h2>([^<]+)</h2>', lanes.render_lanes(value)).group(1)


def _seen() -> set:
    """What a reader sees on a page, in a snapshot or on a terminal, from the code that writes it."""
    fields = {field.name for field in dataclasses.fields(live_snapshot.Snapshot)}
    assert {"machine", "not_read"} <= fields
    in_part = re.search(r", ([^;{]+);", lanes.MACHINE_WORDS["in_part"]).group(1)
    return {
        "machine", "not_read", in_part, lanes.PAGE, lanes.TITLE, machine_serve.SNAPSHOT_PATH, refresh.SKIPPED,
        http_rules.SERVING.format(address="<address>", port="<port>"), live_fetch.WRONG_STATUS,
        lanes.MACHINE_WORDS["by_server"], lanes.MACHINE_WORDS["current"].split("{")[0].strip(),
        live_page.READ_LINE.split("{")[0].strip(), lanes.STATE_WORDS["needs_you"], lanes.HEALTH_WORDS["unknown"],
        lanes.HEALTH_WORDS["up"], _problems_heading(),
    }


def _commands(parser) -> dict:
    (commands,) = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    return commands.choices


def _command_problem(span) -> str | None:
    _, *words = span.split()
    command = _commands(cli._parser()).get(words[0]) if words else None
    # Looked up whole: argparse itself takes the start of a flag for the flag.
    if command is None or not all(word in command._option_string_actions for word in words[1:]):
        return f"{span}: no such command or flag"
    return None


def _key_problem(span, match, folder) -> str | None:
    """Ask the loader: a known key loads, or gives an error that names it, since 0 is of the wrong kind."""
    key = match["top"] or match["key"]
    table = (match["table"] or "").replace("<name>", MACHINE)
    dotted = ".".join(part for part in (table, key) if part)
    try:
        if match["top"]:
            load_config(write_config(folder, **{key: "0"}))
        else:
            load_config(write_config(folder, f"[{table}]\n" + (f"{key} = 0\n" if key else "")))
    except ConfigError as e:
        if "unknown key" in str(e):
            return f"{span}: unknown key"
        assert f"'{dotted}'" in str(e), (span, str(e))  # another fault must not hide an unknown key
    return None


def _fences(text) -> list:
    """Each fenced block's (language, body), with the block's own indent taken off."""
    lines = text.split("\n")
    return [(FENCE_RE.fullmatch(lines[i])["info"].strip(), textwrap.dedent("\n".join(lines[i + 1:j]) + "\n"))
            for i, j in fence_spans(lines)]


def _example_problem(language, body, folder) -> str | None:
    if language != "toml":
        return f"example: {language} is not toml"
    try:
        config = load_config(write_config(folder, body))
    except ConfigError as e:
        return "example: " + str(e).split(": ", 1)[1]
    return None if live_pages_on(config) else "example: it does not turn live pages on"


def name_problems(text, folder) -> list:
    """Every name in `text` that Gantry does not have, and each kind of name that `text` has none of."""
    text = COMMENT.sub("", text)
    problems, commands, keys, seen = [], 0, 0, _seen()
    for block in _blocks(text):
        for found in CODE_SPAN.finditer(block):
            span = " ".join(found.group(2).split())
            if span in seen:
                continue
            if span.split()[0] == "gantry":
                commands += 1
                problems.append(_command_problem(span))
            elif match := KEY.fullmatch(span):
                keys += bool(match["top"] or match["key"])
                problems.append(_key_problem(span, match, folder))
            else:
                problems.append(f"{span}: neither a key, a command nor words Gantry shows")
    examples = _fences(text)
    problems += [_example_problem(language, body, folder) for language, body in examples]
    problems += ["names no config key"] * (not keys) + ["names no command"] * (not commands)
    problems += ["holds no example"] * (not examples)
    return [problem for problem in problems if problem]


def _section() -> str:
    text = section(markdown_text(DOC), HEADING)
    assert text, f"{DOC.name} has no {HEADING!r}"
    return text


def _items(text) -> dict:
    """Each top-level numbered item's text, up to the next one or the first unindented paragraph."""
    items, current = {}, None
    after_blank = False
    for line, plain in zip(text.split("\n"), unfenced_lines(text), strict=True):
        if plain is not None and (match := ITEM.match(line)):
            current = int(match.group(1))
            assert current not in items, current
            items[current] = []
        elif plain is not None and after_blank and line[:1].strip():
            current = None
        if current is not None:
            items[current].append(line)
        after_blank = not line.strip()
    return {number: "\n".join(lines) for number, lines in items.items()}


# --- the real section ---------------------------------------------------------------------

def test_the_section_names_only_what_exists(tmp_path):
    assert name_problems(_section(), tmp_path) == []


def test_each_step_has_a_check():
    items = _items(_section())
    assert list(items) == [1, 2, 3, 4, 5, 6, 7]
    assert {number: text.count("**Check:**") for number, text in items.items()} == dict.fromkeys(items, 1)


def test_the_section_links_to_each_page():
    pages = {link.split("#")[0] for link in relative_links(_section())}
    assert pages >= {"lane-plan.md", "live-snapshot.md", "machine-service.md", "machine-health.md", "config.md",
                     "lane-board.md", "daily-screen.md"}


@pytest.mark.parametrize("registry, name, span", [
    ("KEYS", "lane_plan", "lane_plan"),
    ("SERVE_KEYS", "live_pages", "[serve] live_pages"),
    ("MACHINE_KEYS", "url", "[machine.<name>] url"),
    ("PROMETHEUS_KEYS", "url", "[prometheus] url"),
])
def test_a_removed_key_is_reported(tmp_path, monkeypatch, registry, name, span):
    keys = getattr(gantry.config, registry)
    left = tuple(key for key in keys if key.name != name)
    assert len(left) == len(keys) - 1
    monkeypatch.setattr(gantry.config, registry, left)
    assert f"{span}: unknown key" in name_problems(_section(), tmp_path)


@pytest.mark.parametrize("name", ["snapshot", "machine-serve", "refresh", "serve"])
def test_a_removed_command_is_reported(tmp_path, monkeypatch, name):
    real = cli._parser

    def without():
        parser = real()
        del _commands(parser)[name]
        return parser

    monkeypatch.setattr(cli, "_parser", without)
    problems = name_problems(_section(), tmp_path)
    assert problems and all(re.match(rf"gantry {name}( |:)", problem) for problem in problems), problems


def test_a_reworded_problems_heading_is_reported(tmp_path, monkeypatch):
    """Step 6's check is that this heading is absent, so the section must quote the page's own words."""
    heading, real = _problems_heading(), lanes._list
    monkeypatch.setattr(lanes, "_list", lambda ident, title, items: real(ident, title[::-1], items))
    assert _problems_heading() != heading
    assert name_problems(_section(), tmp_path) == [f"{heading}: neither a key, a command nor words Gantry shows"]


# --- planted texts ------------------------------------------------------------------------

def test_the_planted_text_is_good(tmp_path):
    assert name_problems(GOOD, tmp_path) == []
    assert name_problems(textwrap.indent(GOOD, "   "), tmp_path) == []


@pytest.mark.parametrize("old, new, problem", [
    ("`lane_plan`", "`lane_plans`", "lane_plans: unknown key"),
    ("`[serve] live_pages`", "`[serve] live_page`", "[serve] live_page: unknown key"),
    ("`[machine.<name>] url`", "`[machine.<name>] uri`", "[machine.<name>] uri: unknown key"),
    ("`[prometheus]`", "`[prom]`", "[prom]: unknown key"),
    ("`[prometheus]`", "`[prom] url`", "[prom] url: unknown key"),
    ("machine-serve", "snapshots", "gantry snapshots --hostname: no such command or flag"),
    ("--hostname", "--host", "gantry machine-serve --host: no such command or flag"),
    ("gantry machine-serve --hostname", "gantry", "gantry: no such command or flag"),
    ("`[prometheus]`", "`live-pages`", "live-pages: neither a key, a command nor words Gantry shows"),
    ("live_pages = true", "live_page = true", "example: unknown key 'serve.live_page'"),
    ("live_pages = true", "live_pages = false", "example: it does not turn live pages on"),
    ("```toml", "```sh", "example: sh is not toml"),
])
def test_a_wrong_name_is_reported(tmp_path, old, new, problem):
    assert GOOD.count(old) == 1
    text = textwrap.indent(GOOD.replace(old, new), "   ")  # as inside a numbered item
    assert name_problems(text, tmp_path) == [problem]


def test_a_section_that_names_nothing_fails(tmp_path):
    no_key, no_command, no_example = "names no config key", "names no command", "holds no example"
    assert name_problems("Plain words.\n", tmp_path) == [no_key, no_command, no_example]
    assert name_problems("Leave `[prometheus]` out.\n", tmp_path) == [no_key, no_command, no_example]
    prose, example = GOOD.split("\n\n", 1)
    assert name_problems(prose + "\n", tmp_path) == [no_example]
    assert name_problems("Run `gantry serve`.\n\n" + example, tmp_path) == [no_key]
    assert name_problems("Set `lane_plan`.\n\n" + example, tmp_path) == [no_command]
    assert name_problems(f"<!-- {prose} -->\n\n{example}", tmp_path) == [no_key, no_command]

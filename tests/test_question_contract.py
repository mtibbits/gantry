"""Held questions against devagent's own scripts (#284): hold.sh, portfolio.sh and answer.sh of each pinned
release write, and Gantry reads. helpers_devagent says when these tests skip and when they fail.
"""

import os
import re
import shlex
from datetime import datetime, timezone

import pytest

import helpers_devagent as hd
import helpers_hold as hh
import sample_portfolio as sp
from gantry import devagent_records as dr
from gantry.build import build_all
from gantry.config import load_config
from gantry.devagent_commands import command
from helpers_config import write_config

PINS = ("floor", "latest")
TEXTS = {"east": "Berth the crane on the east quay.", "west": "Berth it on the west quay."}


def read(held):
    assert held.done.returncode == 0, held.done.stderr
    return dr.read_stuck(held.stuck.read_bytes().decode("utf-8"))


@pytest.mark.parametrize("pin", PINS)
@pytest.mark.verifies("gantry:EI-4")
def test_hold_is_read_back(pin, tmp_path):
    tree = hd.require_devagent(pin=pin)
    start = datetime.now(timezone.utc).replace(microsecond=0)  # hold.sh writes whole seconds
    got = read(hh.held_issue(tree, tmp_path))
    assert start <= got.created <= datetime.now(timezone.utc)
    assert (got.step, got.step_name, got.reason, got.last_good) == (2, "draft", hh.REASON, "0 pull")
    assert (got.number, got.answered, got.problems) == ("01", False, ())
    assert got.question == "Which berth takes the relief crane?"
    assert got.impediment == "The north quay plan names two berths."
    assert got.evidence == "The tide table allows either."
    assert got.options == (dr.Option("east", TEXTS["east"], (), True), dr.Option("west", TEXTS["west"], (), False))


@pytest.mark.parametrize("pin", PINS)
@pytest.mark.verifies("gantry:EI-4")
def test_hold_tag_is_read_back(pin, tmp_path):
    tree = hh.with_test_tag(hd.require_devagent(pin=pin), tmp_path)
    got = read(hh.held_issue(tree, tmp_path, tag="probe: ok"))
    assert got.options[0] == dr.Option("east", TEXTS["east"], (("probe", "ok"),), True)
    assert got.options[1].tags == () and got.problems == ()


def test_released_tag_is_read_back(tmp_path):
    """`grant`, the tag the latest pin itself registers, from the unmodified release."""
    held = hh.held_issue(hd.require_devagent(pin="latest"), tmp_path, step="improve", tag="grant: improve +1")
    got = read(held)
    assert got.options[0].tags == (("grant", "improve +1"),) and got.problems == ()


def test_floor_registers_no_tag(tmp_path):
    """Why test_hold_tag_is_read_back adds one; it fails when the floor moves to a release that has a tag."""
    held = hh.held_issue(hd.require_devagent(), tmp_path, step="improve", tag="grant: improve +1")
    assert held.done.returncode == 2 and "refused (tag)" in held.done.stderr
    assert not held.stuck.exists()


@pytest.mark.parametrize(("pin", "kind"), [("floor", None), ("latest", "question")])
def test_full_build_keeps_the_options(pin, kind, tmp_path):
    tree = hh.with_test_tag(hd.require_devagent(pin=pin), tmp_path)
    held = hh.held_issue(tree, tmp_path, tag="probe: ok")
    assert held.done.returncode == 0, held.done.stderr
    (held.issue_dir.parent / "WBS.md").write_bytes(b"# Orchard\n\n- [ ] Berth the relief crane {issue: Issue-5}\n")
    sp.run_aggregator(tree, held.home, held.home)
    config = write_config(held.home, devagent_config='"config.toml"', portfolio_json='"portfolio/portfolio.json"',
                          output_dir='"out"')
    result = build_all(load_config(config))
    stuck = result.document.issue_facts[("orchard", "Issue-5")].stuck
    assert (stuck.reason, stuck.kind) == (hh.REASON, kind)  # the document describes the marker, or this proves less
    got = result.records["orchard"].issues["Issue-5"].stuck
    assert got.status == dr.PRESENT and [option.id for option in got.value.options] == ["east", "west"]
    assert got.value.options[0].tags == (("probe", "ok"),)
    (fire,) = [f for f in result.fires.fires if "stuck" in f.kinds]
    assert fire.why == (f"question 01: step 2 draft: {hh.REASON}",) and fire.age is not None


def test_finish_command_finishes_a_stopped_answer(tmp_path):
    """answer.sh writes `## Answer` into STUCK, then moves the file. A folder it cannot write to stops it in
    between, and the command Gantry names then finishes the answer."""
    tree = hd.require_devagent(pin="latest")
    if os.geteuid() == 0:
        pytest.skip("root writes to a read-only folder")
    held = hh.held_issue(tree, tmp_path)
    assert held.done.returncode == 0, held.done.stderr
    (held.issue_dir / "questions").mkdir(exist_ok=True)
    held.issue_dir.chmod(0o555)
    try:
        stopped = held.run("answer.sh", "orchard", "Issue-5", "01", "east")
    finally:
        held.issue_dir.chmod(0o755)
    assert stopped.returncode == 5, stopped.stderr
    got = read(held)
    assert (got.answered, got.number, got.problems) == (True, "01", ())
    finish, part = command("finish", project="orchard", issue="Issue-5", number=got.number)
    assert part is None
    name, *args = shlex.split(finish)
    assert name == "/devagent:answer"
    finished = held.run("answer.sh", *args)
    assert finished.returncode == 0, finished.stderr
    assert not held.stuck.exists()


@pytest.mark.parametrize(("option", "text"), [("gone", "(none)"), ("(none)", "(none)")],
                         ids=["unknown_option", "no_reply"])
def test_answer_devagent_refuses_to_finish_is_damaged(option, text, tmp_path):
    held = hh.held_issue(hd.require_devagent(pin="latest"), tmp_path)
    assert held.done.returncode == 0, held.done.stderr
    with held.stuck.open("a", encoding="utf-8", newline="") as stuck:
        stuck.write(f"\n## Answer\n\nOption:      {option}\nText:        {text}\n"
                    "Answered:    2026-01-12T10:00:00+00:00\nBy:          operator\n")
    refused = held.run("answer.sh", "orchard", "Issue-5", "01", "--finish")
    assert refused.returncode == 2 and "refused" in refused.stderr
    assert dr.QUESTION_ANSWER_DAMAGED in read(held).problems


def test_floor_has_no_answer_script():
    """So a stopped answer, and the command that finishes it, come only from a later release."""
    tree = hd.require_devagent()
    assert (tree / "scripts" / "hold.sh").is_file() and not (tree / "scripts" / "answer.sh").exists()


def test_sample_question_matches_hold_output(tmp_path):
    """samples/quarry/Issue-9/STUCK is written by hand; the floor's hold.sh, given its parts, writes the same
    bytes but for the time and the last good step."""
    sample = (sp.SAMPLES / "quarry" / "Issue-9" / "STUCK").read_bytes().decode("utf-8")
    marker = dr.read_stuck(sample)
    question = marker.body.split("\n## How to answer\n")[0]
    held = hh.held_issue(hd.require_devagent(), tmp_path, project="quarry", issue="Issue-9", step=marker.step_name,
                         reason=marker.reason, question=question)
    assert held.done.returncode == 0, held.done.stderr

    def masked(text):
        return re.sub(r"(?m)^(Created|Last good):.*$", r"\1: masked", text)

    assert masked(held.stuck.read_bytes().decode("utf-8")) == masked(sample)

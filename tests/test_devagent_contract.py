"""The devagent contract: the pin, the checkout gate, the fixture tool (#31).

The gate tests run on every leg with fake checkouts in tmp_path. The
regeneration test needs a devagent checkout at the pin (GANTRY_DEVAGENT_DIR)
and devagent's own toolchain, so it skips on Windows and locally without the
variable, and fails under CI without it.
"""

import json
import re

import pytest

import helpers_devagent as hd
from test_samples import ROOT


def fake_checkout(path, version):
    (path / ".claude-plugin").mkdir(parents=True)
    (path / ".claude-plugin" / "plugin.json").write_bytes(
        json.dumps({"name": "devagent", "version": version}).encode("utf-8"))
    return path


# --- the pin and the gate (Task 1) ---------------------------------------------------------


def test_pin_is_one_release_tag():
    data = (ROOT / "tests" / "devagent.pin").read_bytes()
    assert data.endswith(b"\n") and data.count(b"\n") == 1 and b"\r" not in data
    line = data.decode("ascii").rstrip("\n")
    assert hd.TAG_RE.match(line), line
    tag, version = hd.read_pin()
    assert tag == line and version == hd.TAG_RE.match(line).group(1)


def test_gate_skips_unset_locally_and_fails_under_ci():
    tag, _ = hd.read_pin()
    want = hd.reason_unset(tag)
    assert want == f"GANTRY_DEVAGENT_DIR is not set; the devagent contract test needs a devagent checkout at {tag}"
    with pytest.raises(pytest.skip.Exception) as info:
        hd.require_devagent(env={}, os_name="posix")
    assert str(info.value.msg) == want
    with pytest.raises(pytest.fail.Exception) as info:
        hd.require_devagent(env={"CI": "true"}, os_name="posix")
    assert str(info.value.msg) == want + hd.CI_SUFFIX
    assert hd.CI_SUFFIX == " (CI is set, so the devagent contract test fails instead of skipping)"
    with pytest.raises(pytest.skip.Exception):
        hd.require_devagent(env={"GANTRY_DEVAGENT_DIR": ""}, os_name="posix")


def test_gate_invalid_checkout(tmp_path):
    want = "GANTRY_DEVAGENT_DIR is not a devagent checkout (no .claude-plugin/plugin.json version)"
    env = {"GANTRY_DEVAGENT_DIR": str(tmp_path)}
    with pytest.raises(pytest.skip.Exception) as info:
        hd.require_devagent(env=env, os_name="posix")
    assert str(info.value.msg) == want
    with pytest.raises(pytest.fail.Exception) as info:
        hd.require_devagent(env={**env, "CI": "1"}, os_name="posix")
    assert str(info.value.msg) == want + hd.CI_SUFFIX
    assert str(tmp_path) not in want
    # A plugin.json whose version is not a string is no checkout either.
    fake_checkout(tmp_path, 3)
    with pytest.raises(pytest.skip.Exception) as info:
        hd.require_devagent(env=env, os_name="posix")
    assert str(info.value.msg) == want


def test_gate_version_mismatch_warns_locally_fails_under_ci(tmp_path):
    tag, version = hd.read_pin()
    checkout = fake_checkout(tmp_path / "da", "9.9.9")
    env = {"GANTRY_DEVAGENT_DIR": str(checkout)}
    with pytest.warns(UserWarning) as caught:
        got = hd.require_devagent(env=env, os_name="posix")
    assert got == checkout
    message = str(caught[0].message)
    with pytest.raises(pytest.fail.Exception) as info:
        hd.require_devagent(env={**env, "CI": "true"}, os_name="posix")
    for text in (message, str(info.value.msg)):
        assert "9.9.9" in text and tag in text and f"({version})" in text
        assert str(checkout) not in text
    assert message == f"GANTRY_DEVAGENT_DIR holds devagent 9.9.9; tests/devagent.pin names {tag} ({version})"


def test_gate_windows_skips_with_toolchain_reason(tmp_path):
    _, version = hd.read_pin()
    checkout = fake_checkout(tmp_path / "da", version)
    env = {"GANTRY_DEVAGENT_DIR": str(checkout), "CI": "true"}
    with pytest.raises(pytest.skip.Exception) as info:
        hd.require_devagent(env=env, os_name="nt")
    assert str(info.value.msg) == "needs devagent's own toolchain (bash and GNU coreutils)"


def test_gate_accepts_matching_checkout(tmp_path, recwarn):
    _, version = hd.read_pin()
    checkout = fake_checkout(tmp_path / "da", version)
    got = hd.require_devagent(env={"GANTRY_DEVAGENT_DIR": str(checkout), "CI": "true"}, os_name="posix")
    assert got == checkout
    assert len(recwarn) == 0
    assert hd.devagent_status({"GANTRY_DEVAGENT_DIR": str(checkout)}, "posix") == (checkout, None, None)


# --- the second pin, at the first release that writes busy time by kind and tokens by model (#235) ---

LATEST_VARIABLE = "GANTRY_DEVAGENT_LATEST_DIR"


def version_key(version):
    """A release version as integers, so 3.10.0 is above 3.4.0."""
    return tuple(int(part) for part in version.split("."))


@pytest.mark.verifies("gantry:EI-5")
def test_latest_pin_is_one_release_tag_newer_than_the_floor():
    assert hd.PINS == {"floor": ("devagent.pin", "GANTRY_DEVAGENT_DIR"),
                       "latest": ("devagent-latest.pin", LATEST_VARIABLE)}
    data = (ROOT / "tests" / "devagent-latest.pin").read_bytes()
    assert data.endswith(b"\n") and data.count(b"\n") == 1 and b"\r" not in data
    tag, version = hd.read_pin("latest")
    assert data == f"{tag}\n".encode("ascii") and hd.TAG_RE.match(tag)
    # The floor is read as before, with or without its name; the second pin is above it, compared as numbers.
    assert hd.read_pin("floor") == hd.read_pin() != hd.read_pin("latest")
    assert version_key(version) > version_key(hd.read_pin()[1])
    assert version_key("3.10.0") > version_key("3.4.0") and "3.10.0" < "3.4.0"


@pytest.mark.verifies("gantry:EI-5")
def test_latest_gate_names_its_own_variable_and_file(tmp_path, recwarn):
    tag, version = hd.read_pin("latest")
    floor_tag, floor_version = hd.read_pin()
    # Unset: skipped locally, failed under CI, naming the second pin's variable and tag.
    unset = f"{LATEST_VARIABLE} is not set; the devagent contract test needs a devagent checkout at {tag}"
    for env in ({}, {LATEST_VARIABLE: ""}):
        with pytest.raises(pytest.skip.Exception) as info:
            hd.require_devagent(env=env, os_name="posix", pin="latest")
        assert str(info.value.msg) == unset
    with pytest.raises(pytest.fail.Exception) as info:
        hd.require_devagent(env={"CI": "true"}, os_name="posix", pin="latest")
    assert str(info.value.msg) == unset + hd.CI_SUFFIX
    # The floor's variable does not satisfy it, whatever it holds, nor it the floor's.
    matching = fake_checkout(tmp_path / "latest", version)
    floor = fake_checkout(tmp_path / "floor", floor_version)
    for other in (matching, floor):
        assert hd.devagent_status({"GANTRY_DEVAGENT_DIR": str(other)}, "posix", pin="latest") == (None, unset, None)
    with pytest.raises(pytest.skip.Exception) as info:
        hd.require_devagent(env={LATEST_VARIABLE: str(matching)}, os_name="posix")
    assert str(info.value.msg) == hd.reason_unset(floor_tag)
    # No checkout there: the text names the second pin's variable, never the path.
    empty = tmp_path / "empty"
    empty.mkdir()
    assert hd.devagent_status({LATEST_VARIABLE: str(empty)}, "posix", pin="latest") == (
        None, f"{LATEST_VARIABLE} is not a devagent checkout (no .claude-plugin/plugin.json version)", None)
    # A checkout at another version: the warning names the second pin's file.
    mismatch = f"{LATEST_VARIABLE} holds devagent {floor_version}; tests/devagent-latest.pin names {tag} ({version})"
    with pytest.warns(UserWarning) as caught:
        assert hd.require_devagent(env={LATEST_VARIABLE: str(floor)}, os_name="posix", pin="latest") == floor
    assert [str(w.message) for w in caught] == [mismatch] and str(floor) not in mismatch
    # A matching checkout under CI: returned, with no warning.
    env = {LATEST_VARIABLE: str(matching), "CI": "1"}
    assert hd.require_devagent(env=env, os_name="posix", pin="latest") == matching
    # pin is keyword-only on require_devagent; the floor's names keep their values.
    with pytest.raises(TypeError):
        hd.require_devagent({}, "posix", "latest")
    assert hd.VARIABLE == "GANTRY_DEVAGENT_DIR" == hd.PINS["floor"][1]
    assert hd.NOT_CHECKOUT == "GANTRY_DEVAGENT_DIR is not a devagent checkout (no .claude-plugin/plugin.json version)"


@pytest.mark.verifies("gantry:EI-5")
def test_results_tool_needs_the_latest_checkout(tmp_path, monkeypatch):
    """The second pin's gate skips its tests, so tools/suite_results.py must refuse a run without it."""
    import suite_results

    _, version = hd.read_pin("latest")
    unset = "GANTRY_DEVAGENT_LATEST_DIR (a devagent checkout at tests/devagent-latest.pin)"
    other = f"GANTRY_DEVAGENT_LATEST_DIR holds devagent 0.0.1, not the pinned {version}"
    not_checkout = "GANTRY_DEVAGENT_LATEST_DIR is not a devagent checkout"
    lines = (unset, other, not_checkout)

    monkeypatch.delenv(LATEST_VARIABLE, raising=False)
    assert suite_results.latest_gate() == [unset]
    assert [line for line in suite_results.missing_gates() if line.startswith(LATEST_VARIABLE)] == [unset]
    monkeypatch.setenv(LATEST_VARIABLE, str(fake_checkout(tmp_path / "at-pin", version)))
    assert suite_results.latest_gate() == []
    monkeypatch.setenv(LATEST_VARIABLE, str(fake_checkout(tmp_path / "other", "0.0.1")))
    assert suite_results.latest_gate() == [other]
    (tmp_path / "empty").mkdir()
    monkeypatch.setenv(LATEST_VARIABLE, str(tmp_path / "empty"))
    assert suite_results.latest_gate() == [not_checkout]
    assert all(line not in (suite_results.__doc__ or "") for line in lines[1:])
    assert "GANTRY_DEVAGENT_LATEST_DIR" in suite_results.__doc__


# --- the fixture tool and the script-written fixtures (Task 2) -----------------------------

import commit_check  # noqa: E402
import devagent_record_fixtures as fx  # noqa: E402

WRITTEN = fx.DEFAULT_OUT


def recipe_files(recipe):
    """The record files a recipe leaves, plus its provenance file."""
    names = {"checklist.md", "provenance.json"}
    if recipe.leaves_stuck:
        names.add("STUCK")
    return names


def test_written_fixtures_match_recipes():
    assert len(fx.RECIPES) == 17
    folders = sorted(p.name for p in WRITTEN.iterdir())
    assert folders == sorted(r.issue for r in fx.RECIPES)
    for recipe in fx.RECIPES:
        got = {p.name for p in (WRITTEN / recipe.issue).iterdir()}
        assert got == recipe_files(recipe), recipe.issue
    issue21 = next(r for r in fx.RECIPES if r.issue == "Issue-21")
    assert recipe_files(issue21) == {"checklist.md", "provenance.json"}


def test_provenance_names_the_pin():
    tag, version = hd.read_pin()
    for recipe in fx.RECIPES:
        data = json.loads((WRITTEN / recipe.issue / "provenance.json").read_bytes().decode("utf-8"))
        assert list(data) == ["pin", "devagent_commit", "devagent_version", "writer", "expected_exit", "steps"]
        assert data["pin"] == tag and data["devagent_version"] == version
        assert re.fullmatch(r"[0-9a-f]{40}", data["devagent_commit"])
        assert data["writer"] == recipe.writer and data["expected_exit"] == recipe.expected_exit
        assert data["writer"].endswith(".sh") and data["writer"] in [step[0] for step in data["steps"]]


STUCK_LOCAL = (b"Step:        2 draft\nReason:      A crane waits.\nLast good:   step 0 pull\n"
               b"Created:     2026-11-15 14:41\n")
STUCK_ISO = (b"Step:        2 draft\nReason:      A crane waits.\nCreated:     not the key\n"
             b"Last good:   0 pull\nCreated:     2026-11-15T14:41:25+00:00\n")
CHECKLIST = (b"# Issue-6 \xe2\x80\x94 Workflow checklist\n\nTemplate: standard\n"
             b"Created: 2026-11-15T14:41:25+00:00\nActive revision: 1\n\n## Revision 1\n\n"
             b"- [x]  0. pull\n\n## Log\n- 2026-11-15 14:41  draft: stuck \xe2\x80\x94 A crane.\n"
             b"- 2026-11-15 14:42  pull: done\n")


def test_fix_timestamps_fixed_and_mask():
    assert fx.fix_timestamps("STUCK", STUCK_LOCAL) == STUCK_LOCAL.replace(b"2026-11-15 14:41", b"2026-01-12 09:30")
    assert fx.fix_timestamps("STUCK", STUCK_LOCAL, token=b"<TS>").endswith(b"Created:     <TS>\n")
    fixed = fx.fix_timestamps("STUCK", STUCK_ISO)
    assert fixed.endswith(b"Created:     2026-01-12T09:30:00+00:00\n")
    assert b"Created:     not the key\n" in fixed
    assert fx.fix_timestamps("STUCK", STUCK_ISO, token=b"<TS>").endswith(b"Created:     <TS>\n")
    got = fx.fix_timestamps("checklist.md", CHECKLIST)
    assert b"Created: 2026-01-12T09:30:00+00:00\n" in got
    assert b"- 2026-01-12 09:30  draft: stuck" in got and b"- 2026-01-12 09:30  pull: done" in got
    assert b"2026-11-15" not in got
    masked = fx.fix_timestamps("checklist.md", CHECKLIST, token=b"<TS>")
    assert b"Created: <TS>\n" in masked and masked.count(b"- <TS>  ") == 2
    # A STUCK whose last line is not a Created: line of either form is left as written.
    odd = STUCK_LOCAL.replace(b"2026-11-15 14:41", b"soon")
    assert fx.fix_timestamps("STUCK", odd) == odd


def test_fixtures_hold_no_local_path():
    files = [p for p in WRITTEN.rglob("*") if p.is_file()]
    assert len(files) >= 2 * len(fx.RECIPES)
    for path in files:
        assert commit_check.path_form_hits(path.read_bytes().decode("utf-8")) == [], path


# --- the contract test and the CI fetch (Task 8) -------------------------------------------

import shutil  # noqa: E402

WORKFLOW = ROOT / ".github" / "workflows" / "test.yml"

# Every devagent source line docs/devagent-formats.md cites, at the pin:
# (path, first line, last line, a text that must still sit in that range).
CITES = (
    ("scripts/lib/config.sh", 506, 511, '"${devdoc%/}" "$issue"'),
    ("scripts/stuck.sh", 41, 41, "local cur cur_name last_good last_good_name"),
    ("scripts/stuck.sh", 55, 55, 'if [[ -n "$last_good" ]]; then'),
    ("scripts/stuck.sh", 59, 59, 'checklist_mark "$checklist" "$cur" "!"'),
    ("scripts/stuck.sh", 61, 69, "date '+%Y-%m-%d %H:%M'"),
    ("scripts/checklist-stuck.sh", 66, 70, "'!'"),
    ("scripts/checklist-stuck.sh", 72, 77, "Created:     $(date -Iseconds)"),
    ("scripts/unstuck.sh", 66, 66, 'rm -f "$issue_dir/STUCK"'),
    ("scripts/checklist-unstuck.sh", 42, 42, 'rm -f "$issue_dir/STUCK"'),
    ("scripts/cleanup.sh", 297, 297, 'add -A -- "${DEVDOC_OWNED[@]}"'),
    ("scripts/lib/devdoc-repo.sh", 59, 72, 'DEVDOC_OWNED+=(":(top,literal)$rel")'),
    ("scripts/lib/checklist.sh", 68, 68,
     r"'^- \[(.)\][[:space:]]+([0-9]+)\.[[:space:]]+([A-Za-z][A-Za-z0-9_-]*)'"),
    ("scripts/lib/checklist.sh", 77, 79, "/^## Revision / { last = NR }"),
    ("scripts/lib/checklist.sh", 133, 155, '"$glyph" != "x" && "$glyph" != "-"'),
    ("scripts/lib/checklist.sh", 326, 331, "' '|x|-|'!'|'~'|'?'|P) return 0 ;;"),
    ("scripts/lib/checklist.sh", 382, 399, "if (ln[i] > blk)"),
    ("scripts/park.sh", 94, 94, 'if [[ "$(stuck_kind "$issue_dir")" != question ]]; then'),
    ("scripts/park.sh", 99, 99, 'checklist_mark "$checklist" "$cur" "P"'),
    ("scripts/park.sh", 110, 110, 'state_add_parked "$project" "$issue"'),
    ("scripts/hold.sh", 207, 207, """|| checklist_mark_by_name "$checklist" "$step" '?'"""),
    ("scripts/lib/question-actions.sh", 177, 178,
     r"printf 'Kind:        question\nStep:        %s %s\nReason:      %s\nLast good:   %s\nCreated:     %s\n\n'"),
    ("scripts/resume.sh", 53, 56, 'checklist_find_glyph_line "$checklist" P'),
    ("scripts/next.sh", 381, 381, 'echo "PHASE BREAK before step $cur ($name): the chain stops'),
    ("scripts/next.sh", 428, 428, 'echo "dispatch: $project/$active — step $cur ($name), $_backing"'),
    ("scripts/lib/log.sh", 17, 19, "message must be a single line"),
    ("scripts/lib/log.sh", 24, 24, 'line="- $(_log_now)  ${step}: ${msg}"'),
    ("scripts/lib/log.sh", 35, 58, "in_log = ($0 ~ /^## Log/) ? 1 : 0"),
    ("scripts/lib/log.sh", 60, 60, "chmod --reference="),
    ("scripts/ship.sh", 359, 359, 'log_append "$issue_dir" ship "MR $mr_url'),
    ("scripts/mergemr.sh", 143, 143, 'local line="waiting ($1): $2" msg="${3:-waiting ($1): $2}"'),
    ("scripts/mergemr.sh", 741, 742, '"merge accepted $mr_url by'),
    ("scripts/lib/wbs-tracker.py", 172, 172, 'PROGRESS_GLYPHS = {"x", "~"}'),
    ("scripts/lib/wbs-tracker.py", 201, 201, "if any(g in PROGRESS_GLYPHS for g in glyphs):"),
    ("scripts/lib/portfolio.py", 1118, 1118, "f\"unknown metadata key '{key}'\""),
    ("scripts/status.sh", 28, 51, 'state_get "$project" active_issue'),
    ("scripts/lib/paths.sh", 9, 11, "${DA_HOME:-$HOME/.claude/devagent}"),
    ("scripts/lib/config.sh", 50, 54, '"$2-wt"'),
    ("scripts/lib/state.sh", 169, 172, "table value (always wins)"),
    ("scripts/lib/state.sh", 189, 194, "*[!A-Za-z0-9_-]*"),
    ("scripts/lib/state.sh", 388, 392, '"parked.${issue}" true'),
    ("scripts/lib/state.sh", 411, 415, '"displaced.${issue}" true'),
    ("scripts/lib/depends.sh", 3, 5, 'depends_on = ["Issue-101", "Issue-102"]'),
    ("templates/imPlan_template.md", 1, 2, "(context:/model:)"),
    ("templates/imPlan_template.md", 30, 33, "## Tasks"),
)


def committed_record_files():
    return sorted(p for p in WRITTEN.rglob("*") if p.is_file() and p.name in fx.RECORD_FILES)


@pytest.mark.verifies("gantry:EI-4")
def test_fixtures_regenerate_byte_for_byte():
    checkout = hd.require_devagent()
    diffs = fx.check(checkout, WRITTEN)
    assert list(diffs) == []
    assert diffs.compared == len(committed_record_files()) == 23


def test_changed_fixture_fails_naming_fixture_script_and_line(tmp_path):
    kept, made = tmp_path / "kept", tmp_path / "made"
    shutil.copytree(WRITTEN, kept)
    shutil.copytree(WRITTEN, made)
    assert fx.compare(kept, made) == []
    target = kept / "Issue-12" / "checklist.md"
    data = target.read_bytes()
    changed = data.replace(b"- [P]  2. draft", b"- [ ]  2. draft")
    assert changed != data
    target.write_bytes(changed)
    diffs = fx.compare(kept, made)
    line = data.split(b"\n").index(b"- [P]  2. draft") + 1
    assert diffs == [f"Issue-12/checklist.md: written by park.sh at devagent 3.5.0: first differing line {line}: "
                     f"fixture '- [ ]  2. draft', devagent '- [P]  2. draft'"]
    assert diffs.compared == len(committed_record_files())
    # A timestamp is masked on both sides: changing only its digits is no difference.
    target.write_bytes(data)
    stuck = kept / "Issue-14" / "STUCK"
    before = stuck.read_bytes()
    after = before.replace(b"2026-01-12T09:30:00+00:00", b"2026-01-13T19:31:07+00:00")
    assert after != before
    stuck.write_bytes(after)
    assert fx.compare(kept, made) == []
    # A file only one side holds is named, either way.
    (made / "Issue-13" / "STUCK").unlink()
    (kept / "Issue-77").mkdir()
    (kept / "Issue-77" / "STUCK").write_bytes(b"Step:        2 draft\n")
    assert fx.compare(kept, made) == [
        "Issue-13/STUCK: not written by stuck.sh at devagent 3.5.0",
        "Issue-77/STUCK: committed but written by no recipe",
    ]


@pytest.mark.verifies("gantry:EI-4")
def test_plan_template_lists_tasks_under_tasks_heading():
    checkout = hd.require_devagent()
    lines = (checkout / "templates" / "imPlan_template.md").read_bytes().decode("utf-8").split("\n")
    assert "context:/model:" in lines[0] + lines[1]
    start = lines.index("## Tasks")
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    from gantry.devagent_records import CHECKBOX_RE

    assert [line for line in lines[start + 1:end] if CHECKBOX_RE.fullmatch(line)]


def test_cited_devagent_lines_hold():
    checkout = hd.require_devagent()
    assert len(CITES) >= 20
    for path, first, last, needle in CITES:
        lines = (checkout / path).read_bytes().decode("utf-8").split("\n")
        assert any(needle in line for line in lines[first - 1:last]), (path, first, last, needle)


@pytest.mark.parametrize("pin", list(hd.PINS))
def test_next_lines_at_both_pins(pin):
    """gantry/claude_transcripts.py reads two lines that next.sh prints (#280): each is filled in and read back."""
    from gantry.claude_transcripts import Ends, facts_of
    from gantry.live_snapshot import StoppedBefore
    from helpers_transcripts import NEXT, NOW, at, bash, encoded

    source = (hd.require_devagent(pin=pin) / "scripts" / "next.sh").read_bytes().decode("utf-8")
    values = {"$project": "harbor", "$active": "Issue-6", "$cur": "9", "$name": "implement", "$_backing": "skill-backed"}

    def printed(start):
        (template,) = [line.strip()[len('echo "'):-1] for line in source.split("\n")
                       if line.strip().startswith(f'echo "{start}')]
        for variable, value in values.items():
            template = template.replace(variable, value)
        assert "$" not in template, template
        return template

    def facts(*lines):
        ends = Ends((), tuple(encoded(bash(NEXT, "\n".join(lines) + "\n", at(5))).splitlines()))
        return facts_of(ends, NOW, lambda: False)

    handed = facts(printed("dispatch: "))
    assert (handed.project, handed.issue, handed.stopped_before) == ("harbor", "Issue-6", None)
    stopped = facts(printed("dispatch: "), printed("PHASE BREAK "))
    assert (stopped.stopped_before, stopped.break_dropped) == (StoppedBefore(9, "implement"), False)
    assert stopped.issue == "Issue-6"


def workflow_steps(text):
    """The workflow's lines, stripped, YAML comment lines dropped."""
    return [line.strip() for line in text.split("\n") if line.strip() and not line.strip().startswith("#")]


def fetch_order_problems(text):
    """Why the workflow does not fetch devagent at each pin before pytest, or []."""
    lines = workflow_steps(text)
    problems = []
    try:
        pytest_at = lines.index("- run: python -m pytest -q -rs -n 4 --dist loadfile")
    except ValueError:
        return ["no pytest step"]
    clone = [i for i, line in enumerate(lines) if line.startswith("git clone ") and "tests/devagent.pin" in line]
    env = [i for i, line in enumerate(lines) if "GANTRY_DEVAGENT_DIR=" in line and "$GITHUB_ENV" in line]
    if not clone or clone[0] > pytest_at:
        problems.append("no git clone of the pinned tag before pytest")
    if not env or env[0] > pytest_at:
        problems.append("GANTRY_DEVAGENT_DIR is not written to $GITHUB_ENV before pytest")
    want = [i for i, line in enumerate(lines) if "devagent_commit" in line and "provenance.json" in line]
    check = [i for i, line in enumerate(lines) if line.startswith('test "$got" = "$want"') and "exit 1" in line]
    if not want or not check or not env or max(want[0], check[0]) > env[0]:
        problems.append("no check of the clone's commit against provenance.json before GANTRY_DEVAGENT_DIR")
    # The second pin (#235): cloned and named, with no commit to check (nothing committed is written at it).
    latest_file, latest_variable = hd.PINS["latest"]
    clone = [i for i, line in enumerate(lines) if line.startswith("git clone ") and f"tests/{latest_file}" in line]
    env = [i for i, line in enumerate(lines) if f"{latest_variable}=" in line and "$GITHUB_ENV" in line]
    if not clone or clone[0] > pytest_at:
        problems.append("no git clone of the latest pinned tag before pytest")
    if not env or env[0] > pytest_at:
        problems.append(f"{latest_variable} is not written to $GITHUB_ENV before pytest")
    if any("devagent--v" in line for line in lines):
        problems.append("a literal devagent tag in the workflow")
    return problems


@pytest.mark.verifies("gantry:EI-4", "gantry:EI-5")
def test_workflow_fetches_devagent_before_pytest():
    text = WORKFLOW.read_bytes().decode("utf-8")
    assert fetch_order_problems(text) == []
    commit = json.loads((WRITTEN / "Issue-6" / "provenance.json").read_bytes().decode("utf-8"))["devagent_commit"]
    assert "provenance.json" in text and commit not in text
    # Planted control: the floor's clone line gone, its comment kept.
    lines = text.split("\n")

    def is_clone(line, pin_file):
        return line.strip().startswith("git clone ") and f"tests/{pin_file}" in line

    assert len([line for line in lines if line.strip().startswith("git clone ")]) == 2
    kept = [line for line in lines if not is_clone(line, "devagent.pin")]
    assert len(kept) == len(lines) - 1
    planted = "\n".join(kept)
    assert "tests/devagent.pin" in planted
    assert fetch_order_problems(planted) == ["no git clone of the pinned tag before pytest"]
    # Planted control: the commit comparison gone, the comment naming provenance.json kept.
    kept = [line for line in lines if not line.strip().startswith('test "$got" = "$want"')]
    assert len(kept) == len(lines) - 1
    planted = "\n".join(kept)
    assert "provenance.json" in planted
    assert fetch_order_problems(planted) == [
        "no check of the clone's commit against provenance.json before GANTRY_DEVAGENT_DIR"]
    # Planted controls (#235): the second pin's clone line gone, then its env line, each comment kept.
    kept = [line for line in lines if not is_clone(line, "devagent-latest.pin")]
    assert len(kept) == len(lines) - 1 and "tests/devagent-latest.pin" in "\n".join(kept)
    assert fetch_order_problems("\n".join(kept)) == ["no git clone of the latest pinned tag before pytest"]
    kept = [line for line in lines if "GANTRY_DEVAGENT_LATEST_DIR=" not in line]
    assert len(kept) == len(lines) - 1 and "GANTRY_DEVAGENT_LATEST_DIR" in "\n".join(kept)
    assert fetch_order_problems("\n".join(kept)) == [
        "GANTRY_DEVAGENT_LATEST_DIR is not written to $GITHUB_ENV before pytest"]
    # The second pin's checkout is not checked against a commit: one comparison, the floor's.
    assert len([line for line in lines if "rev-parse" in line]) == 1


def test_every_fixture_names_the_same_devagent_commit():
    commits = {json.loads((WRITTEN / r.issue / "provenance.json").read_bytes().decode("utf-8"))["devagent_commit"]
               for r in fx.RECIPES}
    assert len(commits) == 1


# --- the doc's cites (Task 10) -------------------------------------------------------------

DOC = ROOT / "docs" / "devagent-formats.md"
DEVAGENT_CITE_RE = re.compile(r"(?<![\w/.-])((?:scripts|templates)/[\w./-]+?):([0-9]+)(?:-([0-9]+))?(?![\w-])")


def doc_cites(text):
    """{(path, first, last)} for every devagent `path:line` or `path:first-last` cite."""
    return {(m.group(1), int(m.group(2)), int(m.group(3) or m.group(2))) for m in DEVAGENT_CITE_RE.finditer(text)}


def test_doc_names_the_pin_and_every_cite():
    text = DOC.read_bytes().decode("utf-8")
    tag, _ = hd.read_pin()
    assert tag in text
    # One pin: the page names no other devagent release tag.
    assert set(re.findall(r"devagent--v[0-9]+\.[0-9]+\.[0-9]+", text)) == {tag}
    for path, first, last, _ in CITES:
        cite = f"{path}:{first}" if first == last else f"{path}:{first}-{last}"
        assert cite in text, cite


def test_doc_cites_equal_cites_table():
    found = doc_cites(DOC.read_bytes().decode("utf-8"))
    table = {(path, first, last) for path, first, last, _ in CITES}
    assert len(found) >= 20
    assert found == table, (sorted(found - table), sorted(table - found))
    # The parser sees a cite in prose and ignores a gantry path that holds templates/.
    assert doc_cites("see `scripts/park.sh:63` and gantry/templates/page.html:4") == {("scripts/park.sh", 63, 63)}


def test_formats_doc_states_the_question_rules():
    """devagent 3.5.0's hold.sh writes a question STUCK and parks without a `P` row; the page states how the
    marker is read (#284) and that the park is not (#213)."""
    from helpers_docs import heading_anchors, markdown_text

    text = markdown_text(DOC)
    heading = "### Operator questions and other kinds"
    assert text.count(f"\n{heading}\n") == 1
    assert "operator-questions-and-other-kinds" in heading_anchors(text)
    lines = text.split("\n")
    assert lines.index("## STUCK markers") < lines.index(heading) < lines.index("## Checklists")
    part = text.split(f"\n{heading}\n")[1].split("\n## Checklists\n")[0]
    flat = " ".join(part.split())
    assert "`Kind:        question`" in part and "\nKind:        question\nStep:        2 draft\n" in part
    for name in ("`scripts/hold.sh`", "`parked`", "`read_stuck`", "`read_checklist`",
                 "`scripts/lib/question-actions.sh:177-178`", "`scripts/park.sh:94`", "`scripts/hold.sh:207`",
                 "mtibbits/devagent#962"):
        assert name in flat, name
    assert "`parked` false for a held issue" in flat
    for stale in ("Gantry reads neither yet", "does not read yet", "what-gantry-does-not-read-yet"):
        assert stale not in " ".join(text.split()), stale
    # The two places that name the third writer and its park point here.
    link = "(#operator-questions-and-other-kinds)"
    assert text.count(link) == 2
    stuck, checklists = text.split("\n## STUCK markers\n")[1].split(f"\n{heading}\n")[0], \
        text.split("\n## Checklists\n")[1].split("\n## ")[0]
    assert link in stuck and "A third writer, new in devagent 3.5.0" in " ".join(stuck.split())
    assert link in checklists and "unless the issue's STUCK is an operator question" in " ".join(checklists.split())
    assert "Two writers write two shapes" not in text


# --- final review fixes ----------------------------------------------------------------------


class _Seen(Exception):
    pass


def test_regenerate_resolves_a_relative_checkout(tmp_path, monkeypatch):
    """A relative --devagent or GANTRY_DEVAGENT_DIR names the checkout from the
    caller's folder, not from the temp folder the writers run in."""
    _, version = hd.read_pin()
    fake_checkout(tmp_path / "da", version)
    monkeypatch.chdir(tmp_path)
    seen = []

    def stop(devagent, work):
        seen.append(devagent)
        raise _Seen()

    monkeypatch.setattr(fx, "preflight", stop)
    with pytest.raises(_Seen):
        fx.regenerate("da", tmp_path / "out", commit="0" * 40)
    assert seen == [(tmp_path / "da").resolve()]
    assert seen[0].is_absolute()


def test_main_resolves_a_relative_checkout(tmp_path, monkeypatch):
    _, version = hd.read_pin()
    fake_checkout(tmp_path / "da", version)
    monkeypatch.chdir(tmp_path)
    seen = []

    def check(devagent, out):
        seen.append(devagent)
        return fx.Differences()

    monkeypatch.setattr(fx, "check", check)
    assert fx.main(["--devagent", "da", "--check"]) == 0
    assert [str(p) for p in seen] == [str((tmp_path / "da").resolve())]


# --- the phase table against the pinned templates (#173) ----------------------------------

from gantry import phases  # noqa: E402
from gantry.devagent_records import read_checklist  # noqa: E402
from test_phases import TEMPLATE_STEPS  # noqa: E402

DICT_RE = re.compile(r"^(NEW|OLD) = \{(.*?)\}", re.M | re.S)
KEY_RE = re.compile(r"'([a-z]+)':\s*([0-9]+)")


def migrate_schemes(checkout):
    """{"NEW": {name: number}, "OLD": {...}} from the pinned migrate script."""
    text = (checkout / "scripts" / "migrate-checklist-numbering.sh").read_bytes().decode("utf-8")
    found = {name: {key: int(n) for key, n in KEY_RE.findall(body)} for name, body in DICT_RE.findall(text)}
    assert sorted(found) == ["NEW", "OLD"], sorted(found)
    return found


@pytest.mark.verifies("gantry:EI-4")
def test_checklist_templates_match_phase_table():
    checkout = hd.require_devagent()
    files = sorted(p.name for p in (checkout / "templates").glob("checklist-*.md")) + ["revision_block.md"]
    assert len(files) == 7 and sorted(files) == sorted(TEMPLATE_STEPS)
    for name in files:
        steps = read_checklist((checkout / "templates" / name).read_bytes().decode("utf-8")).steps
        assert steps == read_checklist(TEMPLATE_STEPS[name]).steps, name
        assert all(step.name in phases.STEP_PHASES for step in steps), name
        order = [phases.STEP_PHASES[step.name] for step in steps]
        assert order == sorted(order), name


def test_step_phases_cover_every_numbering_scheme():
    schemes = migrate_schemes(hd.require_devagent())
    names = set(schemes["NEW"]) | set(schemes["OLD"])
    assert len(names) == 25 and names == set(phases.STEP_PHASES)
    by_number = sorted(schemes["NEW"], key=schemes["NEW"].get)
    order = [phases.STEP_PHASES[name] for name in by_number]
    assert order == sorted(order)


BOUNDARY_PHASES = {"pull": 0, "branch": 0, "implement": 1, "quality": 2, "mergetoall": 2, "mergemr": 3,
                   "updatewbs": 4, "cleanup": 4}


def test_boundary_names_keep_phase():
    checkout = hd.require_devagent()
    assert {name: phases.STEP_PHASES[name] for name in BOUNDARY_PHASES} == BOUNDARY_PHASES
    named = set()
    for path in [*(checkout / "templates").glob("checklist-*.md"), checkout / "templates" / "revision_block.md"]:
        named |= {step.name for step in read_checklist(path.read_bytes().decode("utf-8")).steps}
    assert set(BOUNDARY_PHASES) <= named


def test_samples_flag_names_the_samples_root(tmp_path, capsys):
    # #173: --samples takes the samples root; a site folder would scatter copies.
    (tmp_path / "harbor").mkdir()
    assert fx.main(["--devagent", str(tmp_path), "--samples", str(tmp_path / "harbor")]) == 2
    err = capsys.readouterr().err
    assert "--samples names the samples root, the folder that holds gantry.sample.toml" in err
    assert str(tmp_path) not in err
    assert not any((tmp_path / "harbor").iterdir())

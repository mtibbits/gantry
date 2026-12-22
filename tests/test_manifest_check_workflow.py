""".github/workflows/manifest-check.yml has the shape #145 asks for.

The job checks the plugin manifests with the latest Claude Code CLI on every
pull request and push to main: `claude plugin validate --strict .` and
`claude plugin tag --dry-run --force`, with the CLI installed outside the work
tree and no secret. Its last step runs the operator's two install commands
with the oldest supported release, which must equal the README's
`| Claude Code |` row (#147). The file is read with the pages workflow's reader (no
second YAML reader). `manifest_check_problems` is the one predicate: the
committed file must give [], and each mutation row edits a copy of the real
file and must give the named rule's problem. The rules describe the one job
`manifest-check` as it ships.
"""

import re
from pathlib import Path

import pytest

from helpers_docs import markdown_text
from test_docs import _flat, _subsection
from test_pages_workflow import (
    SHA_LINE,
    USES_RE,
    Unreadable,
    _get,
    _steps,
    _tree_difference,
    content_lines,
    read_workflow,
    sub,
)
from test_plugin_versioning import CUTTING, release_step

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "manifest-check.yml"

PACKAGE = "@anthropic-ai/claude-code"
LATEST = PACKAGE + "@latest"
# The package at @latest or at one exact release X.Y.Z, the only forms the job may name.
CLI_SPEC_RE = re.compile(
    r"(?<![\w@/.-])@anthropic-ai/claude-code@(latest|(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*))(?![\w.+-])")
INSTALL_PREFIX = 'npm install --prefix "$RUNNER_TEMP/claude-code" '
COMMANDS = ("claude --version", "claude plugin validate --strict .", "claude plugin tag --dry-run --force")
COMMAND_STEPS = [{"shell": "bash", "run": command} for command in COMMANDS]
# The last step: the operator's install at the oldest supported release (#147).
FLOOR_KEY = "FLOOR_CLAUDE_CODE"
FLOOR_RE = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")
FLOOR_INSTALL = ('npm install --prefix "$RUNNER_TEMP/claude-code-floor" --no-audit --no-fund '
                 f'"{PACKAGE}@${FLOOR_KEY}"')
FLOOR_EXPORT = ('export PATH="$RUNNER_TEMP/claude-code-floor/node_modules/.bin:$PATH" '
                'CLAUDE_CONFIG_DIR="$RUNNER_TEMP/claude-config-floor" HOME="$RUNNER_TEMP/claude-home-floor" '
                'DISABLE_AUTOUPDATER=1')
FLOOR_VERSION_CHECK = f'test "$(claude --version)" = "${FLOOR_KEY} (Claude Code)"'
FLOOR_PLUGIN_LINES = ('claude plugin marketplace add "$GITHUB_WORKSPACE"', "claude plugin install gantry@gantry")
FLOOR_LINES = (
    FLOOR_INSTALL,
    FLOOR_EXPORT,
    'mkdir "$CLAUDE_CONFIG_DIR" "$HOME"',
    "type -ap claude",
    "claude --version",
    'test "$(command -v claude)" = "$RUNNER_TEMP/claude-code-floor/node_modules/.bin/claude"',
    FLOOR_VERSION_CHECK,
    *FLOOR_PLUGIN_LINES,
    FLOOR_VERSION_CHECK,
)
FLOOR_STEP = {"shell": "bash", "env": {FLOOR_KEY: "<floor>"}, "run": "\n".join(FLOOR_LINES)}
JOB = "manifest-check"
TRIGGERS = {"push": {"branches": "[main]"}, "pull_request": None}
READ_ONLY = {"contents": "read"}
CHECKOUT = {"uses": "actions/checkout@PIN", "with": {"fetch-depth": "1", "persist-credentials": "false"}}
SECRET_WORDS = ("secrets", "environment", "token", "api_key")

# The whole parsed workflow, as an allow-list (rule "exact").
EXPECTED_TREE = {
    "name": "manifest-check",
    "on": TRIGGERS,
    "permissions": READ_ONLY,
    "jobs": {
        JOB: {
            "runs-on": "ubuntu-latest",
            "timeout-minutes": "10",
            "permissions": READ_ONLY,
            "steps": [
                CHECKOUT,
                {"shell": "bash", "run": "\n".join([
                    "node --version",
                    "npm --version",
                    INSTALL_PREFIX + "--no-audit --no-fund " + LATEST,
                    'mkdir "$RUNNER_TEMP/claude-config"',
                    'echo "CLAUDE_CONFIG_DIR=$RUNNER_TEMP/claude-config" >> "$GITHUB_ENV"',
                    'echo "$RUNNER_TEMP/claude-code/node_modules/.bin" >> "$GITHUB_PATH"'])},
                *COMMAND_STEPS,
                FLOOR_STEP,
            ],
        },
    },
}


def workflow_text():
    """The workflow's text, CRLF read as LF; None when the file is missing."""
    return markdown_text(WORKFLOW) if WORKFLOW.is_file() else None


def _as_latest(node):
    """A copy of the parsed tree with every pinnable CLI release in a `run` read as @latest."""
    if isinstance(node, dict):
        return {key: (CLI_SPEC_RE.sub(LATEST, value) if key == "run" and isinstance(value, str)
                      else _as_latest(value)) for key, value in node.items()}
    if isinstance(node, list):
        return [_as_latest(item) for item in node]
    return node


def _normalized(tree):
    """_as_latest's copy, with the last step's floor release X.Y.Z read as "<floor>"."""
    tree = _as_latest(tree)
    steps = _steps(tree, JOB)
    env = _get(steps[-1], "env") if steps else None
    if isinstance(env, dict) and FLOOR_RE.fullmatch(str(env.get(FLOOR_KEY))):
        env[FLOOR_KEY] = "<floor>"
    return tree


def readme_version_rows(readme, tool):
    """The README lines of the Supported versions row for `tool`."""
    return [line for line in readme.split("\n") if line.startswith(f"| {tool} |")]


def readme_oldest(readme, tool):
    """The second cell of `tool`'s row, its oldest supported version; None without one row."""
    rows = readme_version_rows(readme, tool)
    return rows[0].split("|")[2].strip() if len(rows) == 1 else None


def _job_and_steps(tree):
    jobs, job = _get(tree, "jobs"), _get(tree, "jobs", JOB)
    steps = [s for s in _steps(tree, JOB) if isinstance(s, dict)]
    return jobs if isinstance(jobs, dict) else {}, job if isinstance(job, dict) else {}, steps


def manifest_check_problems(text, readme):
    """Every problem with the workflow's shape and its floor against the README row, each `<rule>: <what>`; [] when it has none."""
    if text is None:
        return ["readable: the workflow file is missing"]
    try:
        tree = read_workflow(text)
        lines = [content for _, content in content_lines(text)]
    except Unreadable as e:
        return [f"readable: {e}"]
    if not isinstance(tree, dict):
        return ["readable: the workflow is not a mapping"]
    problems = []
    jobs, job, steps = _job_and_steps(tree)

    where = _tree_difference(_normalized(tree), EXPECTED_TREE)
    if where:
        problems.append(f"exact: the workflow departs from the pinned shape at {where}")

    if tree.get("on") != TRIGGERS:
        problems.append("triggers: `on` is not exactly a push to main and every pull_request")
    if "pull_request_target" in text:
        problems.append("triggers: pull_request_target appears in the file")

    if tree.get("permissions") != READ_ONLY:
        problems.append("permissions: the workflow's permissions are not exactly contents: read")
    for name, each in jobs.items():
        if not isinstance(each, dict) or each.get("permissions") != READ_ONLY:
            problems.append(f"permissions: job {name}'s permissions are not exactly contents: read")

    for line in lines:
        found = [word for word in SECRET_WORDS if word in line.lower()]
        if found:
            problems.append(f"no-secrets: {line!r} names {', '.join(found)}")

    if list(jobs) != [JOB]:
        problems.append(f"check-name: the jobs are {sorted(jobs)}, not exactly [{JOB!r}]")
    for key in ("name", "strategy", "needs"):
        if key in job:
            problems.append(f"check-name: the job has a {key!r}, which changes or delays its check name")

    uses = [line for line in lines if re.match(r"(- )?uses:", line)]
    if len(uses) != 1 or not USES_RE.match(uses[0]):
        problems.append(f"uses-pinned: the `uses:` lines are {uses}, not one line pinned to a SHA and a version")

    if not steps or _tree_difference(steps[0], CHECKOUT):
        problems.append("checkout: the first step is not the pinned checkout with fetch-depth 1 and "
                        "persist-credentials false")

    installs = [line for line in lines if line.startswith("npm install")]
    if len(installs) != 2 or not installs[0].startswith(INSTALL_PREFIX) or installs[1] != FLOOR_INSTALL:
        problems.append(f"outside-tree: the npm install lines are {installs}, not one that starts "
                        f"{INSTALL_PREFIX.strip()} and then {FLOOR_INSTALL}")

    joined = "\n".join(lines)
    named = [line for line in lines if PACKAGE in line]
    if len(CLI_SPEC_RE.findall(joined)) != 1 or joined.count(PACKAGE) != 2 or named[-1] != FLOOR_INSTALL:
        problems.append(f"cli-release: {PACKAGE} is not named once at @latest or one exact release, "
                        "and then once in the floor step's install")

    if steps[2:5] != COMMAND_STEPS:
        problems.append(f"commands: steps 3 to 5 are not exactly {list(COMMANDS)}")
    plugin_lines = [line for line in lines if "claude plugin" in line]
    if plugin_lines != ["run: " + command for command in COMMANDS[1:]] + list(FLOOR_PLUGIN_LINES):
        problems.append(f"commands: the lines naming `claude plugin` are {plugin_lines}")

    if any("continue-on-error" in line for line in lines):
        problems.append("no-bypass: continue-on-error appears")
    if "if" in job or any("if" in step for step in steps):
        problems.append("no-bypass: the job or a step has an `if`")

    floor_step = steps[-1] if steps else {}
    floor_env = floor_step.get("env") if isinstance(floor_step.get("env"), dict) else {}
    # An env (npm_config_dry_run, say) could make the floor step install nothing.
    if any(key in node for node in (tree, job) for key in ("env", "defaults")):
        problems.append("no-bypass: the workflow or the job sets env or defaults")
    if set(floor_env) != {FLOOR_KEY}:
        problems.append(f"no-bypass: the last step's env keys are {sorted(floor_env)}, not exactly [{FLOOR_KEY!r}]")

    floor, oldest = floor_env.get(FLOOR_KEY), readme_oldest(readme, "Claude Code")
    if not isinstance(floor, str) or not FLOOR_RE.fullmatch(floor) or floor != oldest:
        problems.append(f"floor-version: {FLOOR_KEY} is {floor!r}, not the X.Y.Z of the README Claude Code "
                        f"row's oldest, {oldest!r}")
    if tuple(str(floor_step.get("run")).split("\n")) != FLOOR_LINES:
        problems.append("floor-commands: the last step's lines are not exactly FLOOR_LINES")
    if any("env" in step for step in steps[:-1]):
        problems.append("floor-commands: a step other than the last has an env")
    return problems


def readme_text():
    return markdown_text(ROOT / "README.md")


def test_workflow_has_no_problems():
    assert manifest_check_problems(workflow_text(), readme_text()) == []


VALIDATE_STEP = "      - shell: bash\n        run: claude plugin validate"
TAG_STEP = "      - shell: bash\n        run: claude plugin tag"
VERSION_STEP = "      - shell: bash\n        run: claude --version\n"
JOB_PERMISSIONS = "    permissions:\n      contents: read\n"
TOP_PERMISSIONS = "\npermissions:\n  contents: read\n"
TIMEOUT = "    timeout-minutes: 10\n"
PATH_LINE = '          echo "$RUNNER_TEMP/claude-code/node_modules/.bin" >> "$GITHUB_PATH"\n'


def with_step_key(step, line):
    return sub(step, step.replace("\n        run:", f"\n        {line}\n        run:"))


def after_path_line(line):
    return sub(PATH_LINE, PATH_LINE + f"          {line}\n")


def second_checkout(text):
    checkout = re.search(r"      - uses: actions/checkout@[^\n]+\n", text).group(0)
    return text.replace(VERSION_STEP, checkout + VERSION_STEP, 1)


FLOOR_COMMENT = "      # The oldest supported Claude Code"
FLOOR_ENV_LINE = f"          {FLOOR_KEY}: "  # up to the version, so raising the floor edits no row


def floor_step_first(text):
    """The floor step, its comment included, moved before the `claude --version` step."""
    start = text.index(FLOOR_COMMENT)
    return text[:start].replace(VERSION_STEP, text[start:] + VERSION_STEP, 1)


# id: (edit, the rule whose problem it must produce)
MUTATIONS = {
    "target": (sub("  pull_request:\n", "  pull_request:\n  pull_request_target:\n"), "triggers"),
    "target-comment": (sub("on:\n", "on:\n  # pull_request_target\n"), "triggers"),
    "paths": (sub("  pull_request:\n", '  pull_request:\n    paths: [".claude-plugin/**"]\n'), "triggers"),
    "branches": (sub("branches: [main]", "branches: [main, dev]"), "triggers"),
    "top-write": (sub(TOP_PERMISSIONS, TOP_PERMISSIONS.replace("read", "write")), "permissions"),
    "job-write": (sub(JOB_PERMISSIONS, JOB_PERMISSIONS.replace("read", "write")), "permissions"),
    "write-all": (sub(JOB_PERMISSIONS, "    permissions: write-all\n"), "permissions"),
    "secret-env": (with_step_key(VALIDATE_STEP, "env:\n          ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}"),
                   "no-secrets"),
    "gh-token": (with_step_key(VALIDATE_STEP, "env:\n          GH_TOKEN: ${{ github.token }}"), "no-secrets"),
    "environment": (sub(TIMEOUT, TIMEOUT + "    environment: x\n"), "no-secrets"),
    "api-key": (with_step_key(VALIDATE_STEP, "env:\n          ANTHROPIC_API_KEY: x"), "no-secrets"),
    "credentials": (sub("persist-credentials: false", "persist-credentials: true"), "checkout"),
    "floating": (lambda t: SHA_LINE.sub(r"\g<1>v4", t, 1), "uses-pinned"),
    "second-action": (sub(VERSION_STEP, "      - uses: actions/setup-node@v4\n" + VERSION_STEP), "uses-pinned"),
    "second-pinned": (second_checkout, "uses-pinned"),
    "in-tree": (sub('--prefix "$RUNNER_TEMP/claude-code" ', ""), "outside-tree"),
    "workspace-prefix": (sub('--prefix "$RUNNER_TEMP/claude-code"', '--prefix "$GITHUB_WORKSPACE/claude-code"'),
                         "outside-tree"),
    "second-install": (after_path_line('npm install --prefix "$RUNNER_TEMP/claude-code" left-pad'), "outside-tree"),
    "range": (lambda t: CLI_SPEC_RE.sub(PACKAGE + "@^2", t, 1), "cli-release"),
    "bare": (lambda t: CLI_SPEC_RE.sub(PACKAGE, t, 1), "cli-release"),
    "named-twice": (after_path_line("echo " + PACKAGE), "cli-release"),
    "no-strict": (sub("validate --strict .", "validate ."), "commands"),
    "no-dry-run": (sub("tag --dry-run --force", "tag --force"), "commands"),
    "push": (sub("tag --dry-run --force", "tag --dry-run --force --push"), "commands"),
    "swallow": (sub("validate --strict .\n", "validate --strict . || true\n"), "commands"),
    "no-version": (sub(VERSION_STEP, ""), "commands"),
    "elsewhere": (with_step_key(TAG_STEP, "working-directory: tests"), "commands"),
    "plugin-in-install": (after_path_line("claude plugin tag --push"), "commands"),
    "continue": (with_step_key(TAG_STEP, "continue-on-error: true"), "no-bypass"),
    "job-if": (sub(TIMEOUT, TIMEOUT + "    if: false\n"), "no-bypass"),
    "step-if": (with_step_key(TAG_STEP, "if: always()"), "no-bypass"),
    "renamed": (sub(f"  {JOB}:\n", "  plugin-check:\n"), "check-name"),
    "matrix": (sub(TIMEOUT, TIMEOUT + "    strategy:\n      matrix:\n        os: [ubuntu-latest]\n"), "check-name"),
    "job-name": (sub(TIMEOUT, TIMEOUT + "    name: x\n"), "check-name"),
    "job-needs": (sub(TIMEOUT, TIMEOUT + "    needs: [x]\n"), "check-name"),
    "extra-line": (sub(PATH_LINE, PATH_LINE + '          echo x >> "$GITHUB_PATH"\n'), "exact"),
    "mis-nested": (sub(TIMEOUT, "  " + TIMEOUT), "readable"),
    "floor-version": (sub(FLOOR_ENV_LINE, FLOOR_ENV_LINE + "9"), "floor-version"),
    "floor-no-path": (sub(f"          {FLOOR_EXPORT}\n", ""), "floor-commands"),
    "floor-shared-config": (sub("claude-config-floor", "claude-config"), "floor-commands"),
    "floor-shared-home": (sub(' HOME="$RUNNER_TEMP/claude-home-floor"', ""), "floor-commands"),
    "floor-unchecked": (sub(f"          {FLOOR_VERSION_CHECK}\n", ""), "floor-commands"),
    "floor-swallow": (sub("install gantry@gantry", "install gantry@gantry || true"), "commands"),
    "floor-in-tree": (sub('"$RUNNER_TEMP/claude-code-floor"', '"$GITHUB_WORKSPACE/claude-code-floor"'),
                      "outside-tree"),
    "floor-latest": (sub(f'@${FLOOR_KEY}"', '@latest"'), "cli-release"),
    "floor-first": (floor_step_first, "commands"),
    "floor-env-bypass": (sub(FLOOR_ENV_LINE, '          npm_config_dry_run: "true"\n' + FLOOR_ENV_LINE), "no-bypass"),
    "job-env": (sub(TIMEOUT, TIMEOUT + '    env:\n      DISABLE_AUTOUPDATER: "1"\n'), "no-bypass"),
}


@pytest.fixture(params=[LATEST, PACKAGE + "@1.2.3"], ids=["latest", "pinned"])
def committed_workflow(request):
    """The committed workflow, at @latest and at the exact-release pin README step 3 allows."""
    text = workflow_text()
    assert text is not None, "the workflow file is missing"
    return CLI_SPEC_RE.sub(request.param, text)


@pytest.mark.parametrize("case", sorted(MUTATIONS))
def test_mutation_is_caught(case, committed_workflow):
    edit, rule = MUTATIONS[case]
    text = committed_workflow
    mutated = edit(text)
    assert mutated != text, f"{case}: the edit did not change the file"
    problems = manifest_check_problems(mutated, readme_text())
    assert any(p.startswith(rule + ": ") for p in problems), problems


def test_exact_release_pin_is_accepted():
    text = workflow_text()
    assert text is not None, "the workflow file is missing"
    assert manifest_check_problems(CLI_SPEC_RE.sub(PACKAGE + "@1.2.3", text), readme_text()) == []


@pytest.mark.verifies("gantry:QA-7")
def test_floor_follows_the_readme_row():
    readme = readme_text()
    edited = readme.replace("| Claude Code | ", "| Claude Code | 9", 1)
    assert edited != readme, "the README has no Claude Code row"
    problems = manifest_check_problems(workflow_text(), edited)
    assert any(p.startswith("floor-version: ") for p in problems), problems


@pytest.mark.verifies("gantry:QA-7")
def test_readme_claude_code_row_names_the_floor_check():
    """The row's version is the floor-version rule's (test_workflow_has_no_problems); this checks its words."""
    rows = readme_version_rows(readme_text(), "Claude Code")
    assert len(rows) == 1, rows
    for part in ("`.github/workflows/manifest-check.yml`", "`claude plugin marketplace add`",
                 "`claude plugin install gantry@gantry`", "with no login",
                 "[Checks every release runs](#checks-every-release-runs)", "runs its launcher without asking each time",
                 "a command chained after the launcher still needs approval"):
        assert part in rows[0], part
    assert "Not yet stated" not in rows[0]


@pytest.mark.parametrize("spec", ["@latest", "@1.2.3", "@2.10.300"])
def test_cli_spec_accepts(spec):
    assert CLI_SPEC_RE.fullmatch(PACKAGE + spec)


@pytest.mark.parametrize("spec", ["", "@^1.2.3", "@~1.2.3", "@1.2", "@1.2.x", "@1.2.3.4", "@1.2.3-beta.1",
                                  "@1.2.3+build", "@01.2.3", "@next", "@latest-1", "@>=1.2.3"])
def test_cli_spec_refuses(spec):
    assert CLI_SPEC_RE.search(PACKAGE + spec) is None


# --- README "Cutting a release" step 3 states the CI check and its policy ---

# The step, read whitespace-collapsed, must hold each literal; a re-wrap changes nothing.
STEP3_LITERALS = (
    "claude plugin validate --strict .",
    "`.github/workflows/manifest-check.yml`",
    "every pull request and every push to `main`",
    "latest Claude Code release",
    "This step stays",
    "the commit being tagged",
    "is a defect",
    "](#supported-versions)",
    "an issue is opened",
    "stays a required check",
    "pin the job to the last release that passed until the fix merges",
    "The fix's pull request restores the `@latest` spec",
    f"`{PACKAGE}@<version>`",
    f"`{LATEST}`",
    "records the pin in that issue",
    f"`{FLOOR_KEY}`",
    "never raised to make the job pass",
)
WORKFLOW_MISSING = "README.md: release step 3 names a workflow file that does not exist"
WORKFLOW_UNREADABLE = "README.md: release step 3 names a workflow file that cannot be read"
WRONG_TRIGGERS = "README.md: release step 3 states triggers the workflow does not have"


def step3_problems(readme, workflow):
    """Every problem with release step 3's CI paragraph, as `README.md: ...`; [] when it has none."""
    step = release_step(readme, 3)
    problems = [f"README.md: release step 3 lacks {literal!r}" for literal in STEP3_LITERALS if literal not in step]
    if workflow is None:
        return problems + [WORKFLOW_MISSING]
    try:
        tree = read_workflow(workflow)
    except Unreadable:
        tree = None
    if not isinstance(tree, dict) or "on" not in tree:
        problems.append(WORKFLOW_UNREADABLE)
    elif tree["on"] != TRIGGERS:
        problems.append(WRONG_TRIGGERS)
    return problems


def drop_literal(text, literal):
    """`text` with `literal` removed once, whitespace-tolerantly."""
    return re.sub(r"\s+".join(map(re.escape, literal.split())), "", text, count=1)


def drop_from_step3(text, literal):
    """The README with `literal` removed once from step 3's own lines."""
    start = text.index("\n3. ", text.index(CUTTING))
    end = text.index("\n4. ", start)
    return text[:start] + drop_literal(text[start:end], literal) + text[end:]


def test_readme_step_3_has_no_problems():
    assert step3_problems(readme_text(), workflow_text()) == []


@pytest.mark.parametrize("literal", STEP3_LITERALS)
def test_readme_step_3_literal_dropped(literal):
    text = readme_text()
    mutated = drop_from_step3(text, literal)
    assert mutated != text, f"{literal!r} is not in step 3"
    assert step3_problems(mutated, workflow_text()) == [f"README.md: release step 3 lacks {literal!r}"]


def test_readme_step_3_follows_the_workflow_triggers():
    text = workflow_text()
    assert text is not None, "the workflow file is missing"
    edited = MUTATIONS["branches"][0](text)
    assert edited != text
    assert step3_problems(readme_text(), edited) == [WRONG_TRIGGERS]


@pytest.mark.parametrize("workflow, problem", [(None, WORKFLOW_MISSING),
                                               ("name: x\n  bad: nesting\n", WORKFLOW_UNREADABLE),
                                               ("name: x\n", WORKFLOW_UNREADABLE)])
def test_readme_step_3_needs_a_readable_workflow(workflow, problem):
    assert step3_problems(readme_text(), workflow) == [problem]


# --- README "Checks every release runs": the plugin check at the oldest Claude Code, and on Windows (#147) ---

RELEASE_CHECKS = "### Checks every release runs"
RELEASE_FLOOR_LITERALS = (
    "claude plugin marketplace add mtibbits/gantry",
    "DISABLE_AUTOUPDATER=1",
    'CLAUDE_CONFIG_DIR="<cc-config>"',
    'HOME="<cc-home>"',
    "without asking to approve the Bash call",
    "close that shell and delete `<cc>`, `<cc-config>` and `<cc-home>`",
)
WINDOWS_RELEASE_LITERALS = (
    "On Windows, by hand, with the latest Git for Windows",
    "steps 4 and 5 of the plugin check run too",
    "a copy of the one prepared on Linux",
    "`claude --version`, `git --version` and `bash --version` there, run in Git Bash, are recorded",
)
# The rule for what a release posts must cover the floor bullet's folders too.
FLOOR_PLACEHOLDERS = ("`<cc>`", "`<cc-config>`", "`<cc-home>`")
PATH_RULE_RE = re.compile(r"writes every local path as (.*?), and must pass", re.DOTALL)


def release_floor_problems(readme):
    """Every problem with the floor and Windows bullets, each `<rule>: <what>`; [] when they have none."""
    # Read whitespace-collapsed: a re-wrap changes nothing.
    checks = _flat(_subsection(readme, RELEASE_CHECKS))
    oldest = readme_oldest(readme, "Claude Code")
    problems = []
    named = re.findall(re.escape(PACKAGE) + r"@(\d+\.\d+\.\d+)", checks)
    if named != [oldest]:
        problems.append(f"release-floor: the {PACKAGE} releases named are {named}, not the README row's {oldest!r} once")
    problems += [f"release-floor: lacks {literal!r}" for literal in RELEASE_FLOOR_LITERALS if literal not in checks]
    problems += [f"release-windows: lacks {literal!r}" for literal in WINDOWS_RELEASE_LITERALS if literal not in checks]
    rule = PATH_RULE_RE.search(checks)
    missing = [name for name in FLOOR_PLACEHOLDERS if rule is None or name not in rule.group(1)]
    if missing:
        problems.append(f"release-paths: the posted-path rule lacks {', '.join(missing)}")
    return problems


def edit_release_checks(text, edit):
    """The README with `edit` applied to the release checks' own lines."""
    checks = _subsection(text, RELEASE_CHECKS)
    assert checks and text.count(checks) == 1
    return text.replace(checks, edit(checks))


@pytest.mark.verifies("gantry:QA-7")
def test_release_checks_have_no_floor_problems():
    assert release_floor_problems(readme_text()) == []


@pytest.mark.verifies("gantry:QA-7")
def test_release_floor_follows_the_row():
    text = readme_text()
    edited = edit_release_checks(text, lambda checks: checks.replace(PACKAGE + "@", PACKAGE + "@9"))
    assert edited != text, "the release checks name no release"
    problems = release_floor_problems(edited)
    assert any(p.startswith("release-floor: ") for p in problems), problems


@pytest.mark.verifies("gantry:QA-7")
@pytest.mark.parametrize("literal", RELEASE_FLOOR_LITERALS + WINDOWS_RELEASE_LITERALS)
def test_release_floor_literal_dropped(literal):
    text = readme_text()
    edited = edit_release_checks(text, lambda checks: drop_literal(checks, literal))
    assert edited != text, f"{literal!r} is not in the release checks"
    rule = "release-windows" if literal in WINDOWS_RELEASE_LITERALS else "release-floor"
    assert release_floor_problems(edited) == [f"{rule}: lacks {literal!r}"]


@pytest.mark.verifies("gantry:QA-7")
@pytest.mark.parametrize("name", FLOOR_PLACEHOLDERS)
def test_release_path_rule_placeholder_dropped(name):
    text = readme_text()
    edited = edit_release_checks(
        text, lambda checks: PATH_RULE_RE.sub(lambda m: m.group(0).replace(name, "", 1), checks, count=1))
    assert edited != text, f"{name} is not in the posted-path rule"
    assert release_floor_problems(edited) == [f"release-paths: the posted-path rule lacks {name}"]


@pytest.mark.verifies("gantry:QA-7")
def test_release_checks_run_the_plugin_on_windows():
    checks = _flat(_subsection(readme_text(), RELEASE_CHECKS))
    assert [checks.count(literal) for literal in WINDOWS_RELEASE_LITERALS] == [1] * len(WINDOWS_RELEASE_LITERALS)
    assert not [p for p in release_floor_problems(readme_text()) if p.startswith("release-windows: ")]

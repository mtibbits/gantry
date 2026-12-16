""".github/workflows/manifest-check.yml has the shape #145 asks for.

The job checks the plugin manifests with the latest Claude Code CLI on every
pull request and push to main: `claude plugin validate --strict .` and
`claude plugin tag --dry-run --force`, with the CLI installed outside the work
tree and no secret. The file is read with the pages workflow's reader (no
second YAML reader). `manifest_check_problems` is the one predicate: the
committed file must give [], and each mutation row edits a copy of the real
file and must give the named rule's problem. The rules describe the one job
`manifest-check` as it ships.
"""

import re
from pathlib import Path

import pytest

from helpers_docs import markdown_text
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


def _job_and_steps(tree):
    jobs, job = _get(tree, "jobs"), _get(tree, "jobs", JOB)
    steps = [s for s in _steps(tree, JOB) if isinstance(s, dict)]
    return jobs if isinstance(jobs, dict) else {}, job if isinstance(job, dict) else {}, steps


def manifest_check_problems(text):
    """Every problem with the workflow's shape, each `<rule>: <what>`; [] when it has none."""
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

    where = _tree_difference(_as_latest(tree), EXPECTED_TREE)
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
    if len(installs) != 1 or not installs[0].startswith(INSTALL_PREFIX):
        problems.append(f"outside-tree: the npm install lines are {installs}, not one that starts "
                        f"{INSTALL_PREFIX.strip()}")

    joined = "\n".join(lines)
    if len(CLI_SPEC_RE.findall(joined)) != 1 or joined.count(PACKAGE) != 1:
        problems.append(f"cli-release: {PACKAGE} is not named once, at @latest or one exact release")

    if steps[-3:] != COMMAND_STEPS:
        problems.append(f"commands: the last three steps are not exactly {list(COMMANDS)}")
    plugin_lines = [line for line in lines if "claude plugin" in line]
    if plugin_lines != ["run: " + command for command in COMMANDS[1:]]:
        problems.append(f"commands: the lines naming `claude plugin` are {plugin_lines}")

    if any("continue-on-error" in line for line in lines):
        problems.append("no-bypass: continue-on-error appears")
    if "if" in job or any("if" in step for step in steps):
        problems.append("no-bypass: the job or a step has an `if`")
    return problems


def test_workflow_has_no_problems():
    assert manifest_check_problems(workflow_text()) == []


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
    problems = manifest_check_problems(mutated)
    assert any(p.startswith(rule + ": ") for p in problems), problems


def test_exact_release_pin_is_accepted():
    text = workflow_text()
    assert text is not None, "the workflow file is missing"
    assert manifest_check_problems(CLI_SPEC_RE.sub(PACKAGE + "@1.2.3", text)) == []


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


def readme_text():
    return markdown_text(ROOT / "README.md")


def drop_from_step3(text, literal):
    """The README with `literal` removed once from step 3's own lines, whitespace-tolerantly."""
    start = text.index("\n3. ", text.index(CUTTING))
    end = text.index("\n4. ", start)
    pattern = r"\s+".join(map(re.escape, literal.split()))
    return text[:start] + re.sub(pattern, "", text[start:end], count=1) + text[end:]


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

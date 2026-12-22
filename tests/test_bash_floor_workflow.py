""".github/workflows/bash-floor.yml has the shape #147 asks for (QA-7).

The job runs the launcher's tests (tests/test_cli.py, `test_launcher_*`) on
Ubuntu with bash at the README's oldest supported version (Supported versions,
the `| bash |` row) first on `PATH`. One step builds bash from its release
tarball, checked against its SHA-256; the last step, and no other, puts that
bash on its own `PATH`, asserts the version and runs the tests. The file is
read with the pages workflow's reader (no second YAML reader).
`bash_floor_problems` is the one predicate, over the workflow, the README and
tests/test_cli.py as explicit texts: the committed files must give [], and each
mutation row edits a copy of one real text and must give the named rule's
problem.
"""

import ast
import re

import pytest

from test_git_floor_workflow import (
    FLOOR_PYTHON,
    READ_ONLY,
    README,
    SHA256_RE,
    WORKFLOWS,
    _read,
    _run_lines,
    drop_line,
    move_after,
    short_sha,
    text_or_none,
)
from test_pages_workflow import _get, _index, _steps, _uses, content_lines, sub
from test_samples import ROOT

FLOOR = WORKFLOWS / "bash-floor.yml"
CLI_TESTS = ROOT / "tests" / "test_cli.py"

JOB = "bash-floor"
TRIGGERS = {"push": {"branches": "[main]"}, "pull_request": None}
FLOOR_ENV = {"FLOOR_BASH", "FLOOR_BASH_SHA256"}
FLOOR_RE = re.compile(r"\d+\.\d+")
FLOOR_BIN = "bash-floor/bin"
PIP_RUN = 'python -m pip install -e ".[dev]"'
CURL_LINE = ("curl -fsSL --proto '=https' --tlsv1.2 -o \"$RUNNER_TEMP/bash.tar.gz\" "
             '"https://ftp.gnu.org/gnu/bash/bash-$FLOOR_BASH.tar.gz"')
CHECK_LINE = 'echo "$FLOOR_BASH_SHA256  $RUNNER_TEMP/bash.tar.gz" | sha256sum -c -'
TAR_LINE = 'tar -xzf "$RUNNER_TEMP/bash.tar.gz" -C "$RUNNER_TEMP"'
BUILD_LINE = ('(cd "$RUNNER_TEMP/bash-$FLOOR_BASH" && ./configure --prefix="$RUNNER_TEMP/bash-floor" '
              'CC="gcc -std=gnu17 -fpermissive" && make -j"$(nproc)" && make install)')
TEST_LINES = (
    'export PATH="$RUNNER_TEMP/bash-floor/bin:$PATH"',
    "type -ap bash",
    "bash --version",
    'test "$(command -v bash)" = "$RUNNER_TEMP/bash-floor/bin/bash"',
    'test "$(bash -c \'echo "${BASH_VERSINFO[0]}.${BASH_VERSINFO[1]}.${BASH_VERSINFO[2]}"\')" = "$FLOOR_BASH.0"',
    "python -m pytest -q -rs tests/test_cli.py -k test_launcher",
)
# Raise it when adding launcher tests; the job must never select fewer.
LAUNCHER_FLOOR = 8
WINDOWS_ONLY_MARK = "pytest.mark.skipif(os.name == 'nt',"


def readme_bash_rows(readme_text):
    return [line for line in readme_text.split("\n") if line.startswith("| bash |")]


def readme_bash_oldest(readme_text):
    """The README bash row's second cell, the oldest supported bash (X.Y); None without one row."""
    rows = readme_bash_rows(readme_text)
    return rows[0].split("|")[2].strip() if len(rows) == 1 else None


def _subject_problems(cli_text):
    """`-k test_launcher` selects by name, so the names and the bash mark must agree; and since pytest
    exits 0 when every test skips, that mark may skip on Windows only and be the tests' only decorator."""
    body = ast.parse(cli_text).body
    functions = [node for node in body if isinstance(node, ast.FunctionDef)]
    named = {f.name for f in functions if f.name.startswith("test_launcher_")}
    marked = {f.name for f in functions
              if any(isinstance(d, ast.Name) and d.id == "needs_posix_bash" for d in f.decorator_list)}
    problems = []
    if named != marked:
        problems.append(f"subjects: test_launcher_* and @needs_posix_bash differ on {sorted(named ^ marked)}")
    decorated = sorted(f.name for f in functions if f.name in named and len(f.decorator_list) > 1)
    if decorated:
        problems.append(f"subjects: a decorator beside @needs_posix_bash on {decorated}")
    marks = [ast.unparse(node.value) for node in body if isinstance(node, ast.Assign)
             and [ast.unparse(target) for target in node.targets] == ["needs_posix_bash"]]
    if len(marks) != 1 or not marks[0].startswith(WINDOWS_ONLY_MARK):
        problems.append(f"subjects: needs_posix_bash is {marks}, not one {WINDOWS_ONLY_MARK} ...)")
    if len(named) < LAUNCHER_FLOOR:
        problems.append(f"subjects: {len(named)} test_launcher_* tests, fewer than {LAUNCHER_FLOOR}")
    return problems


def bash_floor_problems(floor_text, readme_text, cli_text):
    """Every problem with the floor workflow's shape, each `<rule>: <what>`; [] when it has none."""
    tree = _read(floor_text, "bash-floor workflow")
    if isinstance(tree, str):
        return [tree]
    problems = []
    jobs = _get(tree, "jobs")
    jobs = jobs if isinstance(jobs, dict) else {}
    job = jobs.get(JOB) if isinstance(jobs.get(JOB), dict) else {}
    steps = [s for s in _steps(tree, JOB) if isinstance(s, dict)]
    last = steps[-1] if steps else {}
    build_at = _index(steps, lambda s: "./configure" in str(s.get("run", "")))
    build = steps[build_at] if build_at is not None else {}
    build_lines = _run_lines(build)
    run_lines = [line for step in steps for line in _run_lines(step)]

    if tree.get("on") != TRIGGERS:
        problems.append("triggers: `on` is not exactly a push to main and every pull_request")
    if "pull_request_target" in floor_text:
        problems.append("triggers: pull_request_target appears in the file")

    if tree.get("permissions") != READ_ONLY:
        problems.append("permissions: the workflow's permissions are not exactly contents: read")
    if job.get("permissions") != READ_ONLY:
        problems.append(f"permissions: job {JOB}'s permissions are not exactly contents: read")

    if list(jobs) != [JOB]:
        problems.append(f"runner: the jobs are {sorted(jobs)}, not exactly [{JOB!r}]")
    if job.get("runs-on") != "ubuntu-latest":
        problems.append(f"runner: runs-on is {job.get('runs-on')!r}, not ubuntu-latest")
    for key in ("strategy", "container", "services"):
        if key in job:
            problems.append(f"runner: the job has a {key!r}")

    pythons = [n for n, step in enumerate(steps) if _uses("actions/setup-python")(step)]
    if (len(pythons) != 1 or build_at is None or pythons[0] > build_at
            or _get(steps[pythons[0]], "with", "python-version") != FLOOR_PYTHON):
        problems.append(f"python: not one setup-python step with python-version {FLOOR_PYTHON} before the build")
    if [PIP_RUN] not in [_run_lines(step) for step in steps]:
        problems.append(f"python: no step runs {PIP_RUN}")

    env = job.get("env") if isinstance(job.get("env"), dict) else {}
    # The reader keeps a value's quotes; YAML needs them, since it reads 3.0 as 3.
    version, oldest = str(env.get("FLOOR_BASH")).strip('"'), readme_bash_oldest(readme_text)
    if not FLOOR_RE.fullmatch(version) or version != oldest:
        problems.append(f"floor-version: FLOOR_BASH is {version!r}, not the X.Y of the README bash row, {oldest!r}")

    if not SHA256_RE.fullmatch(str(env.get("FLOOR_BASH_SHA256"))):
        problems.append(f"checksum: FLOOR_BASH_SHA256 is {env.get('FLOOR_BASH_SHA256')!r}, not 64 lowercase hex")
    download = [line for line in build_lines if line in (CURL_LINE, CHECK_LINE, TAR_LINE)]
    if download != [CURL_LINE, CHECK_LINE, TAR_LINE]:
        problems.append("checksum: the build step's curl, sha256sum and tar lines are not each there once, in that order")
    if (others := [line for line in run_lines if "curl" in line and line != CURL_LINE]):
        problems.append(f"checksum: other lines name curl: {others}")

    # Exact, shell included: a `set +e`, say, would carry on past a failed checksum.
    if build.get("shell") != "bash" or build_lines != [CURL_LINE, CHECK_LINE, TAR_LINE, BUILD_LINE]:
        problems.append(f"build: the build step is not bash running the download lines and then {BUILD_LINE}")

    if any(name in line for line in run_lines for name in ("GITHUB_PATH", "GITHUB_ENV")):
        problems.append("scoped-path: a step writes GITHUB_PATH or GITHUB_ENV")
    if any(FLOOR_BIN in str(step.get("run", "")) for step in steps[:-1]):
        problems.append(f"scoped-path: a step before the last names {FLOOR_BIN}")

    if last.get("shell") != "bash" or tuple(_run_lines(last)) != TEST_LINES:
        problems.append(f"test-step: the last step is not bash running exactly {TEST_LINES}")
    if any("pytest" in str(step.get("run", "")) for step in steps[:-1]):
        problems.append("test-step: a step before the last runs pytest")

    problems += _subject_problems(cli_text)

    if any("continue-on-error" in content for _, content in content_lines(floor_text)):
        problems.append("no-bypass: continue-on-error appears")
    if "if" in job or any("if" in step for step in steps):
        problems.append("no-bypass: the job or a step has an `if`")
    # An env (PYTEST_ADDOPTS, say) could make the floor run collect only.
    if set(env) != FLOOR_ENV:
        problems.append(f"no-bypass: the job's env keys are {sorted(env)}, not exactly {sorted(FLOOR_ENV)}")
    if "env" in tree or "defaults" in tree or "defaults" in job or any("env" in step for step in steps):
        problems.append("no-bypass: the workflow, the job or a step sets env or defaults beyond the job's FLOOR_* env")
    return problems


def real_texts():
    return {"floor": text_or_none(FLOOR), "readme": text_or_none(README), "cli": text_or_none(CLI_TESTS)}


pytestmark = pytest.mark.verifies("gantry:QA-7")


def test_workflow_has_no_problems():
    texts = real_texts()
    assert bash_floor_problems(texts["floor"], texts["readme"], texts["cli"]) == []


JOB_TIMEOUT = "    timeout-minutes: 15\n"
JOB_ENV = '      FLOOR_BASH: "4.1"\n'
BASH_RUN = "      - shell: bash\n        run: |\n"
BUILD_HEAD = BASH_RUN + "          curl "
TEST_HEAD = BASH_RUN + "          export PATH="


def in_step(head, line):
    """Add a key line to the step that starts with `head`."""
    return sub(head, head.replace("        run: |\n", f"        {line}\n        run: |\n"))


# id: (which text the edit applies to, the edit, the rule whose problem it must produce)
MUTATIONS = {
    "readable": ("floor", sub("permissions:\n  contents: read\n", "permissions:\n  [contents: read\n"), "readable"),
    "triggers": ("floor", sub("  pull_request:\n", '  pull_request:\n    paths: ["tools/**"]\n'), "triggers"),
    "triggers-target": ("floor", sub("  pull_request:\n", "  pull_request:\n  pull_request_target:\n"), "triggers"),
    "permissions": ("floor", sub("\npermissions:\n  contents: read\n", "\npermissions:\n  contents: write\n"),
                    "permissions"),
    "permissions-job": ("floor", sub("    permissions:\n      contents: read\n",
                                     "    permissions:\n      contents: write\n"), "permissions"),
    "runner": ("floor", sub("runs-on: ubuntu-latest", "runs-on: ubuntu-22.04"), "runner"),
    "runner-container": ("floor", sub(JOB_TIMEOUT, JOB_TIMEOUT + "    container: bash:5.2\n"), "runner"),
    "python": ("floor", sub('python-version: "3.11"', 'python-version: "3.12"'), "python"),
    "python-no-install": ("floor", sub(f"      - run: {PIP_RUN}\n", ""), "python"),
    "floor-version": ("floor", sub(JOB_ENV, JOB_ENV.replace("4.1", "4.2")), "floor-version"),
    "floor-version-readme": ("readme", sub("| bash | 4.1 |", "| bash | 4.2 |"), "floor-version"),
    "checksum-short": ("floor", short_sha("FLOOR_BASH_SHA256"), "checksum"),
    "checksum-order": ("floor", move_after("| sha256sum -c -", 'tar -xzf "'), "checksum"),
    "checksum-url": ("floor", sub("https://ftp", "http://ftp"), "checksum"),
    "build-no-permissive": ("floor", sub('gnu17 -fpermissive"', 'gnu17"'), "build"),
    "build-no-std": ("floor", sub('"gcc -std=gnu17 ', '"gcc '), "build"),
    "build-cflags": ("floor", sub('CC="gcc -std=gnu17 -fpermissive"', 'CFLAGS="-std=gnu17 -fpermissive"'), "build"),
    "build-errexit": ("floor", sub(BUILD_HEAD, BUILD_HEAD.replace("curl ", "set +e\n          curl ")), "build"),
    "build-shell": ("floor", sub(BUILD_HEAD, BUILD_HEAD.replace("shell: bash", "shell: echo {0}")), "build"),
    "path-leak": ("floor", sub("&& make install)\n", "&& make install)\n"
                               '          echo "$RUNNER_TEMP/bash-floor/bin" >> "$GITHUB_PATH"\n'), "scoped-path"),
    "test-no-export": ("floor", drop_line('export PATH="$RUNNER_TEMP/bash-floor/bin'), "test-step"),
    "test-no-version": ("floor", drop_line("BASH_VERSINFO"), "test-step"),
    "test-no-print": ("floor", sub("          bash --version\n", ""), "test-step"),
    "test-select": ("floor", sub("-k test_launcher\n", "-k test_launcher_no_python\n"), "test-step"),
    "test-shell": ("floor", sub(TEST_HEAD, TEST_HEAD.replace("shell: bash", "shell: echo {0}")), "test-step"),
    "subjects-unmarked": ("cli", sub("@needs_posix_bash\n", ""), "subjects"),
    "subjects-renamed": ("cli", sub("def test_launcher_", "def check_launcher_"), "subjects"),
    "subjects-skipped": ("cli", sub("@needs_posix_bash\n", "@needs_posix_bash\n@pytest.mark.skip\n"), "subjects"),
    "subjects-mark-skips": ("cli", sub('skipif(\n    os.name == "nt",', "skipif(\n    True,"), "subjects"),
    "no-bypass": ("floor", sub(JOB_TIMEOUT, JOB_TIMEOUT + "    continue-on-error: true\n"), "no-bypass"),
    "no-bypass-env": ("floor", sub(JOB_ENV, JOB_ENV + '      PYTEST_ADDOPTS: "--co"\n'), "no-bypass"),
    "no-bypass-step-env": ("floor", in_step(TEST_HEAD, 'env:\n          PYTEST_ADDOPTS: "--co"'), "no-bypass"),
    "no-bypass-if": ("floor", in_step(BUILD_HEAD, "if: false"), "no-bypass"),
}


@pytest.mark.parametrize("case", sorted(MUTATIONS))
def test_mutation_flags_its_rule(case):
    target, edit, rule = MUTATIONS[case]
    texts = real_texts()
    assert texts[target] is not None, f"the {target} file is missing"
    mutated = edit(texts[target])
    assert mutated != texts[target], f"{case}: the edit did not change the text"
    texts[target] = mutated
    problems = bash_floor_problems(texts["floor"], texts["readme"], texts["cli"])
    assert any(p.startswith(rule + ": ") for p in problems), problems


def test_subjects_need_the_whole_launcher_set():
    """Dropping one marked test keeps the names and marks equal, so the count is what catches it."""
    texts = real_texts()
    pattern = r"@needs_posix_bash\ndef test_launcher_no_python\(.*?(?=\n\n\n)"
    edited, count = re.subn(pattern, "", texts["cli"], flags=re.DOTALL)
    assert count == 1
    problems = _subject_problems(edited)
    assert problems == [f"subjects: {LAUNCHER_FLOOR - 1} test_launcher_* tests, fewer than {LAUNCHER_FLOOR}"]


def test_readme_bash_row_names_the_floor_check():
    """The row's version is the floor-version rule's (test_workflow_has_no_problems); this checks its words."""
    rows = readme_bash_rows(real_texts()["readme"])
    assert len(rows) == 1, rows
    for part in ("`.github/workflows/bash-floor.yml`", "`tools/gantry-build.sh`", "first on `PATH`",
                 "the oldest release checked", "item 44",
                 "only the bash that comes with the latest Git for Windows is supported, "
                 "checked by hand at every release"):
        assert part in rows[0], part
    assert "Not yet stated" not in rows[0]

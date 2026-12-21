""".github/workflows/git-floor.yml has the shape #146 asks for (QA-7).

The job runs the whole suite on Ubuntu with git at the README's oldest
supported version (Supported versions, the `| git |` row) as the only `git` on
`PATH`. Its steps are test.yml's pytest job's steps, read with
`${{ matrix.python }}` as "3.11", with exactly two steps inserted just before
the pytest step: one builds zlib and git from checksummed release tarballs and
deletes every other git, and one prints and asserts the version. The file is
read with the pages workflow's reader (no second YAML reader).
`git_floor_problems` is the one predicate, over the floor workflow, test.yml
and the README as explicit texts: the committed files must give [], and each
mutation row edits a copy of one real text and must give the named rule's
problem. The `coupled` rule reads test.yml itself, so the two jobs cannot
drift apart.
"""

import re

import pytest

from helpers_docs import markdown_text
from test_pages_workflow import PIN_RE, Unreadable, _get, _index, _run_holds, _steps, read_workflow, sub
from test_samples import ROOT

WORKFLOWS = ROOT / ".github" / "workflows"
FLOOR = WORKFLOWS / "git-floor.yml"
TEST = WORKFLOWS / "test.yml"
README = ROOT / "README.md"

JOB = "git-floor"
TEST_JOB = "pytest"
READ_ONLY = {"contents": "read"}
PYTEST_RUN = "python -m pytest -q -rs -n 4 --dist loadfile"
MATRIX_PYTHON = "${{ matrix.python }}"
FLOOR_PYTHON = '"3.11"'
FLOOR_BIN = "$RUNNER_TEMP/git-floor/bin"
FLOOR_RE = re.compile(r"\d+\.\d+\.\d+")
SHA256_RE = re.compile(r"[0-9a-f]{64}")
FLOOR_ENV = {"FLOOR_GIT", "FLOOR_GIT_SHA256", "FLOOR_ZLIB", "FLOOR_ZLIB_SHA256"}

# Each download: (its SHA env, the archive, its exact curl line, its tar line).
CURL = "curl -fsSL --proto '=https' --tlsv1.2 -o "
ZLIB_ARCHIVE, GIT_ARCHIVE = "$RUNNER_TEMP/zlib.tar.gz", "$RUNNER_TEMP/git.tar.xz"
DOWNLOADS = {
    "zlib": ("FLOOR_ZLIB_SHA256", ZLIB_ARCHIVE,
             CURL + f'"{ZLIB_ARCHIVE}" "https://zlib.net/fossils/zlib-$FLOOR_ZLIB.tar.gz"',
             f'tar -xzf "{ZLIB_ARCHIVE}" -C "$RUNNER_TEMP"'),
    "git": ("FLOOR_GIT_SHA256", GIT_ARCHIVE,
            CURL + f'"{GIT_ARCHIVE}" "https://www.kernel.org/pub/software/scm/git/git-$FLOOR_GIT.tar.xz"',
            f'tar -xJf "{GIT_ARCHIVE}" -C "$RUNNER_TEMP"'),
}
RM_LINE = 'for dir in $(type -ap git | xargs -n1 dirname | sort -u); do sudo rm -f "$dir"/git "$dir"/git-*; done'
PATH_LINE = f'echo "{FLOOR_BIN}" >> "$GITHUB_PATH"'
VERSION_LINES = ("type -ap git", "git --version",
                 f'test "$(type -ap git)" = "{FLOOR_BIN}/git"',
                 'test "$(git --version)" = "git version $FLOOR_GIT"')


def text_or_none(path):
    """The file's text, CRLF read as LF; None when it is missing."""
    return markdown_text(path) if path.is_file() else None


def readme_git_rows(readme_text):
    return [line for line in readme_text.split("\n") if line.startswith("| git |")]


def readme_git_oldest(readme_text):
    """The README git row's second cell, the oldest supported git (X.Y); None without one row."""
    rows = readme_git_rows(readme_text)
    return rows[0].split("|")[2].strip() if len(rows) == 1 else None


def _normalized(node):
    """A copy with every pin read as @PIN and the test matrix's python read as the floor's."""
    if isinstance(node, dict):
        return {key: _normalized(value) for key, value in node.items()}
    if isinstance(node, list):
        return [_normalized(item) for item in node]
    if isinstance(node, str):
        return PIN_RE.sub("@PIN", node).replace(MATRIX_PYTHON, FLOOR_PYTHON)
    return node


def _run_lines(step):
    run = step.get("run") if isinstance(step, dict) else None
    return run.split("\n") if isinstance(run, str) else []


def _is_build(step):
    return any(line.startswith("make -C ") for line in _run_lines(step))


def _is_version(step):
    return "git --version" in _run_lines(step)


def _read(text, name):
    """The tree of a workflow text, or a `readable:` problem string."""
    if text is None:
        return f"readable: the {name} file is missing"
    try:
        tree = read_workflow(text)
    except Unreadable as e:
        return f"readable: {name}: {e}"
    if not isinstance(tree, dict):
        return f"readable: {name} is not a mapping"
    return tree


def _checksum_problems(lines, env):
    problems = []
    curls = [line for line in lines if line.startswith("curl ")]
    if sorted(curls) != sorted(curl for _, _, curl, _ in DOWNLOADS.values()):
        problems.append(f"checksum: the curl lines are {curls}, not exactly the two https release downloads")
    for name, (sha_env, archive, curl, tar) in DOWNLOADS.items():
        sha = env.get(sha_env)
        if not isinstance(sha, str) or not SHA256_RE.fullmatch(sha):
            problems.append(f"checksum: {sha_env} is {sha!r}, not 64 lowercase hex")
        check = f'echo "${sha_env}  {archive}" | sha256sum -c -'
        at = {key: (lines.index(line) if lines.count(line) == 1 else None)
              for key, line in (("curl", curl), ("check", check), ("tar", tar))}
        if None in at.values():
            problems.append(f"checksum: {name}: its curl, sha256sum and tar lines are not each there once")
            continue
        # The build reads what tar unpacks, so before tar is before the build.
        if not at["curl"] < at["check"] < at["tar"]:
            problems.append(f"checksum: {name}: sha256sum -c does not come after its curl and before its tar")
    return problems


def git_floor_problems(floor_text, test_text, readme_text):
    """Every problem with the floor workflow's shape, each `<rule>: <what>`; [] when it has none."""
    floor, test = _read(floor_text, "git-floor workflow"), _read(test_text, "test workflow")
    unreadable = [r for r in (floor, test) if isinstance(r, str)]
    if unreadable:
        return unreadable
    tree, test_tree = floor, test
    problems = []
    jobs = _get(tree, "jobs")
    jobs = jobs if isinstance(jobs, dict) else {}
    job = jobs.get(JOB) if isinstance(jobs.get(JOB), dict) else {}
    steps = _steps(tree, JOB)

    # coupled: test.yml's steps, with the two floor steps just before pytest.
    at = _index(steps, _run_holds("python -m pytest"))
    floor_steps = steps[at - 2:at] if at is not None and at >= 2 else []
    shared = steps[:at - 2] + steps[at:] if floor_steps else steps
    if not (floor_steps and _is_build(floor_steps[0]) and _is_version(floor_steps[1])):
        problems.append("coupled: the build and version steps are not the two steps just before pytest")
    elif any(_is_build(s) or _is_version(s) for s in shared):
        problems.append("coupled: a build or version step appears outside the two before pytest")
    # The floor job has no matrix: a copied step that reads one would be skipped or empty.
    if "matrix." in repr(_normalized(shared)):
        problems.append(f"coupled: a shared step reads the matrix beyond {MATRIX_PYTHON}")
    pythons = _get(test_tree, "jobs", TEST_JOB, "strategy", "matrix", "python")
    # The pages reader keeps a flow list as its text, so the quoted value is looked for in it.
    if not isinstance(pythons, str) or FLOOR_PYTHON not in pythons:
        problems.append(f"coupled: test.yml's matrix python is {pythons!r}, without {FLOOR_PYTHON}")
    if _normalized(shared) != _normalized(_steps(test_tree, TEST_JOB)):
        problems.append(f"coupled: the job's other steps are not test.yml's {TEST_JOB} steps "
                        f"(python {MATRIX_PYTHON} read as {FLOOR_PYTHON})")

    if tree.get("on") != test_tree.get("on"):
        problems.append("triggers: `on` is not test.yml's `on`")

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

    env = job.get("env") if isinstance(job.get("env"), dict) else {}
    version = env.get("FLOOR_GIT")
    if not isinstance(version, str) or not FLOOR_RE.fullmatch(version):
        problems.append(f"floor-version: FLOOR_GIT is {version!r}, not X.Y.Z")
    elif version.rsplit(".", 1)[0] != (oldest := readme_git_oldest(readme_text)):
        problems.append(f"floor-version: FLOOR_GIT {version} is not the README git row's oldest {oldest!r}")

    build = _run_lines(floor_steps[0]) if floor_steps else []
    problems += _checksum_problems(build, env)

    if RM_LINE not in build:
        problems.append(f"only-git: the build step lacks {RM_LINE}")
    if not build or build[-1] != PATH_LINE:
        problems.append(f"only-git: the build step does not end with {PATH_LINE}")
    version_lines = _run_lines(floor_steps[1]) if floor_steps else []
    if tuple(version_lines) != VERSION_LINES:
        problems.append(f"only-git: the version step's lines are not exactly {VERSION_LINES}")

    if "continue-on-error" in job or any(isinstance(s, dict) and "continue-on-error" in s for s in steps):
        problems.append("no-bypass: the job or a step has continue-on-error")
    if "if" in job or any(isinstance(s, dict) and "if" in s for s in floor_steps):
        problems.append("no-bypass: the job or a floor step has an `if`")
    # An env (PYTEST_ADDOPTS, say) could make the floor run collect only.
    if set(env) != FLOOR_ENV or not isinstance(job.get("env"), dict):
        problems.append(f"no-bypass: the job's env keys are {sorted(env)}, not exactly {sorted(FLOOR_ENV)}")
    if "env" in tree or "defaults" in tree or "defaults" in job:
        problems.append("no-bypass: the workflow or job sets env or defaults beyond the job's FLOOR_* env")
    if any(isinstance(s, dict) and "env" in s for s in floor_steps):
        problems.append("no-bypass: a floor step sets env")
    return problems


def real_texts():
    return text_or_none(FLOOR), text_or_none(TEST), text_or_none(README)


pytestmark = pytest.mark.verifies("gantry:QA-7")


def test_workflow_has_no_problems():
    assert git_floor_problems(*real_texts()) == []


def move_after(line, anchor):
    """Move the whole line holding `line` to just after the whole line holding `anchor`."""
    def edit(text):
        lines = text.split("\n")
        moved = lines.pop(next(n for n, x in enumerate(lines) if line in x))
        lines.insert(next(n for n, x in enumerate(lines) if anchor in x) + 1, moved)
        return "\n".join(lines)
    return edit


def drop_line(line):
    return lambda text: "\n".join(x for x in text.split("\n") if line not in x)


FLOOR_BLOCK_START = "      # The git floor"
PYTEST_STEP = f"      - run: {PYTEST_RUN}\n"


def floor_after_pytest(text):
    start, end = text.index(FLOOR_BLOCK_START), text.index("      # Four workers")
    block, rest = text[start:end], text[:start] + text[end:]
    return rest.replace(PYTEST_STEP, PYTEST_STEP + block, 1)


def short_sha(name):
    return lambda text: re.sub(rf"({name}: [0-9a-f]{{63}})[0-9a-f]", r"\1", text, count=1)


JOB_TIMEOUT = "    timeout-minutes: 20\n"

# id: (which text the edit applies to, the edit, the rule whose problem it must produce)
MUTATIONS = {
    "coupled-drift": ("floor", sub("      - run: npm ci --prefix tests/page_script\n", ""), "coupled"),
    "coupled-order": ("floor", floor_after_pytest, "coupled"),
    "readable": ("floor", sub("permissions:\n  contents: read\n", "permissions:\n  [contents: read\n"), "readable"),
    "triggers": ("floor", sub("  pull_request:\n", '  pull_request:\n    paths: ["gantry/**"]\n'), "triggers"),
    "triggers-target": ("floor", sub("  pull_request:\n", "  pull_request:\n  pull_request_target:\n"), "triggers"),
    "permissions": ("floor", sub("\npermissions:\n  contents: read\n", "\npermissions:\n  contents: write\n"),
                    "permissions"),
    "permissions-job": ("floor", sub("    permissions:\n      contents: read\n",
                                     "    permissions:\n      contents: write\n"), "permissions"),
    "runner": ("floor", sub("runs-on: ubuntu-latest", "runs-on: ubuntu-22.04"), "runner"),
    "floor-version": ("floor", sub("FLOOR_GIT: 2.45.0", "FLOOR_GIT: 2.46.0"), "floor-version"),
    "floor-version-readme": ("readme", sub("| git | 2.45 |", "| git | 2.46 |"), "floor-version"),
    "checksum-short": ("floor", short_sha("FLOOR_GIT_SHA256"), "checksum"),
    "checksum-order": ("floor", move_after("$FLOOR_GIT_SHA256  ", 'make -C "$RUNNER_TEMP/git-'), "checksum"),
    "checksum-url": ("floor", sub("https://www.kernel.org", "http://www.kernel.org"), "checksum"),
    "checksum-zlib-url": ("floor", sub("https://zlib.net", "http://zlib.net"), "checksum"),
    "checksum-zlib-order": ("floor", move_after("$FLOOR_ZLIB_SHA256  ", 'tar -xzf "$RUNNER_TEMP/zlib'), "checksum"),
    "checksum-zlib-short": ("floor", short_sha("FLOOR_ZLIB_SHA256"), "checksum"),
    "only-git-path": ("floor", drop_line('>> "$GITHUB_PATH"'), "only-git"),
    "only-git-type": ("floor", drop_line('test "$(type -ap git)"'), "only-git"),
    "only-git-rm": ("floor", drop_line("sudo rm -f"), "only-git"),
    "only-git-version": ("floor", drop_line('= "git version $FLOOR_GIT"'), "only-git"),
    "only-git-extra": ("floor", sub("          type -ap git\n          git --version\n",
                                    "          set +e\n          type -ap git\n          git --version\n"), "only-git"),
    "coupled-matrix": ("floor", sub("      - run: npm ci --prefix tests/page_script\n",
                                    "      - run: npm ci --prefix tests/page_script\n"
                                    "        if: matrix.os == 'ubuntu-latest'\n"), "coupled"),
    "coupled-python": ("test", sub('python: ["3.11", "3.x"]', 'python: ["3.12", "3.x"]'), "coupled"),
    "no-bypass": ("floor", sub(JOB_TIMEOUT, JOB_TIMEOUT + "    continue-on-error: true\n"), "no-bypass"),
    "no-bypass-env": ("floor", sub("      FLOOR_GIT: 2.45.0\n", '      PYTEST_ADDOPTS: "--co"\n      FLOOR_GIT: 2.45.0\n'),
                      "no-bypass"),
}


@pytest.mark.parametrize("case", sorted(MUTATIONS))
def test_mutation_flags_its_rule(case):
    target, edit, rule = MUTATIONS[case]
    texts = dict(zip(("floor", "test", "readme"), real_texts()))
    assert texts[target] is not None, f"the {target} file is missing"
    mutated = edit(texts[target])
    assert mutated != texts[target], f"{case}: the edit did not change the text"
    texts[target] = mutated
    problems = git_floor_problems(texts["floor"], texts["test"], texts["readme"])
    assert problems, f"{case}: no problem at all"
    assert any(p.startswith(rule + ": ") for p in problems), problems


def test_coupling_sees_a_test_yml_change():
    floor, test, readme = real_texts()
    assert test is not None and PYTEST_STEP in test
    edited = test.replace(PYTEST_STEP, "      - run: python -m pip list\n" + PYTEST_STEP, 1)
    problems = git_floor_problems(floor, edited, readme)
    assert any(p.startswith("coupled: ") for p in problems), problems


def test_readme_git_row_names_the_floor_check():
    """The row's version is the floor-version rule's (test_workflow_has_no_problems); this checks its words."""
    rows = readme_git_rows(real_texts()[2])
    assert len(rows) == 1, rows
    row = rows[0]
    for part in ("`.github/workflows/git-floor.yml`", "`tests/test_partial_clone.py`", "the only `git` on `PATH`"):
        assert part in row, part
    assert "not yet tested" not in row

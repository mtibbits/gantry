""".github/workflows/git-floor.yml has the shape #146 asks for (QA-7).

The job runs the whole suite on Ubuntu with git at the README's oldest
supported version (Supported versions, the `| git |` row) as the only `git` on
`PATH`. Its steps are test.yml's pytest job's steps, read with
`${{ matrix.python }}` as "3.11", with exactly two steps inserted just before
the pytest step: one builds zlib and git from checksummed release tarballs and
deletes every other git, and one prints and asserts the version. The file is
read with the pages workflow's reader (no second YAML reader). The build step's
download code is pinned line by line, and on POSIX it is also run, with a
stand-in for curl.
`git_floor_problems` is the one predicate, over the floor workflow, test.yml
and the README as explicit texts: the committed files must give [], and each
mutation row edits a copy of one real text and must give the named rule's
problem. The `coupled` rule reads test.yml itself, so the two jobs cannot
drift apart.
"""

import gzip
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
from types import SimpleNamespace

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

# The build step's download function, line by line as the reader gives it.
FETCH_LINES = [
    "fetch() {",
    'local sha="$1" out="$2" url="$3" try',
    "for try in 1 2 3; do",
    'rm -f "$out"',
    "if curl -fsSL --proto '=https' --tlsv1.2 -o \"$out\" \"$url\" && echo \"$sha  $out\" | sha256sum -c -; then",
    "return 0",
    "fi",
    'echo "fetch: try $try of 3 failed: $url"',
    "done",
    'if [ -e "$out" ]; then',
    'echo "fetch: the last try left $(stat -c %s "$out") bytes of type $(file -b --mime-type "$out"); '
    'the first 1024, in hex:"',
    'od -An -v -tx1 -w32 -N 1024 "$out"',
    "else",
    'echo "fetch: the last try left no file"',
    "fi",
    "exit 1",
    "}",
]
# Each download: (its SHA env, its exact fetch line, its tar line).
ZLIB_ARCHIVE, GIT_ARCHIVE = "$RUNNER_TEMP/zlib.tar.gz", "$RUNNER_TEMP/git.tar.xz"
DOWNLOADS = {
    "zlib": ("FLOOR_ZLIB_SHA256",
             f'fetch "$FLOOR_ZLIB_SHA256" "{ZLIB_ARCHIVE}" '
             '"https://github.com/madler/zlib/releases/download/v$FLOOR_ZLIB/zlib-$FLOOR_ZLIB.tar.gz"',
             f'tar -xzf "{ZLIB_ARCHIVE}" -C "$RUNNER_TEMP"'),
    "git": ("FLOOR_GIT_SHA256",
            f'fetch "$FLOOR_GIT_SHA256" "{GIT_ARCHIVE}" '
            '"https://www.kernel.org/pub/software/scm/git/git-$FLOOR_GIT.tar.xz"',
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


def _split_fetch(lines):
    """(the build step's `fetch` function through its closing brace, the lines after it)."""
    end = lines.index("}") + 1 if lines[:1] == ["fetch() {"] and "}" in lines else 0
    return lines[:end], lines[end:]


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
    function, rest = _split_fetch(lines)
    if function != FETCH_LINES:
        problems.append("checksum: the build step does not start with exactly the pinned fetch function")
    calls = [call for _, call, _ in DOWNLOADS.values()]
    others = [line for line in rest if line not in calls and any(part in line for part in ("curl", "fetch", "://"))]
    if others:
        problems.append(f"checksum: beside the two pinned fetch calls, the build step has {others}")
    for name, (sha_env, call, tar) in DOWNLOADS.items():
        sha = env.get(sha_env)
        if not isinstance(sha, str) or not SHA256_RE.fullmatch(sha):
            problems.append(f"checksum: {sha_env} is {sha!r}, not 64 lowercase hex")
        if (rest.count(call), rest.count(tar)) != (1, 1):
            problems.append(f"checksum: {name}: its fetch and tar lines are not each there once")
        # The build reads what tar unpacks, so before tar is before the build.
        elif rest.index(tar) != rest.index(call) + 1:
            problems.append(f"checksum: {name}: its tar line is not the line after its fetch")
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


def before_make(line):
    """Add a line to the build step, just before git's own make."""
    return sub("          make -C ", f"          {line}\n          make -C ")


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
    "checksum-order": ("floor", move_after('fetch "$FLOOR_GIT_SHA256"', 'tar -xJf "$RUNNER_TEMP/git'), "checksum"),
    "checksum-url": ("floor", sub("https://www.kernel.org", "http://www.kernel.org"), "checksum"),
    "checksum-zlib-url": ("floor", sub("https://github.com/madler", "http://github.com/madler"), "checksum"),
    "checksum-zlib-order": ("floor", move_after('fetch "$FLOOR_ZLIB_SHA256"', 'tar -xzf "$RUNNER_TEMP/zlib'), "checksum"),
    "checksum-zlib-short": ("floor", short_sha("FLOOR_ZLIB_SHA256"), "checksum"),
    "checksum-fetch-unchecked": ("floor", sub(' && echo "$sha  $out" | sha256sum -c -', ""), "checksum"),
    "checksum-fetch-proto": ("floor", sub(" --proto '=https'", ""), "checksum"),
    "checksum-fetch-stale": ("floor", drop_line('rm -f "$out"'), "checksum"),
    "checksum-fetch-return": ("floor", sub("\n            exit 1\n", "\n            return 1\n"), "checksum"),
    "checksum-fetch-ignored": ("floor", sub('git-$FLOOR_GIT.tar.xz"\n', 'git-$FLOOR_GIT.tar.xz" || true\n'), "checksum"),
    # One row for each part of the "nothing else downloads" check.
    "checksum-other-download": ("floor", before_make('curl -fsSLO "$OTHER_URL"'), "checksum"),
    "checksum-other-wget": ("floor", before_make("wget -q https://example.org/other.tar.gz"), "checksum"),
    "checksum-other-fetch": ("floor", before_make('fetch "$FLOOR_GIT_SHA256" "$RUNNER_TEMP/other" "$OTHER_URL"'),
                             "checksum"),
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


# --- the download code, run with a stand-in for curl -------------------------
# The lines come from the workflow itself, so what runs here is what the job runs.

needs_job_tools = pytest.mark.skipif(
    os.name == "nt", reason="the job runs only on Ubuntu, with GNU coreutils and file"
)

# Per tarball: its SHA env, its archive's name, its tar mode, its unpacked folder, its URL.
TARBALLS = {
    "zlib": ("FLOOR_ZLIB_SHA256", "zlib.tar.gz", "w:gz", "zlib-{FLOOR_ZLIB}",
             "https://github.com/madler/zlib/releases/download/v{FLOOR_ZLIB}/zlib-{FLOOR_ZLIB}.tar.gz"),
    "git": ("FLOOR_GIT_SHA256", "git.tar.xz", "w:xz", "git-{FLOOR_GIT}",
            "https://www.kernel.org/pub/software/scm/git/git-{FLOOR_GIT}.tar.xz"),
}

# Records each call, then plays the next entry of plan.json: [file to deliver or null, exit code].
CURL_STAND_IN = """\
import json
import shutil
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
args = sys.argv[1:]
out = Path(args[args.index("-o") + 1])
with open(here / "calls.jsonl", "a+", encoding="utf-8") as calls:
    calls.seek(0)
    done = len(calls.readlines())
    calls.write(json.dumps({"args": args, "found": out.exists()}) + "\\n")
name, code = json.loads((here / "plan.json").read_text(encoding="utf-8"))[done]
if name is not None:
    shutil.copyfile(here / name, out)
sys.exit(code)
"""

RIGHT, WRONG, PLANTED = ("right", 0), ("wrong", 0), ("planted", 0)
REFUSED, CUT_OFF = (None, 22), (None, 56)  # curl's exits for an HTTP error and a dropped connection

PAGE = (b"<!DOCTYPE html>\n<html><head><title>suspended</title></head><body>\n"
        b"::error::planted\n  ::error::planted\n##[error]planted\n" + b"<p>filler</p>\n" * 100 + b"</body></html>\n")
HEX_LINE_RE = re.compile(r"(?: [0-9a-f]{2})+")
SHOWN = 1024


def floor_job():
    """The committed workflow's git-floor job: (its FLOOR_* env, its build step's lines)."""
    tree = read_workflow(text_or_none(FLOOR))
    build = next(step for step in _steps(tree, JOB) if _is_build(step))
    return _get(tree, "jobs", JOB, "env"), _run_lines(build)


def download_script(name):
    """The workflow's own lines that download, check and unpack one tarball."""
    head, body = _split_fetch(floor_job()[1])

    def at(start):
        return next(n for n, line in enumerate(body) if line.startswith(start))

    start, end = {"zlib": (0, at("tar -xzf ")), "git": (at('(cd "$RUNNER_TEMP/zlib-') + 1, at("tar -xJf "))}[name]
    return "\n".join(head + body[start:end + 1]) + "\n"


def tarball(mode, folder, member):
    """A small valid tarball holding one empty file, <folder>/<member>."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode=mode) as archive:
        archive.addfile(tarfile.TarInfo(f"{folder}/{member}"))
    return out.getvalue()


def run_download(tmp_path, name, plan, planted=b""):
    """Run one tarball's lines as the job does, with curl playing `plan`."""
    env, _ = floor_job()
    sha_env, archive, mode, folder, url = TARBALLS[name]
    folder = folder.format(**env)
    stand_in, temp = tmp_path / "stand-in", tmp_path / "runner-temp"
    stand_in.mkdir()
    temp.mkdir()
    files = {"right": tarball(mode, folder, "right"), "wrong": tarball(mode, folder, "wrong"), "planted": planted}
    for file, data in files.items():
        (stand_in / file).write_bytes(data)
    (stand_in / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    curl = stand_in / "curl"
    curl.write_bytes(f"#!{sys.executable}\n{CURL_STAND_IN}".encode())
    curl.chmod(0o755)
    script = tmp_path / "step.sh"
    script.write_bytes(download_script(name).encode())
    done = subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", str(script)],  # GitHub's own `shell: bash`
        env={**os.environ, **env, sha_env: hashlib.sha256(files["right"]).hexdigest(), "RUNNER_TEMP": str(temp),
             "PATH": f"{stand_in}{os.pathsep}{os.environ['PATH']}"},
        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60, check=False,
    )
    calls = [json.loads(line) for line in (stand_in / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
    return SimpleNamespace(
        rc=done.returncode, out=done.stdout, err=done.stderr, calls=calls, archive=archive, folder=folder,
        url=url.format(**env), left=sorted(path.relative_to(temp).as_posix() for path in temp.rglob("*")))


@needs_job_tools
@pytest.mark.parametrize("first", [WRONG, REFUSED], ids=["wrong-then-right", "failed-then-right"])
@pytest.mark.parametrize("name", sorted(TARBALLS))
def test_fetch_recovers(tmp_path, name, first):
    ran = run_download(tmp_path, name, [first, RIGHT])
    assert ran.rc == 0, ran.out + ran.err
    assert [call["found"] for call in ran.calls] == [False, False]
    assert ran.left == sorted([ran.archive, ran.folder, f"{ran.folder}/right"])
    for call in ran.calls:
        assert call["args"][-1] == ran.url
        assert call["args"][call["args"].index("--proto") + 1] == "=https"


# Each plan below has a fourth entry that would succeed, so a fourth try would show as exit 0.


@needs_job_tools
@pytest.mark.parametrize("name", sorted(TARBALLS))
def test_fetch_stops_after_three_tries(tmp_path, name):
    ran = run_download(tmp_path, name, [WRONG, WRONG, WRONG, RIGHT])
    assert ran.rc == 1, ran.out + ran.err
    assert [call["found"] for call in ran.calls] == [False, False, False]
    assert ran.left == [ran.archive]


@needs_job_tools
@pytest.mark.parametrize("name", sorted(TARBALLS))
def test_fetch_reports_no_file(tmp_path, name):
    ran = run_download(tmp_path, name, [WRONG, WRONG, CUT_OFF, RIGHT])
    assert (ran.rc, len(ran.calls)) == (1, 3), ran.out + ran.err
    assert "fetch: the last try left no file" in ran.out.splitlines()
    assert "bytes of type" not in ran.out
    assert ran.left == []


@needs_job_tools
@pytest.mark.parametrize("planted, mime", [
    (PAGE, "text/html"),
    # `file` without --mime-type prints this header name in its description.
    (b"\x1f\x8b\x08\x08\0\0\0\0\0\x03##[error]planted\0" + gzip.compress(b"x", mtime=0)[10:], "application/gzip"),
], ids=["html", "gzip-name"])
@pytest.mark.parametrize("name", sorted(TARBALLS))
def test_fetch_reports_the_last_file(tmp_path, name, planted, mime):
    ran = run_download(tmp_path, name, [WRONG, WRONG, PLANTED, RIGHT], planted)
    assert (ran.rc, len(ran.calls)) == (1, 3), ran.out + ran.err
    lines = ran.out.splitlines()
    report = f"fetch: the last try left {len(planted)} bytes of type {mime}; the first {SHOWN}, in hex:"
    assert report in lines
    shown = lines[lines.index(report) + 1:]
    assert all(HEX_LINE_RE.fullmatch(line) for line in shown), shown
    assert bytes.fromhex("".join(shown)) == planted[:SHOWN]
    # Nothing downloaded may reach the log as a workflow command.
    assert "##[" not in ran.out + ran.err
    assert not [line for line in (ran.out + ran.err).splitlines() if line.lstrip().startswith("::")]

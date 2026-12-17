"""No hard-coded paths in the code, and the package imports only the stdlib (#7).

The scan reads every file under the code roots, comments and docstrings
included, and fails on an absolute path of any operating system or a user
home folder. docs/, tests/ and samples/ are not scanned: docs, fictional
fixtures and refusal tests may hold such forms. Every test source is held to
the same forms by test_every_test_source_holds_no_path_form, so fixtures
build them at run time.
"""

import ast
import shutil
import sys
from pathlib import Path

import pytest

# One predicate with #42's sample check and the commit check (#44).
from commit_check import (
    EXEMPT_PATH,
    PATH_FORMS,
    entry_is_live,
    is_exempt,
    line_hits,
    parse_exemptions,
    path_form_hits,
)
from test_samples import (
    PATH_FORM_CONTROLS,
    ROOT,
    decode_bytes,
    git,
    git_work_tree,
    needs_git,
)

CODE_ROOTS = ("gantry", "commands", "tools", ".claude-plugin")  # a new code root is added here
# The issue names these four; a root dropped from CODE_ROOTS keeps its planted
# controls (below), which then go red.
ISSUE_ROOTS = ("gantry", "commands", "tools", ".claude-plugin")
PLANT_ROOTS = tuple(dict.fromkeys(ISSUE_ROOTS + CODE_ROOTS))
# The allow-list is the commit check's exemption list (#44), read from the work tree.
ALLOW_PARSED = parse_exemptions((ROOT / EXEMPT_PATH).read_bytes().decode("utf-8"))
ALLOW = ALLOW_PARSED[0]


def test_issue_roots_are_code_roots():
    # Deduplicating ISSUE_ROOTS into CODE_ROOTS would disarm the planted controls.
    assert set(ISSUE_ROOTS) <= set(CODE_ROOTS)

FLOOR = {
    "gantry/__init__.py",
    "gantry/__main__.py",
    "gantry/cli.py",
    "gantry/config.py",
    "gantry/sites.py",
    "commands/build.md",
    "tools/gantry-build.sh",
    "tools/commit_check.py",
    "tools/commit_check_exempt.txt",
    ".claude-plugin/plugin.json",
    ".claude-plugin/marketplace.json",
}


def code_files(root, hermetic=False):
    """POSIX relative paths of every file under the code roots."""
    root = Path(root)
    roots = [r for r in CODE_ROOTS if (root / r).is_dir()]
    if not roots:
        return []
    if git_work_tree(root):
        result = git(
            root, "ls-files", "-z", "--cached", "--others", "--exclude-standard",
            "--", *[r + "/" for r in roots], hermetic=hermetic,
        )
        assert result.returncode == 0, decode_bytes(result.stderr)
        return sorted(p for p in decode_bytes(result.stdout).split("\0") if p)
    return sorted(
        p.relative_to(root).as_posix()
        for r in roots
        for p in (root / r).rglob("*")
        if p.is_file() and "__pycache__" not in p.relative_to(root).parts
    )


def _line_scan(root, hermetic):
    """(relpath, form, line, start, end) per hit; the exemption list is read, not scanned."""
    for rel in code_files(root, hermetic=hermetic):
        if rel == EXEMPT_PATH:
            continue
        text = (Path(root) / rel).read_bytes().decode("latin-1")
        lines = text.split("\n")
        for lineno, form, start, end in line_hits(text):
            yield rel, form, lines[lineno - 1], start, end


def raw_scan(root, hermetic=False):
    return [(rel, form, line[start:end]) for rel, form, line, start, end in _line_scan(root, hermetic)]


def scan(root, hermetic=False):
    return [
        (rel, form, line[start:end])
        for rel, form, line, start, end in _line_scan(root, hermetic)
        if not is_exempt(rel, line, start, end, ALLOW)
    ]


# --- the tree ------------------------------------------------------------------


@pytest.mark.verifies("gantry:SR-3")
def test_tree_has_no_hard_coded_paths():
    assert scan(ROOT) == []
    files = set(code_files(ROOT))
    assert FLOOR <= files, sorted(FLOOR - files)


# --- positive and negative controls ---------------------------------------------

CONTROLS = PATH_FORM_CONTROLS + [
    ("posix_home", "/" + "home" + "/" + "someone" + "/"),
    ("posix_home", "/" + "Users" + "/" + "someone" + "/"),
]


def test_controls_cover_every_form():
    assert {form for form, _ in CONTROLS} == set(PATH_FORMS)


def bare_tree(tmp_path):
    tree = tmp_path / "tree"
    for r in PLANT_ROOTS:
        (tree / r).mkdir(parents=True)
    assert not git_work_tree(tree)
    return tree


# One tree for all the plant cases: git_work_tree is cached per root, so a
# fresh tree per case would spawn git each time.
@pytest.fixture(scope="module")
def shared_tree(tmp_path_factory):
    return bare_tree(tmp_path_factory.mktemp("plants"))


@pytest.fixture
def plant(shared_tree):
    """Write planted.txt under one code root of the shared tree; remove it after."""
    planted = []

    def write(code_root, text):
        path = shared_tree / code_root / "planted.txt"
        path.write_bytes(text.encode("utf-8") + b"\n")
        planted.append(path)
        return shared_tree

    yield write
    for path in planted:
        path.unlink()


@pytest.mark.parametrize("shape", ["alone", "quoted"])
@pytest.mark.parametrize("code_root", PLANT_ROOTS)
@pytest.mark.parametrize("form,sample", CONTROLS)
def test_planted_form_flagged(plant, form, sample, code_root, shape):
    text = sample if shape == "alone" else 'path = "' + sample + '"'
    tree = plant(code_root, text)
    hits = scan(tree)
    assert (code_root + "/planted.txt", form) in {(rel, f) for rel, f, _ in hits}, hits


@pytest.mark.parametrize("code_root", PLANT_ROOTS)
@pytest.mark.parametrize("text", ["https://x", "a:b", "/gantry:build"])
def test_negative_controls_pass(plant, text, code_root):
    tree = plant(code_root, text)
    assert code_root + "/planted.txt" in code_files(tree)
    assert scan(tree) == []


PLANT = ("~" + "/x\n").encode("ascii")


def test_non_git_pycache_rule_is_whole_part(tmp_path):
    tree = bare_tree(tmp_path)
    (tree / "gantry" / "__pycache__").mkdir()
    (tree / "gantry" / "__pycache__" / "x.pyc").write_bytes(PLANT)
    (tree / "gantry" / "__pycache__x.py").write_bytes(PLANT)
    files = code_files(tree)
    assert "gantry/__pycache__/x.pyc" not in files
    assert "gantry/__pycache__x.py" in files
    assert [rel for rel, _, _ in scan(tree)] == ["gantry/__pycache__x.py"]


@needs_git
def test_git_enumeration_scans_untracked_skips_ignored(tmp_path):
    tree = tmp_path / "gittree"
    (tree / "gantry" / "__pycache__").mkdir(parents=True)
    shutil.copyfile(ROOT / ".gitignore", tree / ".gitignore")
    result = git(tree, "init", "-q", hermetic=True)
    assert result.returncode == 0, decode_bytes(result.stderr)
    assert git_work_tree(tree)
    (tree / "gantry" / "new.py").write_bytes(PLANT)
    (tree / "gantry" / "__pycache__" / "x.pyc").write_bytes(PLANT)
    files = code_files(tree, hermetic=True)
    assert files == ["gantry/new.py"]
    assert [rel for rel, _, _ in scan(tree, hermetic=True)] == ["gantry/new.py"]


def test_allow_list_entries_are_live():
    entries, errors = ALLOW_PARSED
    assert errors == []
    for entry in entries:
        if entry.path.split("/")[0] not in CODE_ROOTS:
            continue
        text = (ROOT / entry.path).read_bytes().decode("latin-1")
        assert entry_is_live(entry, text), f"exemption entry matches nothing: {entry}"


def test_exempt_file_not_scanned(shared_tree):
    # The tool reads the exemption list and does not scan it (rule 3), and so does this scan.
    path = shared_tree / EXEMPT_PATH
    path.write_bytes(("x | absolute-path | " + "~" + "/x | why\n").encode("utf-8"))
    try:
        assert EXEMPT_PATH in code_files(shared_tree)
        assert raw_scan(shared_tree) == []
    finally:
        path.unlink()


# --- stdlib-only imports ----------------------------------------------------------


def package_modules(pkg_dir):
    """(relpath, tree) for every .py file under pkg_dir, paths relative to pkg_dir.

    Shared with tests/test_confine_scan.py (#60): both scans walk the package the same way.
    """
    pkg_dir = Path(pkg_dir)
    return [
        (path.relative_to(pkg_dir).as_posix(), ast.parse(path.read_bytes(), filename=str(path)))
        for path in sorted(pkg_dir.rglob("*.py"))
    ]


def non_stdlib_imports(pkg_dir):
    """(relpath, module) for each absolute import outside the stdlib and gantry."""
    found = []
    for rel, tree in package_modules(pkg_dir):
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names = [node.module]
            else:
                continue
            for name in names:
                top = name.split(".")[0]
                if top not in sys.stdlib_module_names and top != "gantry":
                    found.append((rel, name))
    return found


@pytest.mark.verifies("gantry:BRule-4")
def test_gantry_imports_stdlib_only(tmp_path):
    pkg = ROOT / "gantry"
    assert len(list(pkg.rglob("*.py"))) >= 5
    assert non_stdlib_imports(pkg) == []

    planted = tmp_path / "gantry"
    planted.mkdir()
    (planted / "x.py").write_bytes(
        b"import yaml\n"
        b"from requests import get\n"
        b"import tomllib\n"
        b"from . import config\n"
        b"from gantry.config import Key\n"
    )
    assert non_stdlib_imports(planted) == [("x.py", "yaml"), ("x.py", "requests")]


# tools/check_schedulers.py drives the page-script harness from tests/ (#9).
# tools/demo_build.py runs tools/sample_history.py's main in process (#45), and tools/sample_portfolio.py's,
# with its folder guard and #31's pin reader and toolchain text, for the sample portfolio step (#12).
# tools/check_demo.py reuses the page checkers and the sample roles from tests/ (#45).
# tools/sample_portfolio.py runs devagent's aggregator through #31's bash helpers (#83).
# tools/update_expected_leaves.py makes the sample document with tools/sample_portfolio.py (#83).
# tools/week_plan_trees.py runs devagent's aggregator through tools/sample_portfolio.py (#206).
ALLOWED_TOOL_IMPORTS = {
    ("check_schedulers.py", "page_script.harness"),
    ("demo_build.py", "sample_history"),
    ("demo_build.py", "sample_portfolio"),
    ("demo_build.py", "devagent_record_fixtures"),
    ("check_demo.py", "page_safety"),
    ("check_demo.py", "sample_roles"),
    ("pages_artifact.py", "page_safety"),
    ("print_fixture_pages.py", "sample_portfolio"),
    ("sample_portfolio.py", "devagent_record_fixtures"),
    ("update_expected_leaves.py", "sample_portfolio"),
    ("update_path_records.py", "test_path_records"),
    ("week_plan_trees.py", "sample_portfolio"),
}


def test_tools_import_stdlib_only():
    # tools/commit_check.py runs in CI and in hooks with no install step (#44).
    assert (ROOT / "tools" / "commit_check.py").is_file()
    assert set(non_stdlib_imports(ROOT / "tools")) == ALLOWED_TOOL_IMPORTS


# --- test-source hygiene ------------------------------------------------------------


def test_every_test_source_holds_no_path_form():
    sources = sorted((ROOT / "tests").glob("*.py")) + sorted((ROOT / "tests" / "helpers").glob("*.py"))
    assert len(sources) >= 6
    assert ROOT / "tests" / "helpers" / "refresh_repo.py" in sources  # #35's helper folder
    offenders = {
        p.relative_to(ROOT / "tests").as_posix(): hits
        for p in sources
        if (hits := path_form_hits(p.read_bytes().decode("utf-8")))
    }
    assert offenders == {}


# --- one WBS.md reader (#12) --------------------------------------------------------------


def test_no_stopgap_remains():
    """Gantry's own WBS.md parser and every test and tool that stood on it are gone (#12): devagent's
    portfolio JSON is the one reading. The names are built here, so this file is not a hit."""
    import subprocess

    for rel in ("gantry/" + "wbs_" + "stopgap.py", "tests/test_" + "wbs_" + "stopgap.py",
                "tests/test_" + "stopgap_guard.py", "tests/fixtures/expected_leaves/known_" + "differences.json"):
        assert not (ROOT / rel).exists(), rel
    pattern = "|".join(("wbs_" + "stopgap", "parse_" + "wbs", "read_" + "wbs", "known_" + "differences"))
    ran = subprocess.run(["git", "-C", str(ROOT), "grep", "-nE", pattern, "--", "gantry", "tools", "tests"],
                         capture_output=True)
    assert ran.returncode == 1, ran.stdout.decode("utf-8", "replace")

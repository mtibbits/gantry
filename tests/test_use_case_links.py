"""No test outside the workflow-test module links a use case (#245).

The marks are read from a child `pytest --collect-only` over the whole suite:
this session's own items may be a part of it (`-k`, one file), and a mark inside
a string, as in tests/test_verification.py's made-up suite, is not a mark. No
test body runs. A `[verifies: ...]` group that ends a test's name links it too
(docs/verification.md), so the names are read as well.
"""

import json
import re
import subprocess
import sys

from test_parallel_build import child_environment
from test_samples import ROOT

WORKFLOWS = "tests/test_use_case_workflows.py"
COLLECT_TIMEOUT = 300  # seconds; a limit for a hung child, never a measure
PLUGIN = '''
import json
import os
from pathlib import Path

def pytest_collection_finish(session):
    rows = [[item.nodeid, [str(a) for m in item.iter_markers(name="verifies") for a in m.args]]
            for item in session.items]
    Path(os.environ["GANTRY_MARKS_OUT"]).write_text(json.dumps(rows), encoding="utf-8")
'''


def collected(root, tmp_path):
    """[node id, the IDs its verifies marks name] for every test pytest collects in root."""
    out = tmp_path / "marks.json"
    folder = tmp_path / "plugin"
    folder.mkdir()
    (folder / "list_verifies.py").write_text(PLUGIN, encoding="utf-8")
    env = child_environment(PYTHONPATH=str(folder), GANTRY_MARKS_OUT=str(out))
    ran = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider",
                          "-p", "list_verifies"], cwd=root, env=env, stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=COLLECT_TIMEOUT)
    assert ran.returncode == 0, ran.stdout.decode("utf-8", "replace")[-2000:]
    return json.loads(out.read_text(encoding="utf-8"))


def use_case_links(rows):
    return [node for node, ids in rows
            if any("UC-" in i for i in ids) or re.search(r"\[verifies:[^\]]*UC-[^\]]*\]$", node)]


def outside(rows):
    return sorted(node for node in use_case_links(rows) if node.split("::")[0] != WORKFLOWS)


def test_only_workflow_tests_name_a_use_case(tmp_path):
    rows = collected(ROOT, tmp_path)
    on_disk = {f"tests/{p.name}" for p in (ROOT / "tests").glob("test_*.py")}
    assert {node.split("::")[0] for node, _ in rows} == on_disk  # a thinned collection cannot pass
    assert len(use_case_links(rows)) >= 3  # UC-6, UC-8 and UC-11
    assert outside(rows) == []


PLANTED = '''
import pytest
pytestmark = pytest.mark.verifies("a:FR-1")
TEXT = '@pytest.mark.verifies("a:UC-1")'

def test_plain(): pass

@pytest.mark.verifies("a:FR-2", "a:UC-2")
def test_marked(): pass

@pytest.mark.verifies("a:UC-3")
class TestGroup:
    def test_in_class(self): pass

@pytest.mark.parametrize("n", [1, pytest.param(2, marks=pytest.mark.verifies("a:UC-4"))])
def test_param(n): pass

@pytest.mark.parametrize("n", [1, 2], ids=["verifies: a:FR-3", "verifies: a:FR-3, a:UC-6"])
def test_named(n): pass
'''


def test_planted_links_are_found(tmp_path):
    root = tmp_path / "made-up"
    (root / "tests").mkdir(parents=True)
    (root / "pytest.ini").write_text("[pytest]\ntestpaths = tests\nmarkers =\n    verifies: x\n")
    (root / "tests/test_planted.py").write_text(PLANTED)
    (root / "tests/test_module.py").write_text(
        'import pytest\npytestmark = pytest.mark.verifies("a:UC-5")\ndef test_a(): pass\n')
    (root / WORKFLOWS).write_text('import pytest\n@pytest.mark.verifies("a:UC-1")\ndef test_walk(): pass\n')
    rows = collected(root, tmp_path)
    assert len(rows) == 9
    assert outside(rows) == ["tests/test_module.py::test_a", "tests/test_planted.py::TestGroup::test_in_class",
                             "tests/test_planted.py::test_marked",
                             "tests/test_planted.py::test_named[verifies: a:FR-3, a:UC-6]",
                             "tests/test_planted.py::test_param[2]"]
    assert f"{WORKFLOWS}::test_walk" in use_case_links(rows)

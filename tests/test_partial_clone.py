"""A history read in a partial clone fetches nothing (#146, BRule-3).

Gantry's git runs with GIT_NO_LAZY_FETCH=1 (wbs_history.git_env), so a version
whose blob a `--filter=blob:none` clone does not hold reads `no data: git
failed: ...` instead of being fetched from the promisor remote. The clone's
missing-object set and object count are taken before and after the read; the
control drops the variable and must see an object fetched, so the zero is
measurable. The README's oldest supported git (2.45) is the first that honours
the variable; .github/workflows/git-floor.yml runs this file at that version.
"""

import subprocess

import pytest

from gantry import wbs_history
from helpers_history import commit, git, make_repo
from test_samples import decode_bytes
from test_samples import git_env as sample_git_env
from test_wbs_history import answer, wbs

pytestmark = [pytest.mark.verifies("gantry:BRule-3"), pytest.mark.usefixtures("git_ready")]


def _source(tmp_path):
    """Four WBS.md versions, the newest before AS_OF; the repository serves filtered fetches."""
    repo = make_repo(tmp_path / "source")
    commit(repo, "WBS.md", wbs(), "2025-10-01")
    commit(repo, "WBS.md", wbs("x"), "2025-11-01")
    commit(repo, "WBS.md", wbs("x", note=" edited"), "2025-12-01")
    commit(repo, "WBS.md", wbs("x", note=" again"), "2026-01-10")
    git(repo, "config", "uploadpack.allowFilter", "true")
    git(repo, "config", "uploadpack.allowAnySHA1InWant", "true")
    return repo


def _partial_clone(source, dst):
    git(dst.parent, "clone", "-q", "--filter=blob:none", source.resolve().as_uri(), str(dst))
    return dst


def _counting_git(repo, *args):
    """git in `repo` that cannot fetch: counting must not change what it counts."""
    env = {**sample_git_env(hermetic=True), "GIT_NO_LAZY_FETCH": "1"}
    result = subprocess.run(["git", "-C", str(repo), *args], env=env, check=True, capture_output=True)
    return decode_bytes(result.stdout)


def _missing(repo):
    """The ids of the objects the clone lacks."""
    out = _counting_git(repo, "rev-list", "--objects", "--all", "--missing=print")
    return {line[1:].strip() for line in out.splitlines() if line.startswith("?")}


def _objects(repo):
    """The objects the clone holds: loose plus packed."""
    fields = dict(line.split(": ", 1) for line in _counting_git(repo, "count-objects", "-v").splitlines())
    return int(fields["count"]) + int(fields["in-pack"])


def _old_blobs(source):
    """The WBS.md blobs of every commit but HEAD."""
    return {git(source, "rev-parse", f"HEAD~{n}:WBS.md").strip() for n in (1, 2, 3)}


def _setup(tmp_path):
    source = _source(tmp_path)
    return source, _partial_clone(source, tmp_path / "clone")


def test_partial_clone_is_partial(tmp_path):
    source, clone = _setup(tmp_path)
    assert _missing(clone) == _old_blobs(source)
    assert git(source, "rev-parse", "HEAD:WBS.md").strip() not in _missing(clone)


def test_history_read_in_partial_clone_fetches_nothing(tmp_path):
    _, clone = _setup(tmp_path)
    before = (_missing(clone), _objects(clone))
    got = answer(tmp_path / "inst", clone)
    # First, so removing GIT_NO_LAZY_FETCH fails here: nothing was fetched.
    assert (_missing(clone), _objects(clone)) == before
    assert got.no_data is not None and got.no_data.git, got
    assert got.no_data.text.startswith("no data: git failed: "), got.no_data
    # HEAD's version is present; its parent's is the first missing read.
    assert got.commits_read == 1


def test_control_without_no_lazy_fetch_fetches(tmp_path, monkeypatch):
    _, clone = _setup(tmp_path)
    before_missing, before_count = _missing(clone), _objects(clone)
    real = wbs_history.git_env

    def lazy_env(ceiling, environ=None):
        env = real(ceiling, environ)
        env.pop("GIT_NO_LAZY_FETCH", None)
        return env

    monkeypatch.setattr(wbs_history, "git_env", lazy_env)
    got = answer(tmp_path / "inst", clone)
    assert (got.no_data, got.commits_read) == (None, 2)
    assert _objects(clone) > before_count
    assert _missing(clone) < before_missing

"""Fixtures shared by the test modules, and the hooks of a parallel run (#240)."""

import functools

import pytest

import helpers_parallel as par
from page_script.gate import require_node


def pytest_addoption(parser):
    parser.addoption(par.OPTION, default=None, metavar="DIR",
                     help="the folder a parallel run's workers share for build-once claims and the build "
                          "record (#240); a new or empty folder; default: a new temporary folder, removed at the end")


# verifies hooks: copied from the first python fence under "## pytest" in docs/verification.md; edit them together.
# pytest_configure holds one more line, its last: the parallel run's check of the shared folder (#240).
def pytest_configure(config):
    config.addinivalue_line("markers", "verifies(*ids): the requirement IDs this test verifies")
    par.refuse_used_folder(config)


def pytest_collection_modifyitems(items):
    for item in items:
        ids = [str(arg) for mark in item.iter_markers(name="verifies") for arg in mark.args]
        if ids:
            item.user_properties.append(("verifies", " ".join(ids)))


@pytest.hookimpl(optionalhook=True)
def pytest_configure_node(node):
    """pytest-xdist's hook, on the controller, once per worker it starts: hand the worker the
    run's shared folder. Optional, so the conftest loads without xdist."""
    node.workerinput[par.KEY] = str(par.run_folder(node.config))


def pytest_unconfigure(config):
    par.remove_run_folder(config)


@pytest.fixture
def node():
    """Skip the test without Node and jsdom, or fail it under CI."""
    require_node()


@pytest.fixture
def git_ready():
    """Skip the test without git, or fail it under CI (#28)."""
    from helpers_history import require_git

    require_git()


@pytest.fixture(scope="session")
def built_sample_history(request):
    """Rebuild the real, ignored samples/history/out once per session (#28).

    Only the real checkout has the gantry repository above the samples, so
    the sample legs run there. The workers of one parallel (pytest-xdist) run
    build it once: the first that needs it, behind a claim in the run's shared
    folder, and the rest wait for it (#240, tests/helpers_parallel.py). Still
    one pytest session per checkout at a time."""
    from helpers_history import require_git, run_sample_history
    from test_samples import SAMPLES

    name, config = "built_sample_history", request.config
    require_git()  # every worker for itself: a skip here is never another worker's failure

    def build():
        par.record(config, "attempt", name, par.HISTORY_OUT)
        code, head, err = run_sample_history()
        assert code == 0, err
        par.record(config, "built", name, par.HISTORY_OUT, "head=" + head.strip())
        return par.HISTORY_OUT

    par.build_once(config, name, build)
    par.record(config, "read", name, par.HISTORY_OUT, lambda: par.fingerprint_history(SAMPLES / "history" / "out"))


@pytest.fixture(scope="session")
def sample_document(tmp_path_factory):
    """devagent's portfolio JSON over a samples copy, made once per session by
    the pinned aggregator (#83): (the document's path, the samples copy).

    Skips without a devagent checkout, or fails under CI (tests/helpers_devagent.py)."""
    from helpers_portfolio import build_sample_document

    return build_sample_document(tmp_path_factory.mktemp("sample_portfolio"))


@pytest.fixture(scope="session")
def real_sample_document(request):
    """The committed sample document (tests/fixtures/portfolio/samples.json) written to the real
    samples tree's devagent/out/portfolio/portfolio.json, where #12's build will read it (#195);
    once per session, over what a developer's aggregator run left there. Only after require_git
    (skip locally, fail under CI) and sp.guard_out (git ignores devagent/out and tracks nothing
    in it; a Refused fails); an archive copy of the tree, with no git work tree, skips.
    The workers of one parallel run write it once, as built_sample_history says (#240)."""
    import sample_portfolio as sp
    from helpers_config import install_sample_document
    from helpers_history import require_git
    from test_samples import ROOT, SAMPLES, git_work_tree

    name, config = "real_sample_document", request.config
    require_git()  # the checks come first, in every worker: each skips or fails for itself
    if not git_work_tree(ROOT):
        pytest.skip("the gantry root is not a git work tree")
    sp.guard_out(SAMPLES)
    document = SAMPLES.joinpath("devagent", "out", *sp.DOCUMENT)
    fingerprint = functools.partial(par.fingerprint_file, document)

    def build():
        par.record(config, "attempt", name, par.DOCUMENT)
        assert install_sample_document(SAMPLES) == document
        par.record(config, "built", name, par.DOCUMENT, fingerprint)
        return par.DOCUMENT

    par.build_once(config, name, build)
    par.record(config, "read", name, par.DOCUMENT, fingerprint)
    return document


@pytest.fixture(autouse=True)
def _no_devagent_fetch(monkeypatch):
    """No test fetches devagent (#12): an in-process demo step that would clone fails the test.

    tests/test_demo_build.py's `fetches` fixture replaces the clone with a local fake; a
    child demo run always has GANTRY_DEVAGENT_DIR set (tests/helpers_demo.py run_child)."""
    import demo_build

    real = demo_build._git

    def guarded(root, *args):
        if args[:1] == ("clone",):
            pytest.fail("a test would fetch devagent; set GANTRY_DEVAGENT_DIR or use the fetches fixture",
                        pytrace=False)
        return real(root, *args)

    monkeypatch.setattr(demo_build, "_git", guarded)

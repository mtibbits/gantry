"""Fixtures shared by the test modules, and the hooks of a parallel run (#240)."""

import pytest

import helpers_parallel as par
from page_script.gate import require_node


def pytest_addoption(parser):
    parser.addoption(par.OPTION, default=None, metavar="DIR",
                     help="the folder a parallel run's workers share for build-once claims and the build "
                          "record (#240); a new or empty folder; default: a new temporary folder, removed at the end")


def pytest_configure(config):
    par.refuse_used_folder(config)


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
    the sample legs run there; one pytest session per checkout at a time.
    On an xdist worker the build and the read-back each leave a record (#240)."""
    from helpers_history import require_git, run_sample_history
    from test_samples import SAMPLES

    name, config = "built_sample_history", request.config
    require_git()
    par.record(config, "attempt", name, par.HISTORY_OUT)
    code, head, err = run_sample_history()
    assert code == 0, err
    par.record(config, "built", name, par.HISTORY_OUT, "head=" + head.strip())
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
    On an xdist worker the build and the read-back each leave a record (#240)."""
    import sample_portfolio as sp
    from helpers_config import install_sample_document
    from helpers_history import require_git
    from test_samples import ROOT, SAMPLES, git_work_tree

    name, config = "real_sample_document", request.config
    require_git()
    if not git_work_tree(ROOT):
        pytest.skip("the gantry root is not a git work tree")
    sp.guard_out(SAMPLES)
    par.record(config, "attempt", name, par.DOCUMENT)
    document = install_sample_document(SAMPLES)
    par.record(config, "built", name, par.DOCUMENT, lambda: par.fingerprint_file(document))
    par.record(config, "read", name, par.DOCUMENT, lambda: par.fingerprint_file(document))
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

"""A pushed fire reaches the daily page, end to end (#330): git, devagent's aggregator, `gantry refresh`,
`gantry serve` and the open page's own reload. On the real clock, since the refresh's build reads it, so no
test here pins an age.
"""

import http.client
from datetime import datetime

import helpers_devagent as hd
import helpers_daily as h
import pytest
from helpers.refresh_repo import make_refresh_repo
from page_safety import assert_page_safe
from page_script.harness import open_page, open_url
from test_daily_page import words
from test_refresh import git_hermetic, live  # noqa: F401  # git_hermetic: a fixture
from test_serve import Deadline, _child, free_port
from test_worksite_page import find, tree

from gantry import cli
from gantry.config import load_config
from gantry.views import daily as view

STUCK = """Step:        9 implement
Reason:      The relief boat has no crew.
Last good:   step 8 branch
Created:     2026-11-19 09:30
"""
FIRES = {
    "fires_list": ["no site", "the pump is leaking"],
    "p0_leaf": ["lighthouse", 'Render <b>this</b> & "that" as text', "P0 leaf"],
    "stuck": ["lighthouse", "Train the relief keeper", "step 9 implement: The relief boat has no crew.",
              "as seen by this build machine"],
}
CONFIRMED = ("none", "nothing on fire", "", [])


def run_refresh(repo, capsys):
    code = cli.main(["refresh", "--config", str(repo.config)])
    assert code == 0, capsys.readouterr().err


def served(repo, deadline):
    """(the `gantry serve` child, its port): the port can be taken before the child binds it, so three tries."""
    config = repo.config.read_bytes()
    for attempt in range(3):
        port = free_port()
        repo.config.write_bytes(config + f'\n[serve]\naddress = "127.0.0.1"\nport = {port}\n'.encode("ascii"))
        child, first = _child(repo.config, deadline)
        if first == f"serving on 127.0.0.1 port {port}\n".encode("ascii"):
            return child, port
        child.kill()
        _, err = child.communicate(timeout=deadline.left())
        assert b"cannot listen" in err and attempt < 2, (first, err)


def ask(port, method, deadline):
    link = http.client.HTTPConnection("127.0.0.1", port, timeout=deadline.left())
    try:
        link.request(method, "/daily.html")
        reply = link.getresponse()
        return reply.status, reply.read().decode("utf-8")
    finally:
        link.close()


def built_at(text):
    return datetime.fromisoformat(assert_page_safe(text, [])["built_at"])


def rows_of(text):
    """{a fire's kinds: the words of its parts}, from the page's text, without what the real date decides:
    its age, and the question that an old one brings."""
    t = tree(text)
    return {t.elements[row]["attrs"]["data-kind"]: [
        words(t, i) for i in find(t, None, ["part"], within=row)
        if "age" not in t.elements[i]["classes"] and words(t, i) != view.STILL_A_FIRE]
        for row in find(t, "li", ["fire"])}


@pytest.mark.verifies("gantry:QA-2", "gantry:FR-10")
def test_a_pushed_fire_reaches_an_open_page(node, git_hermetic, tmp_path, capsys):  # noqa: F811
    repo = make_refresh_repo(tmp_path, aggregator=hd.require_devagent(), fires=True)
    deadline = Deadline(240)
    run_refresh(repo, capsys)
    child, port = served(repo, deadline)
    try:
        status, before = ask(port, "GET", deadline)
        assert status == 200 and rows_of(before) == {}
        with open_url(f"http://127.0.0.1:{port}/daily.html", clock=built_at(before)) as page:
            assert h.seen(page) == CONFIRMED
            assert ask(port, "HEAD", deadline) == (200, "")
            page.set_status(200)  # the harness answers the page's own HEAD itself

            wbs = repo.wbs(repo.work).read_bytes().decode("utf-8")
            assert wbs.count("{issue: Issue-4}") == 1
            repo.push({
                "lighthouse/WBS.md": wbs.replace("{issue: Issue-4}", "{issue: Issue-4, priority: P0}"),
                "lighthouse/Issue-9/STUCK": STUCK,
                "fires.md": "- [ ] 2026-11-19 the pump is leaking\n",
            })
            run_refresh(repo, capsys)
            status, after = ask(port, "GET", deadline)
            assert status == 200 and rows_of(after) == FIRES

            page.advance(14 * 60)
            assert h.seen(page) == CONFIRMED and page.query("li.fire") == []
            page.advance(60)
            assert page.reloads() == 1 and h.seen(page) == ("fires", "3 fires", "", [])
            shown = page.query("#fires > li.fire")
            assert {one.attrs["data-kind"] for one in shown} == set(FIRES) and len(shown) == 3
            assert all(part in one.text for one in shown for part in FIRES[one.attrs["data-kind"]])
    finally:
        if child.poll() is None:
            child.kill()
        child.communicate(timeout=30)


@pytest.mark.verifies("gantry:QA-3")
def test_a_pull_without_the_aggregator(node, git_hermetic, tmp_path, capsys):  # noqa: F811
    """The pull brought a WBS.md that devagent's data does not know yet: the open page keeps saying so."""
    repo = make_refresh_repo(tmp_path, fires=True)
    repo.push_title("Keep the lamp log", "Keep the lamp journal")
    run_refresh(repo, capsys)
    path = live(load_config(repo.config))[1] / "daily.html"
    reason = "lighthouse: WBS.md is newer than devagent's data"
    with open_page(path, clock=built_at(path.read_bytes().decode("utf-8"))) as page:
        for then in (lambda: page.advance(10 * 60), lambda: h.show_again(page), lambda: None):
            state, headline, banner, reasons = h.seen(page)
            assert (state, headline, banner) == ("cannot-confirm", f"cannot confirm: {reason}", "")
            assert reasons == [reason] and "nothing on fire" not in page.query("main")[0].text
            then()

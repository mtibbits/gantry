"""The script of a lane board that `gantry serve` sends (#290): gantry/static/live.js, in jsdom on a controlled clock.

Every page is served on loopback: on a file's address the script does nothing. A test that expects no request has a
control, in which the same page asks.
"""

import json
from contextlib import contextmanager

import helpers_lanes as h
import pytest
from page_safety import HOSTILE
from page_script.harness import PageScriptError, Request, open_page, open_url
from test_lanes_script import two_lanes
from test_page_harness_time import served  # noqa: F401 (a fixture)
from test_worksite_page import write

from gantry.views import lanes as view

pytestmark = [pytest.mark.usefixtures("node"), pytest.mark.verifies("gantry:FR-41")]

NAME, SCRIPT = "lanes.html", '<script id="gantry-live">'
EVERY, GIVEN_UP, TEN_MINUTES = 30, 120, 600

# Buttons that work the page as a reader would, and #state, which shows the history entry's state as the page's own
# script finds it.
PLANTED = """
  const add = (id, work) => {
    const button = document.createElement("button");
    button.id = id;
    button.addEventListener("click", work);
    document.body.append(button);
  };
  add("select", () => getSelection().selectAllChildren(document.querySelector("main")));
  add("clear", () => getSelection().removeAllRanges());
  add("scroll", () => { document.querySelector(".frame").scrollLeft = 40; });
  add("show", () => { state.textContent = JSON.stringify(history.state); });
  const state = document.createElement("p");
  state.id = "state";
  state.textContent = JSON.stringify(history.state);
  document.body.append(state);
"""
DETAILS = "".join(f'<details id="{name}"{opened}><summary id="s-{name}">{name}</summary>x</details>'
                  for name, opened in (("one", ""), ("two", ""), ("three", " open")))


def live_page(kind=view.DRAWN, *, value=None, stub="", details="", text="Live data read then."):
    page = view.with_live_line(view.render_lanes(value or two_lanes()), kind, text)
    assert page.count(SCRIPT) == page.count("</main>") == 1
    return page.replace("</main>", details + "</main>").replace(SCRIPT, f"<script>{{{PLANTED}{stub}}}</script>{SCRIPT}")


@contextmanager
def opened(served, page):  # noqa: F811
    write(served.folder, page, name=NAME)
    with open_url(served.url(NAME), clock=h.NOW) as live:
        yield live


def asked(page):
    return len(page.requests())


def scroll(page):
    """How far the board is scrolled sideways, by the state that the page saves when a disclosure is opened."""
    page.click("#s-two")
    return shown_state(page)["left"]


def shown_state(page):
    page.click("#show")
    return json.loads(page.query("#state")[0].text)


# --- when it asks, and what an answer does ----------------------------------------------------


@pytest.mark.parametrize("status", [200, 204])
@pytest.mark.parametrize("kind", view.LIVE_KINDS)
def test_a_2xx_reloads(served, status, kind):  # noqa: F811
    with opened(served, live_page(kind)) as page:
        page.set_status(status)
        page.advance(EVERY - 1)
        assert asked(page) == page.reloads() == 0
        page.advance(1)
        assert page.requests() == [Request("HEAD", served.url(NAME), "no-store", "fetch")] and page.reloads() == 1
        write(served.folder, live_page(kind, text="Newer."), name=NAME)
        for n in range(2, 6):
            page.advance(EVERY)
            assert asked(page) == page.reloads() == n and page.query("#live")[0].text == "Newer."


@pytest.mark.parametrize("status", [503, 404, 302, None])
def test_other_answers_change_nothing(served, status):  # noqa: F811
    with opened(served, live_page()) as page:
        before = page.query("#live")[0].text
        write(served.folder, live_page(text="Newer."), name=NAME)
        page.set_status(status)
        for n in range(1, 5):
            page.advance(EVERY)
            assert (asked(page), page.reloads(), page.query("#live")[0].text) == (n, 0, before)
        page.set_status(200)
        page.advance(EVERY)
        assert (asked(page), page.reloads(), page.query("#live")[0].text) == (5, 1, "Newer.")


def test_a_hidden_page_waits(served):  # noqa: F811
    with opened(served, live_page()) as page:
        page.set_status(503)
        page.set_visible(False)
        page.advance(TEN_MINUTES)
        assert asked(page) == 0
        page.set_visible(True)
        assert asked(page) == 1
        page.advance(EVERY - 1)
        assert asked(page) == 1
        # Shown again too early, it waits for its time.
        page.set_visible(False)
        page.set_visible(True)
        assert asked(page) == 1
        page.advance(1)
        assert asked(page) == 2


ON_ANSWER = """
  const real = window.fetch;
  window.fetch = (...given) => real(...given).then((answer) => { %s; return answer; });
"""


def test_a_page_hidden_before_the_answer_does_not_reload(served):  # noqa: F811
    hide = 'Object.defineProperty(document, "hidden", { configurable: true, value: true })'
    for stub, reloads in ((ON_ANSWER % hide, 0), (ON_ANSWER % "", 1)):
        with opened(served, live_page(stub=stub)) as page:
            page.set_status(200)
            page.advance(EVERY)
            assert (asked(page), page.reloads()) == (1, reloads)


def test_selected_text_waits(served):  # noqa: F811
    with opened(served, live_page()) as page:
        page.set_status(200)
        page.click("#select")
        page.advance(TEN_MINUTES)
        assert asked(page) == page.reloads() == 0
        page.click("#clear")
        page.advance(EVERY)
        assert asked(page) == page.reloads() == 1


def test_text_selected_before_the_answer_waits(served):  # noqa: F811
    with opened(served, live_page(stub=ON_ANSWER % 'document.getElementById("select").click()')) as page:
        page.set_status(200)
        page.advance(EVERY)
        assert (asked(page), page.reloads()) == (1, 0)


def test_one_question_at_a_time(served):  # noqa: F811
    """A question that nobody answers is not asked again beside itself. After two minutes it is given up."""
    silent = """window.fetch = (_, options) => {
      asked.textContent += "x";
      options.signal.addEventListener("abort", () => { asked.textContent += "-"; });
      return new Promise(() => {});
    };"""
    asks = "const asked = document.createElement('p'); asked.id = 'asked'; document.body.append(asked);"
    with opened(served, live_page(stub=asks + silent)) as page:
        page.advance(EVERY)
        page.set_visible(False)
        page.advance(GIVEN_UP / 2)
        page.set_visible(True)
        page.advance(GIVEN_UP / 2 - 1)
        assert page.query("#asked")[0].text == "x"
        page.advance(1)
        assert page.query("#asked")[0].text == "x-x"
        page.advance(TEN_MINUTES)
        assert page.query("#asked")[0].text == "x" + "-x" * 6


def test_a_hidden_page_gives_up_too(served):  # noqa: F811
    """And asks again only when it is seen."""
    hangs = """const real = window.fetch; let first = true;
    window.fetch = (where, options) => {
      if (!first) return real(where, options);
      first = false;
      return new Promise((_, no) => { options.signal.addEventListener("abort", () => no(new Error("given up"))); });
    };"""
    with opened(served, live_page(stub=hangs)) as page:
        page.set_status(200)
        page.advance(EVERY)
        page.set_visible(False)
        page.advance(TEN_MINUTES)
        assert (asked(page), page.reloads()) == (0, 0)
        page.set_visible(True)
        page.advance(0)
        assert (asked(page), page.reloads()) == (1, 1)


def test_a_built_page_does_not_ask(served, tmp_path):  # noqa: F811
    built = view.render_lanes(two_lanes())
    whole = live_page()
    without_line = whole.replace(' id="live"', "")
    assert without_line != whole
    for page_text, asks in ((built, 0), (without_line, 0), (whole, TEN_MINUTES // EVERY)):
        with opened(served, page_text) as page:
            page.set_status(503)
            page.advance(TEN_MINUTES)
            assert asked(page) == asks
    # A saved page: the same text at a file's address.
    with open_page(write(tmp_path, whole), clock=h.NOW) as page:
        page.advance(TEN_MINUTES)
        assert asked(page) == 0


# --- what a reload keeps ----------------------------------------------------------------------


def is_open(page):
    return [name for name in ("one", "two", "three") if page.query(f"#{name}[open]")]


def test_a_reload_keeps_open_disclosures_and_the_sideways_scroll(served):  # noqa: F811
    with opened(served, live_page(details=DETAILS)) as page:
        assert page.query("#state")[0].text == "null" and is_open(page) == ["three"]
        page.set_status(200)
        for name in ("two", "three"):
            page.click(f"#s-{name}")
        page.click("#scroll")
        page.advance(EVERY)
        assert page.reloads() == 1 and is_open(page) == ["two"]
        assert json.loads(page.query("#state")[0].text) == {"open": ["two"], "left": 40}
        assert scroll(page) == 40 and is_open(page) == []
        page.advance(EVERY)
        assert page.reloads() == 2 and is_open(page) == []


def test_a_toggle_is_saved_at_once(served):  # noqa: F811
    """So a reload that the reader asks for keeps it too."""
    with opened(served, live_page(details=DETAILS)) as page:
        page.click("#s-one")
        assert shown_state(page) == {"open": ["one", "three"], "left": 0} and asked(page) == 0


def test_the_state_is_saved_before_the_reload(served):  # noqa: F811
    """The harness reloads at the end of the step, so the end state would not show the order: a save that fails
    must come before the reload is asked for."""
    with opened(served, live_page(stub='history.replaceState = () => { throw new Error("no"); };')) as page:
        page.set_status(200)
        with pytest.raises(PageScriptError, match="no"):
            page.advance(EVERY)
        assert page.reloads() == 0


def test_a_board_with_no_lane_reloads(served):  # noqa: F811
    value = {**two_lanes(), "lanes": []}
    assert 'class="frame"' not in view.render_lanes(value)
    with opened(served, live_page(value=value)) as page:
        page.set_status(200)
        page.advance(EVERY)
        assert page.reloads() == 1 and json.loads(page.query("#state")[0].text) == {"open": [], "left": 0}
        page.advance(EVERY)
        assert page.reloads() == 2


STRANGE = [None, 7, "one", [], ["one"], {}, {"open": ["one"]}, {"left": 40}, {"open": "one", "left": 40},
           {"open": ["one"], "left": "40"}, {"open": None, "left": 0}]


@pytest.mark.parametrize("state", STRANGE, ids=repr)
def test_a_strange_state_is_ignored(served, state):  # noqa: F811
    stub = f'if (history.state === null) history.replaceState({json.dumps(state)}, "");'
    with opened(served, live_page(stub=stub, details=DETAILS)) as page:
        assert is_open(page) == ["three"] and scroll(page) == 0


def test_a_state_with_ids_that_are_not_there(served):  # noqa: F811
    state = {"open": ["gone", 7, None, *HOSTILE, "one"], "left": 12}
    stub = f'history.replaceState({json.dumps(state).replace("<", chr(92) + "u003c")}, "");'
    with opened(served, live_page(stub=stub, details=DETAILS)) as page:
        assert is_open(page) == ["one"] and scroll(page) == 12

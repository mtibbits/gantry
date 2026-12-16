"""The results reader's memory bound: per file and per build (#241).

Each results file charges three counters as it is read (tests, characters,
IDs) against its own limits and against what is left of the build's budget;
a file past either is results_unreadable and charges nothing. The limits are
lowered here through explicit Limits, so each test reads a few small files.
"""

import inspect

import pytest

from gantry import verification as v

FILE = (10, 400, 20)  # tests, characters, IDs: a file's limits in these tests
RUN = (1000, 100_000, 1000)


def budget(file=FILE, run=RUN):
    return v.Budget(run=v.Limits(*run), file=v.Limits(*file))


def write(tmp_path, name, text):
    path = tmp_path / name
    path.write_bytes(text.encode("utf-8") if isinstance(text, str) else text)
    return path


def read(tmp_path, paths, given, *, site="s", first=1):
    from gantry.roots import directory_roots

    files = tuple(v.ResultsFile(f"site.{site}.verification[{n}]", p) for n, p in enumerate(paths, first))
    return v.read_results(directory_roots([tmp_path]), files, site, budget=given)


def suite(*cases):
    return "<testsuite>" + "".join(cases) + "</testsuite>"


def case(name, *, values=(), file=None, classname=""):
    attrs = f' classname="{classname}" name="{name}"' + ("" if file is None else f' file="{file}"')
    if not values:
        return f"<testcase{attrs}/>"
    props = "".join(f'<property name="verifies" value="{value}"/>' for value in values)
    return f"<testcase{attrs}><properties>{props}</properties></testcase>"


def ids(first, n):
    return " ".join(f"a:FR-{first + k}" for k in range(n))


# shape -> (the file, the unit that refuses it): each past one per-file limit, in the issue's shapes
OVER_FILE_ROWS = {
    "1-many-tests": (suite(*(case(f"t{n}") for n in range(15))), "tests"),
    "3-long-names": (suite(*(case(f"{n}" + "x" * 150) for n in range(5))), "characters"),
    "4-many-ids": (suite(*(case(f"t{n}", values=(ids(10 * n + 1, 8),)) for n in range(6))), "IDs"),
    "5-long-file": (suite(*(case("t", file=f"{n}" + "f" * 150) for n in range(5))), "characters"),
    "6-one-test-many-reports": (suite(*(case("n" * 30, values=(f"b{k:03d}",)) for k in range(10))), "characters"),
    "8-long-values": (suite(case("t", values=tuple(f"{k}" + "v" * 150 for k in range(4)))), "characters"),
}


@pytest.mark.verifies("gantry:FR-30")
@pytest.mark.parametrize("row", list(OVER_FILE_ROWS))
def test_a_file_past_a_per_file_limit_is_refused(tmp_path, monkeypatch, row):
    """AC per file: the message names the limit and its unit, the file keeps nothing, and the
    reader read no start tag after the one whose charge passed the limit."""
    text, unit = OVER_FILE_ROWS[row]
    seen, at_refusal = [], []
    real_start, real_end = v._Parse.start, v._Parse.end

    def watched(real):
        def handler(self, *args):
            try:
                return real(self, *args)
            except v._Refused:
                at_refusal.append(len(seen))
                raise
        return handler

    def start(self, name, attrs):
        seen.append(name)
        return real_start(self, name, attrs)

    monkeypatch.setattr(v._Parse, "start", watched(start))
    monkeypatch.setattr(v._Parse, "end", watched(real_end))
    given = budget()
    got = read(tmp_path, [write(tmp_path, "r.xml", text)], given)
    limit = dict(zip(v.UNITS, FILE))[unit]
    assert got.report == (v.ResultsEntry("s", "site.s.verification[1]", "results_unreadable",
                                         v.OVER_FILE.format(limit=limit, unit=unit)),)
    assert got.runs[0].read is False and got.cases == ()
    assert at_refusal == [len(seen)], (at_refusal, len(seen))
    assert len(seen) < text.count("<") - text.count("</")  # start tags in the file: some never read
    assert given.spent == v.Limits(0, 0, 0)


AT_LIMIT_ROWS = {
    # unit -> (a file exactly at the limit, the same file one unit past it)
    "tests": (suite(*(case(f"t{n}") for n in range(10))), suite(*(case(f"t{n}") for n in range(11)))),
    "characters": (suite(case("x" * 400)), suite(case("x" * 401))),
    "IDs": (suite(case("t", values=(ids(1, 20),))), suite(case("t", values=(ids(1, 21),)))),
}


@pytest.mark.verifies("gantry:FR-30")
@pytest.mark.parametrize("unit", list(AT_LIMIT_ROWS))
def test_a_file_at_each_limit_is_read(tmp_path, unit):
    at, past = AT_LIMIT_ROWS[unit]
    got = read(tmp_path, [write(tmp_path, "at.xml", at)], budget())
    assert got.runs[0].read is True and got.report == ()
    assert getattr(budget_after(tmp_path, at), unit.lower()) == dict(zip(v.UNITS, FILE))[unit]
    got = read(tmp_path, [write(tmp_path, "past.xml", past)], budget())
    assert [e.message for e in got.report] == [v.OVER_FILE.format(limit=dict(zip(v.UNITS, FILE))[unit], unit=unit)]


def budget_after(tmp_path, text):
    given = budget()
    read(tmp_path, [write(tmp_path, "spent.xml", text)], given)
    return given.spent


def floor_file(first, n):
    """n tests, each charging 60 characters (its name as written, link suffix included) and one ID."""
    cases = []
    for k in range(n):
        suffix = f"[verifies: a:FR-{first + k}]"
        cases.append(case(f"t{first + k}".ljust(60 - len(suffix), "x") + suffix))
    return suite(*cases)


@pytest.mark.verifies("gantry:FR-30")
def test_the_floor_is_read_whole(tmp_path):
    """AC floor, scaled to a hundredth: 500 tests charging 60 characters and one ID each are
    read in one file, and 1,500 in one build."""
    hundredth = budget(file=tuple(n // 100 for n in v.FILE_LIMITS), run=tuple(n // 100 for n in v.RUN_LIMITS))
    paths = [write(tmp_path, f"f{n}.xml", floor_file(1000 * (n + 1), 500)) for n in range(3)]
    got = read(tmp_path, paths, hundredth)
    assert [run.read for run in got.runs] == [True, True, True]
    assert len(got.cases) == 1500 and all(len(c.ids) == 1 for c in got.cases)
    assert hundredth.spent == v.Limits(1500, 1500 * 60, 1500)


def test_shipped_limits():
    assert v.FILE_LIMITS == v.Limits(100_000, 4_000_000, 100_000)
    assert v.RUN_LIMITS == v.Limits(400_000, 12_000_000, 400_000)
    assert v.Limits._fields == ("tests", "characters", "ids") and v.UNITS == ("tests", "characters", "IDs")
    floor_file_charge, floor_run_charge = v.Limits(50_000, 50_000 * 60, 50_000), v.Limits(150_000, 150_000 * 60, 150_000)
    assert all(c <= limit for c, limit in zip(floor_file_charge, v.FILE_LIMITS))
    assert all(c <= limit for c, limit in zip(floor_run_charge, v.RUN_LIMITS))
    assert v.OVER_FILE == "the results file holds more than {limit} {unit}; it is not read"
    assert v.OVER_RUN == ("the results file does not fit in what is left of the build's budget of {limit} {unit} "
                          "({label} charged the most); it is not read")


# unit -> (file A, file B, file C) under a build of RUN_ROW: A fits, B passes what is left, C fits
RUN_ROW = (15, 600, 30)
BUILD_ROWS = {
    "tests": (suite(*(case(f"a{n}") for n in range(8))), suite(*(case(f"b{n}") for n in range(8))),
              suite(*(case(f"c{n}") for n in range(7)))),
    "characters": (suite(case("a" * 300)), suite(case("b" * 301)), suite(case("c" * 300))),
    "IDs": (suite(case("a", values=(ids(1, 15),))), suite(case("b", values=(ids(100, 16),))),
            suite(case("c", values=(ids(200, 15),)))),
}


def charges(tmp_path, text):
    return budget_after(tmp_path, text)


@pytest.mark.verifies("gantry:FR-30")
@pytest.mark.parametrize("unit", list(BUILD_ROWS))
def test_a_build_budget_refuses_only_the_file_that_overspends(tmp_path, unit):
    """AC per run: A is read, B is refused naming A, C still fits; B charges nothing."""
    texts = BUILD_ROWS[unit]
    given = budget(run=RUN_ROW)
    got = read(tmp_path, [write(tmp_path, f"{n}.xml", t) for n, t in enumerate(texts)], given)
    assert [run.read for run in got.runs] == [True, False, True]
    limit = dict(zip(v.UNITS, RUN_ROW))[unit]
    assert [e.message for e in got.report if e.kind == "results_unreadable"] == [
        v.OVER_RUN.format(limit=limit, unit=unit, label="site.s.verification[1]")]
    a, c = charges(tmp_path, texts[0]), charges(tmp_path, texts[2])
    assert given.spent == v.Limits(*(x + y for x, y in zip(a, c)))


@pytest.mark.verifies("gantry:FR-30")
@pytest.mark.parametrize("sizes, named", [((5, 8, 8), "site.y.verification[1]"), ((6, 6, 9), "site.x.verification[1]")],
                         ids=["larger", "tie"])
def test_the_largest_charger_is_named(tmp_path, sizes, named):
    """The file that charged the most on the counter that ran out, of any earlier read_results
    call in the build; on a tie, the earlier."""
    x, y, z = (suite(*(case(f"{tag}{n}") for n in range(size))) for tag, size in zip("xyz", sizes))
    given = budget(run=(20, 100_000, 1000))
    first = read(tmp_path, [write(tmp_path, "x.xml", x)], given, site="x")
    second = read(tmp_path, [write(tmp_path, "y.xml", y), write(tmp_path, "z.xml", z)], given, site="y")
    assert [run.read for run in first.runs + second.runs] == [True, True, False]
    assert [e.message for e in second.report] == [v.OVER_RUN.format(limit=20, unit="tests", label=named)]


def _refused_missing(tmp_path, monkeypatch):
    return tmp_path / "absent.xml"


def _refused_not_utf8(tmp_path, monkeypatch):
    return write(tmp_path, "r.xml", b"<testsuite>" + b'<testcase name="t"/>' * 3 + b"\xff</testsuite>")


def _refused_malformed(tmp_path, monkeypatch):
    return write(tmp_path, "r.xml", suite(*(case(f"t{n}") for n in range(5))) + "<")


def _refused_dtd(tmp_path, monkeypatch):
    return write(tmp_path, "r.xml", '<!DOCTYPE t><testsuite><testcase name="t"/></testsuite>')


def _refused_memory(tmp_path, monkeypatch):
    def boom(*args, **kwargs):
        raise MemoryError

    monkeypatch.setattr(v, "_finish", boom)
    return write(tmp_path, "r.xml", suite(*(case(f"t{n}", values=("a:FR-1",)) for n in range(5))))


@pytest.mark.verifies("gantry:FR-30")
@pytest.mark.parametrize("make", [_refused_missing, _refused_not_utf8, _refused_malformed, _refused_dtd,
                                  _refused_memory], ids=["missing", "not_utf8", "malformed", "dtd", "memory"])
def test_a_refused_file_charges_nothing(tmp_path, monkeypatch, make):
    """AC: a file refused for any reason charges nothing, though its tests before the fault
    were charged to its own meter as they were read."""
    given = budget()
    earlier = read(tmp_path, [write(tmp_path, "ok.xml", suite(case("ok", values=("a:FR-9",))))], given, site="o")
    assert earlier.runs[0].read is True
    spent = given.spent
    assert spent == v.Limits(1, 2 + len("a:FR-9"), 1)
    got = read(tmp_path, [make(tmp_path, monkeypatch)], given)
    assert got.runs[0].read is False
    assert given.spent == spent


def test_budget_is_required(tmp_path):
    from gantry.roots import directory_roots

    with pytest.raises(TypeError):
        v.read_results(directory_roots([tmp_path]), (), "s")
    parameter = inspect.signature(v.read_results).parameters["budget"]
    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
    assert parameter.default is inspect.Parameter.empty


def test_a_build_limit_below_its_file_limit_is_refused():
    with pytest.raises(ValueError):
        v.Budget(run=v.Limits(9, 400, 20), file=v.Limits(10, 400, 20))
    v.Budget(run=v.Limits(10, 400, 20), file=v.Limits(10, 400, 20))  # equal is allowed


def test_the_limits_are_read_when_a_budget_is_made(monkeypatch):
    monkeypatch.setattr(v, "FILE_LIMITS", v.Limits(1, 2, 3))
    monkeypatch.setattr(v, "RUN_LIMITS", v.Limits(4, 5, 6))
    made = v.Budget()
    assert (made.file, made.run) == (v.Limits(1, 2, 3), v.Limits(4, 5, 6))


B_XML = suite(*(case(f"b{n}", values=("b:FR-1",)) for n in range(10))).encode()


def both_builds(tmp_path, monkeypatch):
    """The Verification the full build and the `--site b` build each decide, over sites a and b,
    each with a `verification` key: a's file is read first, then b's."""
    from gantry import build
    from helpers_config import add_site_key, run_main
    from test_build import spy_on
    from test_verification_state import two_sites

    path = two_sites(tmp_path)
    add_site_key(path, "b", 'verification = "b.xml"\n')
    (tmp_path / "b.xml").write_bytes(B_XML)
    calls = spy_on(monkeypatch, build, "build_verification")
    assert run_main("--config", str(path))[0] == 0
    assert run_main("--config", str(path), "--site", "b")[0] == 0
    (_, full), (_, site) = calls  # each build decided: the step did not fail
    return full, site


@pytest.mark.verifies("gantry:FR-30")
def test_both_builds_refuse_the_same_file(tmp_path, monkeypatch):
    """AC per run: both builds read every keyed site's files under one budget, in the site
    list's order, so a `--site` build refuses the file the full build refuses."""
    monkeypatch.setattr(v, "FILE_LIMITS", v.Limits(10, 100_000, 1000))
    monkeypatch.setattr(v, "RUN_LIMITS", v.Limits(10, 100_000, 1000))
    full, site = both_builds(tmp_path / "low", monkeypatch)
    assert full.unread == site.unread
    assert [(e.site, e.file, e.message) for e in full.unread] == [
        ("b", "site.b.verification",
         v.OVER_RUN.format(limit=10, unit="tests", label="site.a.verification"))]
    assert full.files["site.a.verification"].run.read is True


def test_both_builds_read_every_file_at_the_shipped_limits(tmp_path, monkeypatch):
    full, site = both_builds(tmp_path, monkeypatch)
    assert full.unread == site.unread == ()
    assert [facts.run.read for facts in full.files.values()] == [True, True]


@pytest.mark.verifies("gantry:FR-30")
def test_doc_states_the_limits():
    from helpers_docs import markdown_text, section
    from test_samples import ROOT

    refusals = section(markdown_text(ROOT / "docs" / "verification.md"), "## Refusals")
    assert refusals is not None
    for value in ("100,000", "4,000,000", "400,000", "12,000,000"):
        assert value in refusals, value
    assert refusals.count("| 100,000 |") == 2 and refusals.count("| 400,000 |") == 2  # tests and IDs
    for phrase in ("charged the most", "charges nothing", "a later, smaller file can still fit",
                   "sites in the site list's order, then each site's", "split a large results file",
                   v.OVER_FILE.format(limit=100000, unit="tests")):
        assert " ".join(phrase.split()) in " ".join(refusals.split()), phrase

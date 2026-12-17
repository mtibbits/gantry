"""The results reader's memory: the measurement script's shapes, built small (#241).

tests/measure_results_memory.py measures every named hostile shape at full
size; docs/verification.md (## Memory) records a run. The suite builds each
shape a hundredth of its size, so the script cannot rot unseen.
"""

from xml.parsers.expat import ParserCreate

import pytest

SCALE = 100
EXTRAS = {"names16", "nested-names", "attr-tag", "names-and-tag", "limits-and-tag", "shared-open", "bad-pieces", "repeat-pieces", "wide-held", "spread", "own"}


def well_formed(data):
    parser = ParserCreate("UTF-8")
    parser.Parse(data, True)  # raises ExpatError if not
    return True


@pytest.mark.verifies("gantry:FR-30")
def test_every_shape_builds_at_scale(tmp_path, monkeypatch):
    """Every named shape (1 to 8) and every extra row but `own` builds at 1/100 size, as
    well-formed XML but for the rows left open on purpose, and the reader, under the
    limits and the name cap at 1/100, reads or refuses each as it does at full size."""
    import measure_results_memory as m

    from gantry import verification as v

    monkeypatch.setattr(v, "MAX_NAME_CHARS", v.MAX_NAME_CHARS // SCALE)

    assert set(m.SHAPES) == {str(n) for n in range(1, 9)} | EXTRAS
    built = 0
    for key, build in m.SHAPES.items():
        if key == "own":
            continue
        rows = list(build(SCALE))
        assert rows, key
        for row in rows:
            assert row.shape == key
            # these rows are left unclosed on purpose: expat holds every open tag until the end
            if key not in ("nested-names", "attr-tag", "names-and-tag", "limits-and-tag", "shared-open"):
                assert all(well_formed(data) for data in row.files), (key, row.size)
            paths = m.write_files(row.files, tmp_path, f"{key}-{row.size}")
            got = m.results_outcome(m.read(paths, tmp_path, SCALE))
            assert got == row.expected, (key, row.size, got)
            built += 1
    assert built >= 16  # two sizes of shapes 1 to 6 and 8, two forms of 3 and 8, and the run rows


MIB = 1024 * 1024
TARGETS = (
    "Each results file peaks at most 512 MiB.",
    "A build holds at most 256 MiB of results.",
    "A build peaks at most 768 MiB: what it holds, plus one file's peak.",
)


@pytest.mark.verifies("gantry:FR-30")
def test_held_bytes_per_unit_stay_within_the_measured_figures(tmp_path):
    """Held bytes per test, per character and per ID, from three scaled reads, are each
    above zero and at most 1.25 times the figures the script measured (#241). Runs on
    every CI leg: a Python or platform that holds more reds here first."""
    import tracemalloc

    import measure_results_memory as m

    assert m.PER_UNIT is not None
    assert not tracemalloc.is_tracing()
    try:
        got = m.per_unit(tmp_path)
    finally:
        if tracemalloc.is_tracing():
            tracemalloc.stop()
    for unit, figure, measured in zip(("test", "character", "ID"), got, m.PER_UNIT):
        assert 0 < figure <= 1.25 * measured, (unit, figure, measured)


def held_bound(limits, per_unit):
    """An estimate of what a build within `limits` holds, by the measured figures; the
    tables in docs/verification.md are the evidence for the target. The per-test
    figure was read with names of PER_UNIT_NAME characters and PER_UNIT_IDS[0] IDs a
    test, so those are taken out of it once: the characters and IDs counters charge
    them, and a sum that kept them would count them twice."""
    import measure_results_memory as m

    per_test, per_char, per_id = per_unit
    own = per_test - m.PER_UNIT_NAME * per_char - m.PER_UNIT_IDS[0] * per_id
    assert own > 0, own
    return limits.tests * own + limits.characters * per_char + limits.ids * per_id


@pytest.mark.verifies("gantry:FR-30")
def test_the_build_limits_fit_the_held_target():
    """The build limits, each times its measured held bytes, sum to at most 256 MiB."""
    import measure_results_memory as m

    from gantry import verification as v

    assert m.PER_UNIT is not None
    assert held_bound(v.RUN_LIMITS, m.PER_UNIT) <= 256 * MIB


def test_doc_records_the_measured_figures():
    import measure_results_memory as m
    from helpers_docs import markdown_text, section
    from test_samples import ROOT

    text = section(markdown_text(ROOT / "docs" / "verification.md"), "## Memory")
    assert text is not None
    per_test, per_char, per_id = m.PER_UNIT
    for line in (f"held bytes per test: {per_test:.1f}", f"held bytes per character: {per_char:.2f}",
                 f"held bytes per ID: {per_id:.1f}", *TARGETS):
        assert line in text, line


@pytest.mark.parametrize("scale", [SCALE, 10])
def test_every_full_row_fits_the_size_limit(scale):
    """A full-size row is at most the reader's file size limit, so the reader parses it:
    one just over is refused from its size and measures nothing (#241 final review)."""
    import measure_results_memory as m

    for key, build in m.SHAPES.items():
        if key == "own":
            continue
        for row in build(scale):
            if row.size.startswith("full") and key not in ("7", "spread"):
                assert sum(map(len, row.files)) <= m.FULL_BYTES // scale, (key, row.size)

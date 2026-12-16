"""The results reader's memory: the measurement script's shapes, built small (#241).

tests/measure_results_memory.py measures every named hostile shape at full
size; docs/verification.md (## Memory) records a run. The suite builds each
shape a hundredth of its size, so the script cannot rot unseen.
"""

from xml.parsers.expat import ParserCreate

import pytest

SCALE = 100
EXTRAS = {"names16", "bad-pieces", "spread", "own"}
REFUSALS = {"tests", "characters", "IDs", "long-tag", "memory", "deep", "names", "dtd", "no-root", "not-xml",
            "refused"}


def well_formed(data):
    parser = ParserCreate("UTF-8")
    parser.Parse(data, True)  # raises ExpatError if not
    return True


@pytest.mark.verifies("gantry:FR-30")
def test_every_shape_builds_at_scale(tmp_path):
    """Every named shape (1 to 8) and every extra row but `own` builds at 1/100 size as
    well-formed XML, and the reader reads or refuses each without raising."""
    import measure_results_memory as m

    assert set(m.SHAPES) == {str(n) for n in range(1, 9)} | EXTRAS
    built = 0
    for key, build in m.SHAPES.items():
        if key == "own":
            continue
        rows = list(build(SCALE))
        assert rows, key
        for row in rows:
            assert row.shape == key
            assert all(well_formed(data) for data in row.files), (key, row.size)
            paths = m.write_files(row.files, tmp_path, f"{key}-{row.size}")
            got = m.results_outcome(m.read(paths, tmp_path))
            assert set(got.split("/")) <= {"read"} | REFUSALS, (key, row.size, got)
            built += 1
    assert built >= 16  # two sizes of shapes 1 to 6 and 8, two forms of 3 and 8, and the run rows

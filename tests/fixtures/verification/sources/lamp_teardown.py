"""A made-up pytest module, recorded for tests/fixtures/verification/pytest_teardown.xml (#71).

Not named test_*.py, so Gantry's own suite never collects it. To record:
copy it to test_lamp_teardown.py in a scratch folder beside a conftest.py
holding the pytest snippet of docs/verification.md, then run pytest there
with --junitxml (README.md beside this file).
"""

import pytest


@pytest.fixture
def lamp():
    yield "dark"
    raise RuntimeError("the lamp did not cool")


@pytest.mark.verifies("lighthouse:FR-2")
def test_lamp_turns(lamp):
    assert lamp == "lit"

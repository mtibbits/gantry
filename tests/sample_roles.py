"""Role constants for gantry's fictional sample sites.

Each constant names a project in samples/devagent/config.toml by the role it
plays in tests and the demo; samples/README.md has the role table. Import
roles from here and never hard-code a site name.

Import contract: there is no conftest.py and no package. pytest's default
`prepend` import mode puts tests/ on sys.path, so `from sample_roles import
...` resolves inside the test run. Non-pytest consumers insert <root>/tests
into sys.path themselves.
"""

BUSY = "harbor"
OWN_UNIT = "orchard"
UNESTIMATED = "quarry"
SMALL = "lighthouse"
HOSTILE_SITE = SMALL
NO_WBS = "bakery"
UNREADABLE = "marsh"
# The sample WBS.md history (#28): samples/history/plan.toml.
HISTORY_RECENT = BUSY  # a glyph change inside the four-week window
HISTORY_STALE = OWN_UNIT  # a last glyph change older than the window
HISTORY_YOUNG = SMALL  # history that begins inside the window, no change since
HISTORY_LESS = UNESTIMATED  # a WBS.md and no `history` key
# The sample test results (#71): docs/verification.md.
RESULTS_READ = SMALL  # two results files, every outcome, a property link and a name-suffix link
RESULTS_NOT_READ = OWN_UNIT  # a `verification` file that does not exist
# The measured attention ratio (#40): docs/week-plan.md, Measured attention.
MEASURED_SITE = OWN_UNIT  # six used issues, measured at a median of 0.375
FEWER_SITE = BUSY  # four used issues, fewer than the five a ratio needs
READABLE = frozenset({BUSY, OWN_UNIT, UNESTIMATED, SMALL})
NOT_BUILT = frozenset({NO_WBS, UNREADABLE})
HOSTILE_TITLE = 'Render <b>this</b> & "that" as text'
# The two not-built sample sites' reasons as every not-built line shows them (#12): the portfolio
# JSON's status words, then devagent's status_reason (tests/fixtures/portfolio/samples.json).
NO_WBS_REASON = "no WBS.md: the devdoc dir has no WBS.md"
UNREADABLE_REASON = "WBS.md unreadable: WBS.md could not be read: UnicodeDecodeError: invalid continuation byte at byte 88"

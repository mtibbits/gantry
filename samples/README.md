# Sample worksites

These are fictional inputs for Gantry's tests and demo. Every name in them
is made up: the sites, the owner `sample_owner`, the issues and their
titles. The words devagent and gantry appear only as the names of the two
public tools (in prose, in the `samples/devagent/` folder name and in
`gantry.sample.toml`, which #7 adds).

## Layout

- `devagent/config.toml`: a fictional devagent config. It has a
  `[defaults]` table, a `[capacity]` table and one `[project.<site>]`
  table per site, each with an `issue_source` subtable. Every path in it is
  relative to the file's own folder, so `devdoc_dir = "../harbor"` means
  `samples/harbor/`, and no path leads outside `samples/`.
- The `[capacity]` table of `devagent/config.toml` is devagent's capacity
  declaration (#39), which `gantry build` plans the demo week from
  ([the rules](../docs/week-plan.md)). Its figures are made up, and chosen
  so the demo's blocks are the ones `portfolio.md` alone gives:
  `operator_hours_per_week = 18` is the sum of the portfolio file's
  weekdays after its reserved block (4 + 4 + 2 + 4 + 3 + 1), so no day is
  scaled; `lane_hours_per_week = 36` over those six working days is the 6
  hours a lane has in a day when nothing is declared; and `max_lanes = 2`
  is the file's `agent_lanes`. It sets no `operator_hours_per_agent_hour`,
  and no project has a capacity table, so no site is paused. The token keys
  give a weekly budget of 500000000 (the smaller of `tokens_per_week` and
  60000000 a window over 10 windows), which the week view shows and nothing
  schedules. So the demo's week view differs from one with nothing declared
  in two lines: where its capacity comes from, and the token budget.
- `devagent/out/`: devagent's portfolio JSON over these samples
  (`portfolio/portfolio.json`) and the devagent home it is written from.
  `tools/sample_portfolio.py` writes it with a devagent checkout (the demo
  build runs it); it is git-ignored and never committed, and
  `gantry.sample.toml`'s `portfolio_json` names it: the build reads every
  sample site from it (#12). The home also holds `actuals.json`, the
  tool's copy of `actuals/actuals.json` (below) stamped with the run's
  time, which devagent reads to fill the sample issues' actuals (#25);
  with `--without-actuals` the tool leaves it out, and devagent writes the
  document of a home with no actuals. The tool refuses a samples folder
  that has no readable `actuals/actuals.json`, so a run that names another
  folder with `--samples`, one with no `actuals/`, needs `--without-actuals`.
  After a test session `devagent/out/` may hold the committed
  sample document instead (`tests/fixtures/portfolio/samples.json`, which
  the tests that build the real samples write there), so a build by hand
  after a test run reads that copy, not a fresh aggregator run.
- `actuals/actuals.json`: a fictional devagent actuals file (#25), in the
  form `/devagent:actuals` writes (`actuals_version` 1.0, all eight
  top-level keys, keys sorted). Its sessions come from two made-up hosts,
  `gannet` and `tern`; every path-like value is a relative placeholder
  (`sample-archive`, `sample-harbor`, `Issue-6/checklist.md:38`) and every
  tracker address is on `tracker.example`. Its dates are set against
  `as_of` 2026-01-20: the four-week effort window starts 2025-12-24 and the
  six months of attention run 2025-08 to 2026-01; the eight weeks of the
  weekly rows run from 2025-12-01 to 2026-01-20, and only harbor's
  `Issue-5` finished in them. Per site: harbor's
  finished `Issue-3`, `4`, `10` and `5` have sessions and closed in 2025-09,
  2025-10 (two) and 2026-01, the last inside the window; its finished
  `Issue-11` has rows and no session, and closed before the window; its
  in-progress `Issue-6` was worked in the window, on both hosts. orchard's
  finished `Issue-1`, `2` and `3` closed in 2025-08, 2025-09 and 2025-10;
  its finished `Issue-7`, `8` and `9` (#40) closed in 2025-06 and 2025-07
  (two), before the six months and the window, so they are in no effort or
  attention figure and only measure its attention ratio; its in-progress
  `Issue-4` was worked in the window. quarry's `Issue-4` and
  `Issue-5` have sessions and only an `opened` row each, so no row says
  when they were worked. lighthouse has one object, `Issue-9`, worked in
  the window. Every issue worked in the window has sessions, so the demo's
  effort share is complete. No event history is null, and each issue's
  rows are in the milestones report's order (a date-only row sorts as
  00:00 UTC, so a `closed` row lists before that day's timed rows).
  Nothing in Gantry reads this file: `tools/sample_portfolio.py` copies it
  into the sample devagent home with `generated_at` set to the run's time
  (devagent takes no actuals file more than seven days older than its
  document), and the build reads what devagent copied into the portfolio
  JSON. The file's own `generated_at` is a placeholder.
- `lane-plan.toml`: the sample installation's lane plan (#283), in
  [Gantry's format](../docs/lane-plan.md), named by the `lane_plan` key of
  `gantry.sample.toml`. Its seven lanes run on two of the three sample
  machines, one in each state the lane board can show. Two share a name on
  different machines, one works on two sites, three issues are held back, and
  one lane is finished. Each issue is a leaf of its site, so the
  plan has no problem; keep it so when a sample `WBS.md` changes. A build
  draws its lanes on `lanes.html`.
- `live/`: the live snapshots of two made-up machines (#278), in
  [Gantry's format](../docs/live-snapshot.md), named by the
  `[machine.<name>]` tables of `gantry.sample.toml`. Ages count from the
  sample's `as_of`, 2026-01-20 00:00 UTC. `gannet.json` was taken 40 seconds
  before it, so it is current. It holds a session in each state, one session
  and one issue of a site this installation does not have (`ferry`), a
  dependency of an issue it does not list, and one checklist it could not
  read. Its two harbor records are the text of `harbor/Issue-13` and
  `harbor/Issue-6`; change those files and the snapshot together.
  `tern.json` was taken almost two hours before, so it is old. It holds one
  session, at work on `quarry/Issue-8`, whose files no copy has, so its phases
  are not known. The third
  machine, `plover`, names a file that does not exist on purpose. A build
  reads the snapshots for `lanes.html`.
  `health.json` holds what a Prometheus would answer about the three (#287),
  in [Gantry's form](../docs/machine-health.md#the-health-file): cut down from
  real recorded answers (`tests/fixtures/machine_health/`), dated 20 seconds
  before the `as_of`, with the names above. `gannet` is up, with a sensor at 94% of its
  critical value and a full `tmpfs`; `tern` is down, so the issue of its session
  is stranded there; `plover` is strained, with its `C:` disk raised to 97%.
  `lanes.html` shows all three.
- `gantry.sample.toml`: the sample installation config (#7); its paths are
  relative to `samples/` and its pages go to the ignored `samples/out/`.
  Its `[look_back]` table (#300) asks for the look-back pages of the week
  in progress and the four weeks before it, each from Monday at 00:00: the
  weeks from 2026-01-19 back to 2025-12-22. The sample actuals hold no spans
  of work and one finished issue with a session, so these pages show little
  until #302 gives the samples more. Its `[[link]]` table (#293) puts one link
  of the installation's own last in every page's navigation bar. The host is
  reserved (`.example`), so following the link shows only a browser error.
- `<site>/`: one planning folder per site, holding its `WBS.md`.
- `harbor/estimates-2026-01-15-effort-and-model-tiers.md`: harbor's
  estimates file, giving each open harbor leaf with an `issue:` an effort
  bucket and model tiers. Its `hours` column is no longer read (#13): a leaf's
  hours come from its own `est:` in `WBS.md`. Its `#N` cells name `Issue-N` on harbor; GitHub
  auto-links them to this repo's issues, which is harmless for a fixture.
- `harbor/Issue-N/`: devagent issue folders for eight harbor leaves (#31,
  #173), read by `gantry/devagent_records.py`. Each `checklist.md` and `STUCK` is
  a byte copy of the same-numbered fixture that devagent's own scripts
  wrote (`tests/fixtures/devagent_records/written/`, made with
  `tools/devagent_record_fixtures.py --samples samples`), with fixed
  `Created:` values dated 2026-01-12, before `as_of`; the three
  `imPlan.md` files are hand-written. `Issue-6` is at an in-progress step
  with a check-box plan, one task ticked; `Issue-7` has a plan of `Task N`
  headings and `Issue-8` a numbered one; `Issue-12` is parked; `Issue-13`
  has a STUCK marker in `stuck.sh`'s form and `Issue-14` one in
  `checklist-stuck.sh`'s, both on open leaves; `Issue-15` has a checklist
  and no plan yet; `Issue-16` (#173) is stuck at step 15 `review`, with the
  STUCK marker `stuck.sh` writes there, so the build counts one more stuck
  fire. The leaves of `Issue-7`, `8`, `12`, `13` and `14` stay
  `[ ]` in `WBS.md` although their checklists show progress, deliberately:
  devagent sets `~` only when its WBS update runs, and changing them would
  change harbor's history role and its one in-progress leaf.
- `quarry/Issue-N/`: two hand-written devagent issue folders (#32), each a
  `STUCK` marker and a `checklist.md` in the forms devagent's writers use,
  dated before `as_of`. `Issue-20` has a marker in `stuck.sh`'s form and an
  unparked checklist, and no quarry leaf names it, so the build counts it
  under `stuck_no_open_leaf` and it is not a fire. `Issue-9` (the open leaf
  "Calibrate the weighbridge") holds a question for the operator, in
  `hold.sh`'s form (#284), and a parked checklist, and it is a fire: a
  question is held even when its issue is parked. Its checklist is parked by
  hand to show that; `hold.sh` itself leaves the step's row `[?]`.
- Phase row samples (#173), each on a leaf the worksite network draws, so
  a `--site` build draws its row too: `quarry/Issue-5` (implementing, `~`
  at step 9) and `quarry/Issue-3` (checking, next step 13), each a
  devagent-written checklist like harbor's, and `lighthouse/Issue-9`
  (waiting at `mergemr`, `?` at step 20), devagent-written too.
  `lighthouse/Issue-12/checklist.md` is hand-written with a glyph devagent
  never writes (`- [o]  2. draft`), so its row shows unknown. With harbor's
  folders they show a row mid-plan, implementing, checking, waiting,
  stuck, parked and unknown; quarry `Issue-8`, a drawn leaf with no folder,
  shows none. No `WBS.md` glyph changes.
- Warm-up list samples (#33): `quarry/Issue-3/imPlan.md`, a check-box plan
  with the first of three tasks ticked, and `orchard/Issue-4/checklist.md`,
  parked at step 2 `draft`. Both are hand-written, and both leaves are planned
  on the `as_of` date, so the demo's list shows a task with a next step and a
  next task, a parked one, harbor's stuck `Issue-13` and a leaf with no
  `issue:`. orchard's leaf keeps its `[~]` in `WBS.md`: a `[P]` there would
  take it out of the week plan.
- `portfolio.md`: the sample installation's portfolio file (#22), named by
  the sample config's `portfolio_file`. Its business requirements are
  `life:BR-1` to `BR-3`; its settings give the four readable sites four
  roles: harbor serves two BRs, orchard serves one, quarry has a share and
  serves none, and lighthouse has neither but holds the milestone leaf
  (`Issue-5`). It has no `[thresholds]` table, so the defaults apply.
- `fires.md`: the sample installation's fires list (#30), named by the
  sample config's `fires_list` and dated against its `as_of`. It holds an
  open fire at a site, one at no site, one old enough to be flagged "still
  a fire?", one with a time (the day before `as_of`), a resolved and a
  promoted entry, and a note under an entry; no unreadable line (those
  are test fixtures). `gantry fires --config samples/gantry.sample.toml`
  checks it; the full build reads it once and collects its fires (#32,
  `docs/daily-screen.md`).
- `lighthouse/requirements.md`: lighthouse's requirements file (#15). The
  sample config's `[site.lighthouse]` table names it, so lighthouse is in
  the trace; so is orchard (below), and the other sites are not. `UC-3` (#20)
  needs `SR-1`, which `FR-1` refines, so a leaf naming `FR-1` serves
  `UC-3` indirectly. A lighthouse leaf naming `life:BR-1` in its
  `satisfies:` does not change the portfolio's roles: `serves` is a
  site-level allocation, and lighthouse still has neither.
- `orchard/requirements.md`: orchard's requirements file (#71). The sample
  config's `[site.orchard]` table names it, so orchard is the second sample
  site in the trace. It holds one made-up item of each kind and two `FR`s:
  `UC-1` needs `SR-1`, which `FR-1` refines; `FR-2`, `QA-1` and `CON-1`. No
  leaf serves any of them, so every orchard requirement is unserved.
- `lighthouse/results-pytest.xml` and `lighthouse/results-bats.xml`:
  lighthouse's test results (#71), which the `verification` key of
  `[site.lighthouse]` names ([the conventions](../docs/verification.md)).
  Each was recorded, then scrubbed: the first by pytest 9.1.1 with the hooks
  `docs/verification.md` shows, over made-up tests (classname
  `tests.test_lamp_log`, property links); the second by bats 1.14.0
  (classname `lamp.bats`, `[verifies: ...]` name suffixes). The scrub
  replaced each `hostname` with `sample-host`, each `timestamp` with a
  made-up one (`2026-01-19T08:00:00+00:00`, and `2026-01-19T08:05:00` for
  bats, which writes no zone), each `time` with `0`, and each failure's,
  error's and skip's message and text with a made-up line, which also
  removed the paths a real run writes. pytest's file links `FR-1` and
  `UC-1` (passed), `FR-2` (failed), `FR-3` (errored in setup), `QA-1`
  (skipped) and `orchard:FR-1` (failed: a link to another site); bats's
  links `SR-1` (passed) and `FR-3` (skipped). Each file has one passing
  test with no link, and `UC-2`, `UC-3` and `CON-1` have no link on
  purpose. orchard's `verification` names `orchard/results-pytest.xml`,
  which does not exist on purpose: results not written yet, reported as
  `results_unreadable`.
- `history/`: the sample `WBS.md` history (#28). `plan.toml` lists, per
  site, the dates of earlier versions, each kept as `history/<site>/<date>.md`;
  `tools/sample_history.py` commits them, then each site's current
  `WBS.md` at the plan's `last_date`, into the ignored `history/out/`
  repository. The sample config's `history` keys point harbor, orchard and
  lighthouse into it ([the rules](../docs/wbs-history.md)).

## The hostile title

One open leaf on `lighthouse` has a title holding `<`, `>`, `&` and `"`, so
the demo shows record text rendered as text:

`Render <b>this</b> & "that" as text`

## Sites and roles

| Site | Constant(s) | Role | Shapes it carries |
|---|---|---|---|
| harbor | `BUSY` | well estimated, with model tiers; the busy site | two epics, each with an `issue:` id; a `depends_on` naming a leaf under the other epic; an `est:` range on every open `issue:` leaf but `Issue-7` (`?w`), with each `est_src` form (confirmed, derived, none); P1 to P4 each present, and leaves with no priority; at least 8 open, 5 finished (`x`), one in-progress (`~`) and one skipped (`-`) `issue:` leaf; one open leaf with no `issue:` and a time `est:`, for the demo week plan; a cross-site entry naming quarry's open `Issue-3` (#62); `est: ?w` on `Issue-7`, an open leaf with an estimates row, so it is the sample's unestimated `?w` (#13); the estimates file, with a row for every open `issue:` leaf, one epic row and one finished row; `thinking:`/`checking:` keys equal to their rows on `Issue-6` and `Issue-14`, and `thinking:` alone on `Issue-7`, so those three take their tiers from the portfolio JSON and the rest from the estimates file (#14); eight devagent issue folders (`Issue-N/`): an in-progress checklist, check-box, heading and numbered plans, a parked checklist, a STUCK marker in each `Created:` form on an open leaf, and an issue with no plan (#31), and an issue stuck at step 15 `review` (#173) |
| orchard | `OWN_UNIT` | `est:` values and a unit of its own | `Nd`, `Nw`, `?w` and the non-time `Npt`; no priority at all; at least three issue-less leaves; a `[project.orchard.step_models]` table in `devagent/config.toml`, whose project-sourced tiers show nowhere because no orchard leaf has a `WBS.md` model key (#14); a `depends_on` entry that is an outline number (`2.1`) and names no issue; cross-site entries: a row naming an open lighthouse leaf and a site not in the installation, a leaf naming a harbor row, and leaves naming bakery, marsh and an issue lighthouse lacks (#68); a requirements file, which puts it in the trace with every requirement unserved, and a `verification` file that does not exist (#71), so its rows read results not read, except `FR-1`, which a lighthouse test fails and so reads failing, and its report lists an unreadable results file (#74); a hand-written parked checklist on the open, unestimated `Issue-4`, for the warm-up list (#33) |
| quarry | `UNESTIMATED` | wholly unestimated; the P0 demo | no `est:` and no estimates file; priorities on some leaves only; an open P0 leaf and the open leaf it depends on (#10); a `depends_on` naming a leaf under another epic; a `depends_on` naming an issue that exists on no site; `h: 0`, `h: 4` and a quoted `h: "2"` on open leaves, and `h: high`, which its panel lists as `bad_h` (#36); cross-site entries: an open harbor leaf whose id quarry also holds, a finished harbor leaf, a harbor outline position and its own `quarry:` prefix (#68); a `satisfies:` naming lighthouse's `FR-2`, the sample foreign leaf (#21); two hand-written issue folders with STUCK markers, one that no leaf names (#32) and one, a held question, on an open leaf whose checklist is parked (#284); two devagent-written checklists, implementing (`Issue-5`) and checking (`Issue-3`), for the phase row (#173), and a hand-written check-box plan on `Issue-3`, for the warm-up list (#33) |
| lighthouse | `SMALL`, `HOSTILE_SITE` | small; the trace demo (#20) | two epics and one top-level leaf with no epic; the hostile title on an open leaf; a requirements file, which puts it in the trace, with `UC`, `SR`, `FR`, `QA` and `CON` items, a use case with `needs:` and an `FR` that `refines:` an `SR`; a second epic, "Keep the lamp log", whose leaves carry `satisfies:` keys: a full box naming four IDs, one of another namespace (`life:BR-1`); a circle naming an `FR` that refines the `SR` a use case needs; a schedule-only leaf naming the `SR` directly; finished leaves serving directly and through refinement; an undefined ID (`lighthouse:FR-90`); untraced open leaves; and an open leaf serving only `QA-1` that a leaf serving `FR-1` waits on, so `FR-1`, `SR-1` and `UC-3` each have an upstream leaf (#77). `UC-2` stays unserved installation-wide; `FR-2` is served only by quarry's `Issue-3` (#21); `FR-3` states a `Threshold:` and an `Objective:`, gated by `Issue-8` and served at objective only by the schedule-only `Issue-11` (`objective: lighthouse:FR-3`), so selecting it splits the path box (#79); a devagent-written checklist waiting at `mergemr` (`Issue-9`) and a hand-written one with a bad glyph (`Issue-12`), for the phase row (#173); two test results files, both read (#71), so its page shows each row's state, notes and linked tests, and its report the verification categories (#74) |
| bakery | `NO_WBS` | no `WBS.md` | a folder holding only a short `README.md` |
| marsh | `UNREADABLE` | cannot be read | ordinary node lines, one of whose titles holds a Latin-1 byte that is not valid UTF-8 |

The sample history gives four sites a role each (`as_of` 2026-01-20, a
four-week window):

| Site | Constant | History role |
|---|---|---|
| harbor | `HISTORY_RECENT` | a glyph change inside the window (2026-01-08) |
| orchard | `HISTORY_STALE` | its last glyph change (2025-11-03) is older than the window |
| lighthouse | `HISTORY_YOUNG` | history that begins inside the window (2026-01-05), with no glyph change since |
| quarry | `HISTORY_LESS` | a `WBS.md` and no `history` key: no data, in no repository |

marsh and bakery have no history either.

The sample test results give two sites a role each (#71):

| Site | Constant | Results role |
|---|---|---|
| lighthouse | `RESULTS_READ` | two results files read: every outcome linked, a property link and a name-suffix link, an empty report |
| orchard | `RESULTS_NOT_READ` | a results file that does not exist: `results_unreadable` and no tests |

The sample actuals give two sites a role each in the week view's
measured attention ratio (#40, `docs/week-plan.md`, Measured attention):

| Site | Constant | Measured-ratio role |
|---|---|---|
| orchard | `MEASURED_SITE` | six used issues (`Issue-1`, `2`, `3`, `7`, `8` and `9`), measured at a median of 0.375 operator hours per agent hour |
| harbor | `FEWER_SITE` | four used issues, so not measured: `4 issues, fewer than 5` |

Every readable site (harbor, orchard, quarry, lighthouse) has at least one
open and at least three finished `issue:` leaves. Ids are unique within a
site and may repeat across sites: `Issue-7` is open on both harbor and
quarry.

### Cross-site entries

quarry, orchard and harbor carry the eleven cross-site `depends_on` cases
(#68, #62). On
quarry: `harbor:Issue-7` (open on harbor, and quarry has its own open
`Issue-7`), `harbor:Issue-3` (finished there: satisfied), `harbor:1.2` (an
outline position, never an issue id: unresolved) and `quarry:Issue-9` (its own
prefix: a local link). On orchard: the Irrigation row's `lighthouse:Issue-4`
(open) and `ferry:Issue-2`, `harbor:Issue-2` (a row: the box links to its
first open leaf), `bakery:Issue-1` (no `WBS.md`), `marsh:Issue-2` (not valid
UTF-8) and `lighthouse:Issue-40` (lighthouse has no such issue). `ferry` is
not a sample site, so that entry names a site not in this installation.
On harbor: `quarry:Issue-3` on `Issue-6` (open on quarry; the demo week plan
holds `Issue-6` until it finishes, #62).

`marsh/WBS.md` is deliberately invalid UTF-8. Exempt it by its exact path
from UTF-8 text tools, and never re-save it in an editor, which would
re-encode the byte.

## Using the samples

Import a site's role from `tests/sample_roles.py` and never hard-code a
site name. pytest puts `tests/` on the import path by itself; a tool run
outside pytest adds `<repo>/tests` to `sys.path` first.

## Rules for later issues

- Later issues add their own sample files under `samples/`. Generated
  output goes only in `out/` folders, which git ignores and the sample
  checks skip.
- The busy site's rule: a change that adds an open `issue:` leaf to harbor
  adds its estimates row in the same change, or puts the leaf on another
  site.
- The line-ending rule: `.gitattributes` pins sample `.md`, `.toml`,
  `.json` and `.xml` files to `eol=lf`. A sample file of a type those lines do not
  cover adds its own `eol=lf` line, or `-text` if it is binary, above the
  marsh override (`samples/marsh/WBS.md -text`). No line below the
  override may match `samples/marsh/WBS.md`. The sample check fails
  otherwise, on every platform.
- The capacity rule: the `[capacity]` table of `devagent/config.toml` is
  kept in step with `portfolio.md`, so a change to the portfolio file's
  `attention_hours`, reserved blocks or `agent_lanes` reviews the table in
  the same change: a test in `tests/test_week_page.py` fails when the table
  changes the demo's blocks. A change to `devagent/config.toml` regenerates
  `tests/fixtures/portfolio/samples_provenance.json` with a devagent
  checkout at the release `tests/devagent.pin` names
  (`python3 tools/sample_portfolio.py --fixtures --devagent <checkout>`).
- The actuals rule: `actuals/actuals.json` is an input of the committed
  sample document, so a change to it regenerates
  `tests/fixtures/portfolio/samples.json` and `samples_provenance.json`
  with the same command; a test fails, naming it, until then. The file
  keeps the demo's effort share complete: every issue it shows worked in
  the effort window has a session, its time and its tokens, and no event
  history is null. A sample `WBS.md` change that finishes or starts an
  issue reviews the file in the same change.
- Reserved folder names: no site may be named `devagent`, `out`,
  `history`, `actuals`, `forecast` or `live`.
- The history rule: the newest version of each site's sample history is
  its current `WBS.md`, so a change to a sample `WBS.md` reviews
  `samples/history/` in the same change. A glyph edit is a state change at
  the plan's `last_date`, which can change a history role.

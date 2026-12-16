# Changelog

All notable changes to Gantry are recorded here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and Gantry follows
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). The version lives
in `.claude-plugin/plugin.json`; the README's "Versioning & releases" section
has the policy and the release procedure. Each user-visible change adds its
entry as a file in `changelog.d/`, and each release compiles the waiting files
into its section here.

## [Unreleased]

New entries are files in changelog.d/; README's "Versioning & releases" says how.

## [0.3.1] — 2026-12-15

### Added

- Every full build now writes the requirements traceability matrix,
  `rtm.html`, and its spreadsheet copy `rtm.csv`: one row per requirement
  of every in-trace site with what it is needed by and refines, the leaves
  that serve it (on any site), its tests and their run facts, and its
  verification state, plus a table of the leaves that name requirements or
  are untraced; filters show the unserved, unverified, failing and
  results-not-read rows. Every CSV cell a spreadsheet could read as a
  formula is prefixed with `'`. The index links the page; a matrix that
  cannot be made or written is one `RTM not built` warning and leaves the
  exit code alone (docs/rtm.md).
- Each worksite page of a site with test results now shows its
  requirements' verification: each row's state (verified, failing, results not
  read or unverified), its notes and what sits below it, and a "linked tests"
  list naming each test and the run of its results file. The trace report
  lists the failing and unverified requirements, the use cases with no
  workflow test run, the results reader's report and the installation's
  results files not read, and the `trace <site>:` line appends those eight
  counts (docs/worksite-page.md#reading-the-trace). A site without evidence
  renders and prints as before.
- `tools/time_build.py` times a full build and its records read, printing
  counts and times only (docs/daily-screen.md#the-stdout-line).
- The strategic page shows the agent's time, the operator's time and the
  tokens per finished issue, week by week over eight Monday-to-Sunday weeks,
  from the per-issue actuals in devagent's portfolio JSON (FR-31): in each
  built site's panel, and in one block under the totals that pools the
  issues of every built site whose finished issues can be dated here. Each
  issue counts whole in the week it finished. A site whose event history
  was not read reads its reason and is left out of the block across sites,
  which says how many sites it leaves out; a page with no actuals reads its
  reason in every block. The data block gains `pace` on each built panel
  and `pace_all` at the top level
  (docs/strategic-page.md#agent-time-operator-time-and-tokens-per-finished-issue-week-by-week).

### Changed

- Builds and refresh runs now read each site's `verification` results
  files, once per run in both a full build and a `--site` build, and decide
  each requirement's verification state: failing, verified, results not
  read or unverified, with what sits below it, and each site's failing
  tests whose links name no requirement
  (docs/verification.md#verification-state). A step that fails prints
  one `verification states not decided` warning and leaves the exit code
  unchanged.
- The `trace <site>:` line of a site with decided verification evidence
  appends eight counts after `untraced` (`failing N, unverified N,
  no_workflow_test N, results_unreadable N, malformed_verifies N,
  duplicate_test N, unlinked_error N, undefined_verifies N`), and such a
  site prints the line even when it is not in the trace. A site with a
  `verification` key whose states were not decided says so on its page.
  Every page's embedded data now carries a `verification` key, `null` on a
  page without evidence (docs/worksite-page.md#reading-the-trace).
- A full build reads devagent's issue records with less work. It no longer
  opens any issue's `imPlan.md`: a plan in the build's records is `listed`,
  and a caller that needs one reads its issue folder
  (docs/devagent-formats.md#plans-in-a-build). Each folder entry's type
  comes from the directory listing itself, with no extra system call per
  entry on Windows. Every record file is still opened through its own checked
  path, with its link walk, and no page changes.

### Fixed

- In the week plan, a leaf on which its site's block stopped at the day's
  attention while a lane minute was free no longer records agent lanes
  when a later placement takes the last lane minute. It waits on
  attention alone, whether that minute went to a later leaf of its block
  or to the lanes row (docs/week-plan.md#the-binding-pool). Any other
  leaf still waiting once the lanes are gone, including one whose site
  could not open a block, records lanes as before. `plan_version` stays 1.

## [0.3.0] — 2026-12-08

### Added

- The panel lists how many open leaves took their model tiers from the
  estimates file: `model tiers from the estimates file: N leaves`. The
  line is informational, so "Nothing is missing or unreadable." still shows
  beside it (docs/worksite-page.md#missing-or-unreadable).
- The strategic page has a band above its panels: whether the autonomy
  milestone (the leaf the portfolio file's `[milestone]` names) is reached,
  with its state and a link to the leaf, and which resource binds the
  planned week, from the same build's week plan with a link to the week
  view. The index headline ends with the binding resource
  (docs/strategic-page.md#the-band).
- The strategic page shows where the operator's time and the tokens went,
  from the per-issue actuals in devagent's portfolio JSON: each built site's
  operator-time share and token share over the effort window (the portfolio
  file's `thresholds.effort_window_weeks`, 4 weeks unless set) beside its
  intended share, its effort gap, the issues worked in the window with their
  tokens and hours, and the operator's hours per finished issue in each of
  six months. The page's top line names the hosts the actuals cover and
  their time. Time the build machine did not see is never shown as 0: a
  site with none reads "no data" with its reason, a partly seen site's
  shares are marked "partial", and while any built site has unseen time
  every share is marked "incomplete"
  (docs/strategic-page.md#effort-share-and-attention-per-finished-issue).
- When devagent's actuals file is missing, unreadable, invalid or stale, or
  the portfolio JSON holds no actuals, the strategic page keeps "plans and
  estimates only" and says why under it and on each built site's panel:
  `no data: actuals <cause>`, or `no data: no actuals in the portfolio JSON`
  (docs/strategic-page.md#when-there-are-no-actuals).
- The demo shows the effort figures from a fictional actuals file,
  `samples/actuals/actuals.json`. `tools/sample_portfolio.py` copies it into
  the sample devagent home, and its new `--without-actuals` writes the
  sample document without it (docs/demo.md#how-it-is-made).
- The week plan measures each built site's attention ratio from devagent's
  per-issue actuals: the median of operator time over agent wall time
  across at least five finished issues. A measured site's leaves with no
  `h:` take it ahead of a declared ratio, the plan file writes each site's
  `measured_ratio`, and the week view shows each site's attention-ratio
  line, or why the site is not measured
  (docs/week-plan.md#measured-attention).
- The demo's orchard site is measured (0.375 over six issues, from three
  added finished leaves), and harbor shows why it is not
  (docs/week-plan.md#measured-attention).
- A site can name its test results: the `verification` key of a
  `[site.<name>]` table takes one JUnit XML results file or a list of them.
  Gantry reads each test's outcome and the requirement IDs it verifies,
  named by a `verifies` testcase property or a `[verifies: <IDs>]` suffix on
  the test's name, and reports what it cannot read. A build does not read
  the files yet, and nothing is shown on a page: the reader is in place for
  that later work (docs/verification.md).
- The worksite page has a docked `Leaf details` pane that keeps the last
  leaf you rested on, tapped or tabbed to, with `Unpin` and `Escape` to
  clear it; it replaces the details under the network and the schedule
  (docs/worksite-page.md#the-leaf-details-pane).
- The README's Install section says how to upgrade and uninstall each of
  the four ways to run Gantry, and what uninstalling leaves behind: the
  installation config and the files it names, a refresh job, the output
  folder and the refresh folder (README.md#upgrade, README.md#uninstall).
- Gantry drops a Python version only after Python's own support for it
  has ended, and only in a release that says so, as a break (QA-7).
  Python 3.11's support is scheduled to end in October 2027
  (README.md#supported-versions).
- A release that bumps `config_version` or `plan_version` carries a
  migration note in its CHANGELOG section: each key or field added,
  removed or changed, and what to write or read instead
  (docs/config.md#the-version-rule, docs/week-plan.md#the-version-rule).
- Outside sample mode, gantry build reports a site whose WBS.md was
  modified after devagent's portfolio JSON was written: one line on its
  page and one warning; the exit code is unchanged
  (docs/worksite-page.md#the-build-stamp-and-sample-mode).

### Changed

- A leaf's hours are its time value from devagent's typed `est`, else the
  default unit. They use devagent's factors (`d` 8 and `w` 40 agent hours,
  not 6 and 30), and a range such as `2-3d` is an estimate, scheduled at
  its midpoint and shown in the leaf's details as a range. A leaf with no
  time value (an estimates-file row's hours no longer count) is
  unestimated, and a zero-hour value is listed as `a zero-hour est:`
  (docs/worksite-page.md#which-estimate-a-leaf-uses).
- An `est` estimate's details name its provenance with one of three fixed
  labels, `confirmed estimate`, `derived from history` or
  `set by the operator`, from devagent's `est.src`; a leaf on the default
  unit shows none.
- An `est` value whose class Gantry does not know, or whose hour bound is
  negative, inverted or too large, is listed as `est_unparseable` in its own
  wording and does not stop the build; `3H`, `3D`, `3W` and `2k` now read as
  non-time quantities. The unestimated panel line and message drop "and no
  estimates-file hours".
- The strategic page names `WBS.md` as the source of a site's hours and
  drops the `non_time_split` datum: a non-time leaf is always at the
  default unit (docs/strategic-page.md). The index gives a finish day past
  the last calendar date without a date (docs/worksite-page.md).
- A leaf's model tiers come from its `WBS.md` `thinking:` and `checking:`
  keys, read from devagent's portfolio JSON (schema 1.2 `models`). A
  project-level `step_models` class shows beside such a key on the same
  leaf, never alone. The estimates file becomes a per-leaf fallback for
  tiers: a leaf with none in the JSON takes its row's, and every open leaf
  still takes its effort bucket and flags from its row
  (docs/worksite-page.md#which-estimate-a-leaf-uses).
- devagent's `bad_model` entries (a malformed `thinking:` or `checking:`
  key) are shown on the panel as devagent wrote them, and a devagent
  warning about a leaf's model key is suppressed only beside the
  `bad_model` entry for that key on that line.
- Each lane's model table counts only haiku, sonnet, opus and fable;
  `inherit` and other values still show in the box's band as text, and a
  lane with none of the four draws no table.
- With a portfolio document older than schema 1.2, the
  `no_model_tiers` report line says the schema carries no tiers.
- The index's report count for a site includes its estimates-file count
  line, which the site's page lists as informational beside "Nothing is
  missing or unreadable." (docs/worksite-page.md#missing-or-unreadable).
- The conflicting-priorities thief and the index's headline act on effort
  share, in place of backlog share, when it is complete: operator-time
  shares are shown and no built site has time the build machine did not
  see. The thief then flags each site's effort gap (its operator-time share
  against its intended share) and reads "effort basis", and the headline
  reads
  `Largest share gap: {site}, intended {intended}, operator-time share {effort} (operator-time share, last {weeks} weeks)`.
  Otherwise both stay on backlog share, with their text and flags as
  before, and the thief's source ends with the reason effort share is not
  acted on, as in `; effort share not shown (actuals missing)`
  (docs/strategic-page.md#the-effort-gap-and-the-gap-basis).
- An installation whose portfolio JSON carries actuals sees its week plan
  change for each site with at least five finished issues: their leaves
  with no `h:` plan at the site's measured ratio, which now outranks a used
  declared ratio (docs/week-plan.md#measured-attention).
- On a page where only some sites take devagent's declared ratio of 0, the
  week view's note names those sites; the page-wide wording stays when
  every site takes it.
- The estimates file is a format Gantry defines, so a change to it
  follows Gantry's version rule, not devagent's
  (docs/worksite-page.md#the-estimates-file).
- `gantry portfolio` and the build's read now refuse block keys that make the
  week plan degenerate: `capacity.block_min_hours` must be at least 0.25 (a
  quarter hour), so `capacity.block_default_hours` is too, and
  `capacity.block_start_cost_hours` must be below the `block_default_hours`
  in use. A file that breaks either rule gets a `bad_value` entry naming the
  key, the rule and the default used, `gantry portfolio` exits 1 for it, and
  the week plan uses the default. Block keys of 0.01 h, which planned about
  1,000 one-minute blocks a day and took the planner tens of seconds on a
  large installation, now fall back to the defaults
  (docs/portfolio-file.md#settings-keys). The portfolio file's version rule
  now counts such a tightening as compatible, so `portfolio_version` stays
  `1` and a version-1 file keeps reading with only the offending key falling
  back, with any key whose rule names it (a `block_default_hours` under 1
  when `block_min_hours` falls back); a new "Rule changes" list records each one
  (docs/portfolio-file.md#the-version-rule). README's break rules gain a
  matching exception, so this is not a break. The start cost's default is
  now `0` when the `block_default_hours` in use rounds to 15 minutes or less,
  where `0.25` would be the whole block (docs/portfolio-file.md#default-changes).
- **Break:** the oldest supported devagent is now 3.5.0. devagent 3.0.0 to
  3.4.x are no longer supported: upgrade devagent to 3.5.0 or later before
  installing this release. Gantry's fixtures, tests and documented devagent
  formats are those of `devagent--v3.5.0` (`tests/devagent.pin`), and the
  portfolio reader names schema 1.3, the schema that release writes; it
  still reads any 1.x document (docs/devagent-formats.md#the-pinned-release).

### Removed

- Gantry's own reading of `est:` text (`gantry/est_rules.py`, the stopgap
  for devagent#737) is gone: every leaf's estimate class, hour bounds,
  non-time quantity and unit and provenance come from devagent's typed
  `est` in the portfolio JSON
  (docs/worksite-page.md#the-estimate-classes).
- **Break:** the estimates file's `hours` column is no longer read, so a
  leaf whose only hours were its row's is now unestimated, at the default
  unit. To upgrade, write each such leaf's hours as its `est:` in `WBS.md`
  (such as `est: 12-24h`). The `estimates_cell_bad` report kind is retired
  with the column. The file still gives each leaf its effort bucket, flags
  and the model-tier fallback; its discovery, its other report kinds and
  the `estimates` key are unchanged
  (docs/worksite-page.md#the-estimates-file).

### Fixed

- A leaf that waits on another site keeps its slack and state cues: the
  flag is now a corner mark of its own at the box's top-right corner (and a
  circle's upper right), not an outline colour that hid the state's, and the
  legend names it `waits on another site`. The week view's box carries the
  same mark (docs/worksite-page.md#foreign-entries, docs/week-plan.md).
- Stuck and parked no longer share a line: the box outline is dashed for
  stuck and dash-dot for parked, the week view's parked box has a double
  border, and the legend's state swatches are drawn by the outline rules
  themselves (docs/worksite-page.md#lanes-and-states).
- Each state's schedule bar has its own line: in progress solid, stuck
  dashed, blocked dotted, parked dash-dot; no stuck, blocked or parked bar
  uses a selection mark's dash (docs/worksite-page.md#lanes-and-states).
- A tier a leaf does not record reads `none` on an empty half with a dashed
  edge (`m-none`) instead of the unknown-tier tint, on both pages; a circle
  with no thinking tier is empty and slashed, and its schedule bar takes the
  base grey rather than the unknown-tier tint; the legend's size key is
  plain (docs/worksite-page.md#the-model-band-and-table).
- The worksite page uses "critical" for slack 0 throughout. When more
  than one chain has slack 0, the `Critical path (N slots):` line adds
  `(one of the chains with slack 0; also critical: {keys})`; the intro,
  the rolling-wave prose, the schedule legend (`critical, slack 0`) and
  a schedule bar's detail (`critical (slack 0), on the critical path`
  or `critical (slack 0), off the named critical path`) say the same
  (docs/worksite-page.md#critical-leaves-and-the-critical-path).
- The hours note says weighting by hours "picks the same chain" only
  when the hours-heaviest chain has the same leaves as the critical
  path; a different chain of equal hours is now named.
- The schedule's prose says the index counts the working day the plan
  ends in, so the index can name a day one later than the page's
  "around working day" (docs/worksite-page.md#day-numbers).
- On a worksite page's network, a circle over 100 hours is drawn at 100
  hours' size with an inner ring (legend `over 100 h, drawn at 100 h`), so
  it no longer overlaps the requirement chips under the box above it, even
  with a selection's heavy outline (docs/worksite-page.md#rolling-wave).
- On a worksite page's network, a lane whose last row carries chips gains
  12 units of room under that row, so the chips stay inside it
  (docs/worksite-page.md#reading-the-trace).
- In the schedule, a collapsed epic's `{n} lit` takes the line under the
  lane's subtitle, so it no longer overprints a long subtitle.
- The trace report shows an empty category as `<label>: none`, not
  `<label>: 0 none`.
- The requirements panel leaves out another site's requirement that only
  skipped leaves name, unless one of the site's leaves serves it through
  refinement or a use case's needs, and a site outside the trace whose only
  such leaves are skipped has no requirements panel; a site's own
  requirements keep their rows (docs/worksite-page.md#reading-the-trace).
- A folder or other non-regular file configured as `site.<name>.estimates`,
  or given as the installation or devagent config, now reads "not a file",
  the same on every operating system, and is never opened
  (docs/config.md#encoding). Before, a folder gave the operating system's own
  error text ("Is a directory" on Linux; "Permission denied" on Windows, per
  #112's review), a FIFO blocked the build, and a readable device such as
  `/dev/null` was read as an empty file.
- A config that is not valid UTF-8 now reads "is not valid UTF-8 at byte N"
  instead of the codec's message under "is not valid TOML". One that also
  starts with a byte-order mark now reports the bad byte rather than the
  mark.
- A portfolio file or fires list configured at a path under a file
  (`file.md/x.md`) now reads "the portfolio file does not exist" or
  "fires_list: the fires list does not exist" on Linux and macOS, as it
  already did on Windows, instead of "cannot read …: Not a directory".
- On Windows, a requirements file, portfolio file or fires list whose path
  cannot be examined for a reason other than not-found now names the open's
  error rather than the stat's, as the config and estimates readers already
  did.
- `gantry portfolio` and the strategic page's report panel name a value the
  operator wrote (a project name, an issue, a `serves` item, the namespace)
  one way in every settings message: quoted, with control and non-ASCII
  characters escaped, as in `share 'alpha' must be a number` and
  `no leaf on 'harbor' has issue 'Issue-99'`. The key path before the
  message keeps its form, and a requirement ID is written in its full form
  (`life:BR-7`) (docs/portfolio-file.md#the-report).
- A TOML local time where another kind is wanted is named `a time`
  (`not a time`, not `not time`), in portfolio-file and installation-config
  messages.
- A chain bar's heavier mark is now a pair of rails above and below the
  bar, so it no longer covers a narrow bar drawn just before it in the
  same row or shows through an unestimated bar. Like any marked bar's,
  its own outline can still cover a neighbouring bar under about 2 px
  wide (docs/worksite-page.md#the-path-to-a-requirements-work).
- A bullet indented two or three spaces under a fires-list entry whose
  text reaches a box, a box-like pair or a date attempt through an optional
  number marker and marks alone, such as `  - > [ ] 2026-10-25 …`,
  `  - • [ ] …`, a no-break or zero-width space before the box, or
  `  - > 2026-10-25 …` with no box, is now an unreadable entry
  (`fires_bad_entry`) instead of a note that was not read. A fires list
  holding one moves from `read` to `read_with_problems`: `gantry fires`
  exits 1 for it, the build's `fires: N; sources not fully read: M` counts
  rise, and the fire collector no longer says "nothing on fire" over it.
  The entry's box, date and site are not read past the marks, as for the
  same line at column 0; remove the marks before the box, and retype the
  space after the bullet when the mark is an invisible no-break or
  zero-width space. A note whose marks lead to neither, such as
  `  - > called the surveyor`, is unchanged
  (docs/fires-list.md#notes-under-an-entry).
- The P0 and STUCK fires now fail closed on devagent's `meta_unreadable`
  entries and on its `unknown_meta_key` entries for a case variant of
  `priority` or `issue`, so `- [ ] Fix the crane {Priority: P0}` no longer
  leaves "nothing on fire" standing; other unknown keys are not counted
  (docs/daily-screen.md#statuses-and-nothing-on-fire).
- With devagent 3.5.0, each worksite page's "Missing or unreadable" panel,
  and the index's warnings for a project with no page, showed the absolute
  path of devagent's `actuals.json` whenever devagent's actuals were
  unavailable: the file missing, unreadable, not usable or more than 7 days
  old. The portfolio reader now keeps devagent's `actuals_unavailable`
  entries off every page (docs/worksite-page.md#report-sources).

## [0.2.0] — 2026-11-26

### Added

- Each built site's panel on the strategic page ends with a row of five
  time thieves: too much work in progress, unknown dependencies, unplanned
  work, conflicting priorities and neglected work. Each shows its value, its
  threshold from the portfolio file's `[thresholds]`, whether it is flagged
  and its source, or "no data" with the reason. What only the build machine
  can see (its own checklists and STUCK markers, an uncommitted `WBS.md`)
  is labelled "as seen by this build machine". Neglected work reads each
  site's `WBS.md` history from its planning repository, so the build now
  runs git (docs/strategic-page.md#time-thieves). When one site's thieves
  cannot be derived, its row reads "no data" and `gantry build` warns
  `gantry: warning: site <name>: thieves not derived: <type>`; the exit
  code is unchanged.
- The strategic page shows the fires that name no site, above the groups.
- `gantry build` plans the week from the capacity devagent's config
  declares: its `[capacity]` table and each `[project.<name>.capacity]`
  table, read from the devagent config the installation already names. The
  build runs no devagent command and needs no new config key. The declared
  weekly operator hours are scaled onto the portfolio file's weekdays after
  reserved blocks, or spread evenly over Monday to Friday when the portfolio
  file sets no `attention_hours`; `max_lanes` and `lane_hours_per_week` give
  the lanes and a lane's hours a day in place of `agent_lanes` and 6 hours;
  `operator_hours_per_agent_hour`, up to 24, is the rate of every leaf with
  no `h:`; a project with `paused = true` gets nothing, each open leaf
  unplanned as `paused`; and the token budget is shown, not scheduled. With no
  `[capacity]` table the plan is the one the portfolio file gives, as
  before. An installation whose devagent config already has a `[capacity]`
  table is planned from it from this release on
  (docs/week-plan.md#declared-capacity-from-devagent).
- A declaration that breaks one of devagent's rules is not used: the week is
  planned from the portfolio file, and the week view says so and lists each
  line devagent's own reader writes about it; `gantry build` warns
  `gantry: warning: devagent's capacity declaration is invalid (<count>); it is not used`
  on stderr, since a site it pauses is then planned again. An unknown key
  is ignored and listed. The rules are devagent's, mirrored from its release 3.4.0 and held
  to it by a test that runs devagent's reader on the same config files
  (docs/devagent-formats.md#the-capacity-declaration).
- The week view shows each pool's capacity source, `portfolio file` or
  `devagent capacity declaration (this build machine)`, how the declared
  hours were laid on the weekdays, each weekday whose hours did not fit in
  the day, a declared ratio of 0 or one that is not used, and the token
  budget. The no-plan page shows those of these lines that still apply.
- `week-plan.json` gains `capacity`, each day's
  `attention_hours_lost_to_cap` and each report entry's `text`, the
  unplanned reason `paused` and the report kinds `capacity_invalid` and
  `capacity_unknown_key`. `plan_version` stays 1
  (docs/week-plan.md#the-version-rule).
- The sample devagent config gains a `[capacity]` table that matches the
  sample portfolio file, so the demo's blocks are unchanged: its week view
  names devagent's declaration as the capacity source and gains the token
  budget line.
- Each leaf box on the worksite network and on the week view shows a row of
  five small boxes, one per devagent workflow phase (plan, implement, check,
  merge, wrap up), worked out by step name from the leaf's `checklist.md`:
  a green check for a phase done, a steady green dot for the current one,
  `!`, `P` or `?` for a stuck, parked or blocked-outside step, an empty box
  ahead, a dash for a phase the workflow skips, and a crossed box when the
  checklist cannot be trusted. The box's tooltip states the row as text, and
  both pages' legends name the eight looks and say the row shows the build
  machine's copy of each checklist (docs/worksite-page.md#the-phase-row).
- The samples gain devagent-written checklists on drawn leaves, so the demo
  pages show a row mid-plan, implementing, checking, waiting at `mergemr`,
  stuck, parked and unknown.

### Changed

- **Break:** `gantry build` reads every site from devagent's portfolio JSON
  instead of reading each `WBS.md` itself, and the installation config moves
  to `config_version = 2` with a new required key, `portfolio_json`, naming
  that document. A version-1 config is refused. To upgrade, make both edits:
  set `config_version = 2`, and add `portfolio_json = "<path>"` naming the
  file devagent's aggregator writes (`<devagent home>/portfolio/portfolio.json`;
  add the aggregator to `[refresh] update` after the pulls,
  docs/refresh-and-serve.md#the-update-list). Run the aggregator
  (`/devagent:portfolio`) before each build: a missing or unreadable document
  stops the build with exit 1 and writes nothing (docs/config.md#version-history).
  On Windows, run Gantry under WSL beside the aggregator: a native-Windows
  Gantry cannot share a `devdoc_dir` with it (docs/config.md#supported-platforms).
- A site devagent's config names and the document does not, a project only the
  document holds, and a site whose status the document reads otherwise than
  Gantry are listed "out of date" and not built; give every `devdoc_dir` as
  an absolute path (docs/worksite-page.md#statuses). Not-built reasons use the
  document's words (`no WBS.md: the devdoc dir has no WBS.md`).
- Outside sample mode every page's stamp ends with when devagent wrote the
  data (`; devagent data written <time>`). devagent's own report entries are
  lines of their site's panel, and a metadata list shows as `[a, b]`.
- devagent's near-miss rule decides which mistyped lines are reported, so
  `* [ ] ...` and `+ [ ] ...` lines now fail the P0 check closed, and a line
  indented with no-break spaces no longer does (docs/daily-screen.md#fires).
- The demo build (`tools/demo_build.py`) fetches devagent at the pinned
  release and runs its aggregator: it needs bash and network access, and
  refuses Windows (docs/demo.md).
- The portfolio file's advisory `capacity_missing` entry now reads
  `no capacity.<key>, so the week planner has no capacity to plan into
  unless devagent's capacity declaration is used`, in `gantry portfolio`'s
  output and on the strategic page. With a used declaration the week is
  planned without that key. The entry is still reported from the file
  alone, and `gantry portfolio` still exits 1 on it.
- The full build reads each site's devagent issue folders once, before the
  pages, and the pages and the fire collector share that read; a `--site`
  build reads its one site's folders. A site whose records cannot be read
  still gets its page, with unknown rows and one more "Missing or
  unreadable" line, so the index counts one more for it.
- Worksite network boxes are 78 high (rows 92 apart) to fit the phase row.
- The sample build's `fires:` line reads `fires: 8; sources not fully read: 1`:
  the new harbor `Issue-16` sample is stuck, with the STUCK marker devagent
  writes.
- **Break:** the oldest supported devagent is now 3.4.0. devagent 3.0.0 to
  3.3.x are no longer supported: upgrade devagent to 3.4.0 or later before
  installing this release. Gantry's fixtures, tests and documented devagent
  formats are those of `devagent--v3.4.0` (`tests/devagent.pin`), and the
  portfolio reader names schema 1.2, the schema that release writes; it
  still reads any 1.x document (docs/devagent-formats.md#the-pinned-release).

### Removed

- Gantry's own `WBS.md` parser (`gantry/wbs_stopgap.py`), and with it the
  raw-text reading of metadata: every value is devagent's parse.

## [0.1.3] — 2026-11-19

### Added

- `gantry build` writes the strategic page, `<output_dir>/strategic.html`:
  one panel per configured project, grouped under the business requirements
  each built site serves, then "Serves no listed requirement", "No intended
  share set" and "Not built". Each panel sets the site's open work and its
  intended share against its backlog share (its share of all built sites'
  open hours, not effort), with the gap between them; every figure names its
  source and carries `data-figure` and `data-source`
  (docs/strategic-page.md).
- The index shows the largest share gap as its headline, each built site's
  backlog share on its line, and a link to the strategic page.
- `gantry refresh --config <file>`, the refresh job an OS scheduler runs
  every `interval_minutes`: under a lock in the new `[refresh] dir`, it runs
  the `[refresh] update` commands (no shell, a time limit, the process tree
  stopped on timeout), records the update in `update.json`, builds a new
  generation in a child process and swaps it in whole through `current`
  (docs/refresh-and-serve.md).
- `gantry build --output-dir <dir>` writes one build into another folder;
  a full build with it writes a `build.json` completion marker, holding its
  exit code, as its last file.
- A reader for devagent's portfolio JSON (`gantry/portfolio_json.py`), held
  equal to Gantry's own `WBS.md` reader on every sample site by committed
  snapshots; `gantry build` does not use it yet. Two tools make the
  sample document and the snapshots from the pinned devagent release
  (docs/worksite-page.md#reading-devagents-portfolio-json).

### Changed

- A full build now runs the portfolio file's checks once over its one read
  of the file, the milestone leaf included, and lists the entries on the
  strategic page; `gantry portfolio`'s note says so.
- A full build writes and prints `strategic.html` before the index. When it
  cannot be made or rendered, the build prints
  `gantry: error: cannot render strategic.html: <type>: <message>`; when it
  cannot be written, `gantry: error: cannot write strategic.html: <reason>`.
  Either way it writes the index without the page's headline, shares or
  link, and exits 1.
- The privacy promise in README, BRule-3 and SECURITY.md now reads "Gantry
  itself opens no network connection": `gantry refresh` runs the update
  commands the installation config lists, which connect only where the
  operator points them.
- The week view draws each placement as the worksite page's leaf box: the
  key, the leaf's own priority and the placement's hours, the title cut and
  wrapped as on the worksite page, the facts, and the model band, filled by
  slack and outlined by state and `xsite` with the worksite's colours. One
  rule in `gantry/views/leafbox.py` cuts and classes the box on both pages,
  and both pages insert one cue colour sheet,
  `gantry/templates/leaf_colours.css`
  (docs/week-plan.md#the-week-view-page).
- The week view's lanes row groups its leaves under one heading per site,
  and a legend explains the red fills and the `P0` mark.

## [0.1.2] — 2026-11-18

### Changed

- A worksite page's line of unestimated leaves names at most the first 20
  of each `est:` class, then `and N more`; its count is still the class's
  total (docs/worksite-page.md).
- The portfolio file reads an ATX heading indented one to three spaces as a
  heading, as CommonMark and a rendered page do, so an indented
  `## Settings` or `## Business requirements` is read instead of being
  reported as `no_settings` or `no_br_section`. An indented level-1 or
  level-2 heading now also ends the section above it: requirements below
  it, and their checks, are no longer read, and one between `## Settings`
  and its toml block hides the block. An indented second heading is a
  `duplicate_section`; four or more spaces, or a tab, is still not a
  heading (docs/portfolio-file.md).

### Removed

- The note that devagent's `wbs order` ranks P0 leaves differently, from a
  worksite page's schedule and from the week view's P0 leaves: devagent
  3.1.0 is the first release whose `wbs order` ranks P0 above P1
  (docs/worksite-page.md#priority).

### Fixed

- An estimates file with no table whose first header cell is `#` (prose
  only, other tables only, empty, or an indented or quoted `#` table) is
  now reported as `estimates_no_table` instead of being read silently, and
  the worksite page no longer names it as read (docs/worksite-page.md).
- An `estimates-*.md` name whose date is not a valid date, such as
  `estimates-2026-02-30.md`, is now ignored for that reason, not as a name
  with no date; a configured file with such a name is still read, and the
  page header names the invalid date instead of saying "(no date)"
  (docs/worksite-page.md).
- An estimates-file row such as `#012` that names no `WBS.md` line now
  says it has a leading zero and is read as `Issue-012`, not `Issue-12`
  (docs/worksite-page.md).
- The requirements reader names the real cause of more problems. A
  `needs:` or `refines:` list with text after its `]`
  (`{needs: [FR-1] [FR-2]}`) is reported as a malformed list, not as
  `needs: []`, and the block's other keys are still read. A trailing comma
  in a meta block (`{refines: SR-1, }`) is accepted, as devagent accepts
  it. A second meta block on one item is reported as one wherever the
  first sits, also when both are on continuation lines. A key repeated
  after a first value that was not read now says "the first is not read,
  so neither is" instead of "the first is kept".
- An ID item indented under a thematic break (`* * *`, `- - -`) is read as
  top-level instead of being reported as nested.
- A requirements path that is a directory is reported "the requirements
  file is not a file", and a missing path, or a path under a file, "the
  requirements file does not exist", with the same text on every
  operating system.
- An ID item inside a block quote (`> - FR-1: a`) or indented with a
  no-break space, and a carriage return with no line feed after it (a
  CR-only file), are now reported `malformed_item` instead of being lost
  without a report. A fence inside a block quote hides nothing, so an ID
  item in a quoted example is reported too; show such an example in an
  unquoted fence. A CR cuts its line, so a requirement's text no longer
  runs on into the next line's item.
- docs/requirements-format.md states that a line of only whitespace,
  Unicode whitespace included, is blank, as the reader already read it.
- The trace now reports a probable unbracketed `satisfies:` list
  (`unbracketed_list`) only for the key directly after a `satisfies:`
  that is not a bracketed list, when that key is named like a site or
  `br_namespace`. A site named like a meta key, such as `issue`, `h` or
  `est`, no longer gets that report on every leaf carrying the key. A
  real unbracketed list now gets one report per leaf instead of one per
  split-off key, so the page's `malformed` count drops for such leaves.
  It no longer reports a list whose second entry names no known
  namespace, or an ID written after a bracket that closes too early;
  docs/requirements-format.md lists the rule's known limits.
- `gantry build` refuses an installation config that holds an integer too
  large to convert to a float for a positive-number key, or an installation
  or devagent config with a value nested too deeply for Python's TOML parser
  to read, with one `gantry: error:` line instead of a traceback.
- The portfolio file reports an integer too large to convert to a float as a
  `bad_value` where the key's rule says a finite number, or as a
  `bad_allocation` for a share, instead of accepting it, so
  `gantry portfolio` exits 1 for that file.
- The week plan's mapping note reads "not finite", not "above 24", for an
  integer too large to convert to a float.

## [0.1.1] — 2026-11-17

### Added

- The fires list: a private Markdown file of fires that are not leaves yet,
  the `fires_check_days` config key and `gantry fires --config <file>`,
  which checks it (docs/fires-list.md).
- Threshold and objective paths (#79): a requirement may state a
  `Threshold:` and an `Objective:`, a leaf's `objective:` names the
  requirements it serves at objective only, and selecting a requirement
  with an open objective-only leaf splits its path box into the threshold's
  path and end day and the objective's (docs/requirements-format.md,
  docs/worksite-page.md).
- A security policy with private vulnerability reporting (SECURITY.md).
- The README's Support section: what Gantry promises, what it does not, and
  the supported versions of Python, git, Claude Code and bash; git's oldest
  supported version is 2.45, the oldest that keeps history reads off the
  network (README.md).
- devagent as a supported tool: 3.0.0 or later. Full function needs
  devagent's latest release, and on an older one what needs a newer
  devagent contract is shown as missing (README.md).
- A reader of devagent's per-issue records (#31): STUCK markers, checklists
  and plans, read from every issue folder of a planning directory with no
  link followed, pinned by fixtures that devagent's own scripts write and a
  contract test against devagent 3.0.0 (`tests/devagent.pin`) on the Ubuntu
  CI legs; the harbor sample gains seven issue folders
  (docs/devagent-formats.md).
- The "Served from other sites" panel on a worksite page (#21): in a full
  build, each leaf on another site whose `satisfies:` names one of this
  site's requirements, linked to its leaf on that site's page and lit when
  its requirement is selected; requirement IDs of another built site link
  to its page; the trace report gains `sites_not_read` and
  `undefined_foreign` (docs/worksite-page.md, docs/requirements-format.md).
- Every full build collects the installation's fires across sites (the
  fires list, open P0 leaves and devagent STUCK markers), with a read
  status for every source, and prints `fires: N; sources not fully read: M`
  as its last stdout line (docs/daily-screen.md#fires); a script that read
  the last stdout line of `gantry build` now reads that line. The line
  prints even when the build exits 1 after collecting, such as when the
  output folder cannot be made, so stdout is no longer empty there. A fires
  source that cannot be read at all is named on stderr. Reading every issue
  folder's records makes a full build slower on a large installation
  (mtibbits/gantry#171 follows up).
- The week view page: every full build writes `week.html` beside the
  index, and the index links it as "Week view". It shows the week plan's
  10 working days (5 at first, with a control for all 10), each day's
  blocks, lanes row and what was left, each leaf's hours, need or rate,
  tag and basis, the binding pool, the allocation rule, the mapping, the
  unestimated count, share-less sites, P0 leaves, each site's unplanned
  leaves by reason and the per-site shares and charges; it computes
  nothing itself (docs/week-plan.md#the-week-view-page).
- The fires list also reports lines that look like entries but miss the
  marker rule, such as `[] 2026-10-24 ...`, `1. [xx] ...` or
  `> - [ ] ...`, as unreadable entries
  (docs/fires-list.md#entry-like-lines).
- `python3 tools/next_requirement_id.py <code>` prints the next free
  requirement ID for a layer, counting `main`, the working tree, and open
  issues and pull requests by the owner, a member or a collaborator; it
  writes nothing and refuses rather than guess.

### Changed

- The requirements reader (#79): a meta block that ends a requirement's own
  text before its first nested item is now read, no longer reported; a
  `Threshold:` or `Objective:` list item it cannot place, silent prose
  before, is now reported `malformed_item`; and a statement leaves the
  requirement's text, so the Requirements panel no longer shows it and the
  path box shows it on selection (docs/requirements-format.md).
- In a full build, a requirement served only by another site's leaf is no
  longer unserved (#21): unserved counts, the unserved label and the
  `trace <site>:` line's `unserved` count every read site's leaves, and the
  label names any site not read ("not counted: …") instead of "served only
  within this site". A `--site` build is unchanged
  (docs/worksite-page.md).
- The week plan divides each day between sites by priority tier, P0 work
  and work in progress first, then by the portfolio file's intended shares;
  `week-plan.json` gains `notes`, each leaf's `tier`, and each site's
  shares, share-less days, share note, fair-share targets and P0 list
  (docs/week-plan.md).
- A break now includes raising the oldest supported version of a tool, and
  a release with a break says in its CHANGELOG section what to change
  (README.md).
- `gantry build` prints the path of `week.html` between the site pages and
  `index.html`, and exits 1 with `gantry: error: cannot render week.html:
  ...` or `gantry: error: cannot write week.html: ...` when the week view
  cannot be rendered or written; the index is then written without its
  "Week view" link and the plan file is still written
  (docs/worksite-page.md#every-site-and-the-index).
- Changelog entries are files: a change adds
  `changelog.d/<key>.<kind>.md` instead of a line under `## [Unreleased]`,
  and `python3 tools/changelog.py release <version> <date>` compiles the
  waiting files into the release's section; `check` and `preview` report
  and show what is waiting (README.md).
- `docs/requirements.md` now says to take a new requirement's ID from
  `tools/next_requirement_id.py`, claim it in the issue's body, and that the
  pull request merging second renumbers; IDs are never renumbered or reused
  once they are on `main`. `docs/requirements-format.md` defines a number as
  used once it is on the file's default branch.

## [0.1.0] — 2026-11-14

### Added

- The worksite page, one per project: the dependency network with its
  critical path, a rolling-wave zoom and a schedule across parallel
  worklanes; and the index that links every site's page (docs/worksite-page.md).
- `gantry build --config <file>`, with `--site <name>` to build one site's
  page, and `gantry portfolio --config <file>`, which checks the portfolio
  file without building (docs/config.md).
- The installation config at `config_version` 1: every data path comes from
  it, and a build reads and writes only under the roots it names
  (docs/config.md).
- The week plan: each build plans the week onto blocks, honours dependencies
  across sites, and writes `week-plan.json` (docs/week-plan.md).
- The attention estimate for each leaf, which the week plan is built on
  (docs/week-plan.md).
- The requirements file format, and the requirements trace overlay on
  worksite pages (docs/requirements-format.md, docs/worksite-page.md).
- The portfolio file: the operator's private priorities and capacity
  (docs/portfolio-file.md).
- The `WBS.md` history reader, which reads each site's planning repository;
  no page shows its answers yet (docs/wbs-history.md).
- The `/gantry:build` Claude Code plugin command, which runs the build with no
  pip install (docs/config.md).
- The public demo, built only from fictional sample projects, and its Pages
  site (docs/demo.md).
- The commit check, in CI and as an optional local hook (docs/commit-check.md).
- This plugin marketplace, the version policy and the release procedure
  (README.md).

# Gantry requirements

Gantry's own requirements, in the format of
[requirements-format.md](requirements-format.md), in namespace `gantry`. A
bare ID here means `gantry:<ID>`.

Source of truth: this file was derived once from Gantry's v1 design notes.
From now on it changes with the code, in the same pull request as the change
it describes. It is not re-derived from the notes, and the notes are not
updated from it.

IDs are never renumbered or reused once they are on `main`. A withdrawn
requirement is deleted, and its withdrawal is recorded in a prose line in its
section.

A new requirement takes the ID that `python3 tools/next_requirement_id.py <code>`
prints. The tool counts every number for that layer in this file on `main`
and in this checkout, in the bodies of open issues, and in this file in open
pull requests, the last two only when the repository's owner, a member or a
collaborator opened them. A claim edited into an issue anyone else opened is
not counted, so claim the ID in an issue one of them opened, opening one if
needed; a contributor outside those roles asks one of them to.

- Claim the ID in the issue's body as soon as it is chosen: at capture, or,
  for an issue that named none, when its plan is drafted. Write the bare ID
  or a `gantry:` ID, set off by a space or punctuation, as in
  "Claims FR-<n>."; a word joined to it by a colon reads as another
  namespace, and the tool does not count it.
- Run the tool once, when the ID is chosen. A later run counts the issue's
  own claim and prints one more.
- An issue drafted before it is filed runs the tool again at filing, since
  no other run can see a draft, and updates the claim if the number moved.
- If two pull requests still take one ID, the one that merges second
  renumbers: it updates every reference on its branch and the claim in its
  issue's body.

A use case reads verified only through a workflow test, one that walks it
end to end ([verification.md](verification.md#use-cases)). The issue that
builds a use case adds its workflow test, linked to the use case; a use
case that is not built has none, and reads unverified.

`tests/test_own_requirements.py` reads this file; keep every requirement a
top-level `- ID: text` item.

The file holds every layer but business requirements. An operator's
priorities live only in their installation's private portfolio file, and no
ID here is in another namespace.

## Terms

- **operator:** the person running a Gantry installation.
- **maintainer:** the person who makes Gantry's releases. One person may be
  both operator and maintainer, but the roles differ: an operator keeps
  their own records, and the maintainer keeps the tool working.
- **installation:** one private copy of Gantry with its own data and config.
- **release:** a version of Gantry published by the procedure in the
  README's "Versioning & releases" section: a version number, a changelog
  section, an annotated tag and a GitHub release.
- **break:** a change that makes something an existing installation depends
  on fail, as the README's "Versioning & releases" section lists it.
- **supported tool:** a program Gantry runs on, or whose files it reads,
  whose supported versions the README states: Python, git, Claude Code,
  bash and devagent.
- **site (worksite):** one project, with its planning page.
- **leaf:** a line in a project's work breakdown (`WBS.md`) with no
  children, usually one tracker issue.
- **devagent:** the Claude Code plugin whose `WBS.md` files and config
  Gantry reads.
- **requirements file:** a project's Markdown file of requirements with
  stable IDs, in the format of [requirements-format.md](requirements-format.md).
- **namespace:** the prefix that says whose requirement an ID is: a site's
  name, or the installation's namespace for business requirements.
- **trace:** the links from leaves up to the requirements they serve,
  written as a `satisfies:` meta key on the leaf; **in the trace:** a site
  whose requirements path is configured.
- **anti-goal:** an outcome that makes Gantry fail even if it works.
- **portfolio JSON:** devagent's versioned JSON of every project's plan,
  gathered from their `WBS.md` files.
- **portfolio file:** an installation's private file of the operator's
  priorities and intended shares across sites; never in this repository.
- **fire:** something that needs the operator now; **fires list:** an
  installation's private list of fires that are not yet leaves.
- **autonomy milestone:** the point at which an issue runs from start to
  finish without the operator, marked by one configurable leaf.
- **build machine:** the machine that builds an installation's pages.
- **priority (P0 to P4):** a leaf's WBS priority key, where a lower number
  is more urgent and P0 sits above P1.
- **`est`:** a leaf's WBS estimate key.
- **`h:`:** a WBS key scoring how much of the operator's attention a leaf
  needs, an integer from 0 (none) to 4 (the most).
- **qualified ID:** a requirement ID written with its namespace,
  `<namespace>:<layer code>-<n>`, for example `gantry:FR-12`.

## Business rules

These are Gantry's commitments to the people who install it. Each holds for
the latest release. None promises the maintainer's time, beyond
acknowledging a security report within seven days (BRule-6).

- BRule-1: Gantry never breaks an existing installation silently. A break
  ships only in a release whose version says so, by the README's version
  rule, and whose changelog says what broke and what an operator changes.
- BRule-2: Every user-visible change adds a line to the changelog. Every
  release is an annotated tag and a GitHub release whose notes are that
  version's changelog section.
- BRule-3: With supported tools, Gantry itself connects only to addresses
  the installation config names, and only from `gantry serve`. It answers
  only on the address `gantry serve` or `gantry machine-serve` is given. It has
  no telemetry and no update check. `gantry refresh` runs the update commands
  the config lists, which connect only where the operator points them.
  `gantry build` opens no connection, and a page loads nothing from outside
  itself. `gantry serve` listens only on the address the installation config
  names, and answers only requests addressed to it. `gantry machine-serve`
  answers readers on the one address it is given, and only requests addressed to
  it. `gantry snapshot` and `gantry machine-serve` run `claude agents --json`,
  which may connect as Claude Code does, and open no connection of their own.
  {refines: CON-3}
- BRule-4: Gantry needs no third-party Python package at run time, only the
  standard library and the supported tools.
- BRule-5: The README states Gantry's support: how it is maintained (by one
  maintainer), the platforms it supports (Linux and Windows), what these
  business rules and QA-7 promise, and what is not promised. Not promised: a
  deadline for a fix, a release cadence, backports to older releases, a
  requested feature, or any other platform.
- BRule-6: Gantry publishes a security policy for its latest release, with a
  private way to report a vulnerability that is turned on and checked at
  every release. A report is acknowledged within seven days. A security fix
  ships in a release, with a security advisory and a `Security` entry in the
  changelog.

## Use cases

- UC-1: An operator opens a site's planning page to see its dependency
  network, its critical path, the zoom, each leaf's models and the schedule.
  {needs: [FR-1, FR-2, FR-3, FR-4, FR-5, FR-7, FR-8, FR-20, FR-21, FR-24,
  FR-28, QA-5, QA-6]}
- UC-2: An operator opens the strategic page to see, across sites, where
  agent capacity and their own attention are going against their intended
  shares, each site's time thieves, the autonomy milestone and the binding
  resource. {needs: [FR-6, FR-13, FR-14, FR-15, FR-16, FR-19, FR-31]}
- UC-3: An operator opens the daily screen on a phone and sees at a glance
  whether anything is on fire and what to start warming up on today.
  {needs: [FR-9, FR-10, FR-11, FR-42, QA-1, QA-2, QA-3]}
- UC-4: An operator reads the tactical week view to see which day and which
  block each planned issue falls on. {needs: [FR-17, FR-18, FR-19, FR-26, QA-4]}
- UC-5: An operator follows the trace from a leaf to the requirements it
  serves, and from a requirement or a use case to its leaves and the work
  they wait on. {needs: [FR-20, FR-25, FR-27, FR-29, FR-30, SR-5]}
- UC-6: An operator plans Gantry's own work in Gantry, as its first site.
  {needs: [FR-23]}
- UC-7: A visitor views the public demo, which is built only from made-up
  sample data. {needs: [FR-22, CON-3]}
- UC-8: An operator records a fire that is not yet a leaf, from a phone.
  {needs: [FR-12, EI-7]}
- UC-9: An operator installs Gantry from its marketplace as a Claude Code
  plugin, builds an installation's pages with `/gantry:build`, and later
  takes a new release through the plugin's update path.
  {needs: [SR-8, QA-7, EI-10, BRule-1]}
- UC-10: An operator reviews a past week to see where its time went: on
  which machines issues were worked on, and which issues waited for an
  answer. {needs: [FR-32]}
- UC-11: An operator with several Claude sessions at work sees what each lane
  is doing, which lane needs them and why, and what it takes next.
  {needs: [FR-35, FR-41, FR-42]}

## System requirements

- SR-1: Gantry takes its sites from devagent's config and keeps no site list
  of its own. A project added there appears on the next build.
- SR-2: Gantry builds static, self-contained pages with no server-side
  application, so that a build machine can rebuild them on a schedule. The one
  exception is the live lane board (FR-41): when the installation asks for it,
  `gantry serve` draws that page on request.
- SR-3: An installation reads and writes only its own data. Every data root
  comes from the installation's config, which lives outside the repository.
  Only `gantry snapshot` and `gantry machine-serve` read without an installation
  config. They find devagent's folder and Claude Code's through the environment
  or the home folder, and read devagent's config, the state files and planning
  folders of the projects they are given, the session list that
  `claude agents --json` prints, and a part of the transcript of each session in
  that list. No other command finds either folder by itself, reads devagent's
  state files or a transcript, or starts `claude`; the others read only what an
  installation config names. They open the transcript of every listed
  session, whatever its project, since that is where the issue it works on is
  found. Of a session they find to be in a project that is not named, they give
  the state alone.
- SR-4: Gantry plans with two shared resources, agent lanes and the
  operator's attention, each of them one pool across all sites.
- SR-5: Gantry stores the requirements trace and shows it. It does not judge
  it.
- SR-6: Missing or unreadable data is shown as missing, never hidden. A leaf
  with no priority sorts as P3.
- SR-7: devagent owns the plan data, and Gantry owns what the operator sees.
  Gantry reads devagent's data rather than deriving it again.
- SR-8: Gantry runs two ways from one package: as a Claude Code plugin whose
  `/gantry:` commands run it, and as a plain command that a scheduled job
  runs without Claude.
- SR-9: Gantry reads the test evidence for requirements and shows it. It
  does not judge whether the tests are sufficient.

## Functional requirements

- FR-1: The worksite page shows the open leaves that have dependency links,
  after transitive reduction, with the critical path and each leaf's slack.
  {refines: SR-2}
- FR-2: The worksite page zooms on a rolling wave. Leaves with slack 0, P0
  and P1 leaves, work in progress and leaves starting within the horizon
  keep full boxes; the rest are sized by their estimate.
  {refines: SR-2}
- FR-3: Each leaf's thinking model and checking model are shown, read from
  the leaf when it carries them, otherwise from the estimates file.
  {refines: SR-6}
- FR-4: The worksite page shows the worklane schedule, labelled as agent
  capacity only. {refines: SR-4}
- FR-5: An estimate is read as devagent classes it, by what it measures, and
  is shown with its basis. {refines: SR-6}
- FR-6: For each site, estimates are shown against actuals. That
  calibration is what later estimates and forecasts use. {refines: SR-6}
- FR-7: An unestimated leaf takes devagent's estimate from closed work once
  one exists, read from the leaf once devagent writes estimates there. Until
  then it is scheduled at a default unit and marked unestimated, and any
  total that includes such leaves says how many. {refines: SR-6}
- FR-8: Leaves are ordered by priority, P0 to P4, a lower number more
  urgent. A priority that devagent reports as invalid is shown as reported,
  not guessed. {refines: SR-7}
- FR-9: A fire is any open leaf at P0. Gantry decides which priority is P0
  by its own match on the value as devagent reads it, even while devagent
  reports that value as invalid, and orders P0 above P1 by that match on
  any devagent, whatever devagent's `wbs order` does. The match changes
  only with this requirement. {refines: SR-7}
- FR-10: The daily screen lists fires first: open P0 leaves, stuck markers
  on open issues that are not parked, questions held for the operator on
  open issues, parked or not, and fires-list entries. It says "nothing on
  fire" only when every source was read and the page is fresh. While the
  operator must decide something that is no fire, it says so in the same
  headline. {refines: SR-6}
- FR-11: The warm-up list shows today's planned tasks in order, each with
  its site, its estimate and context from the issue's records: the
  checklist's next step and the plan's next task. {refines: SR-1}
- FR-12: The fires list is the one record the operator keeps for Gantry
  beyond devagent's. It is a private file that can be edited from a phone,
  and Gantry only reads it. {refines: SR-3}
- FR-13: For each site, the strategic page shows its open work, its intended
  share against its share of the backlog, and its share of effort once
  per-issue actuals exist. {refines: SR-4}
- FR-14: The strategic page shows five time thieves for each site, each
  derived from records: work in progress, unknown dependencies (unresolved
  and cross-site links), unplanned work (fires), conflicting priorities
  (intended share against effort share when it is complete, and against
  backlog share otherwise) and neglected work (from the history of the
  site's `WBS.md`). {refines: SR-1}
- FR-15: The autonomy milestone's status is read from the done state of one
  configurable leaf. {refines: SR-1}
- FR-16: The strategic page shows the operator's attention per finished
  issue, for each site, over time, from devagent's per-issue operator time.
  {refines: SR-4}
- FR-17: The week view lays the next working days out in days and blocks,
  using the operator capacity declared in devagent's config (EI-1) and the
  agent lanes. The operator's attention is one shared pool, and each block
  is on one site. {refines: SR-4}
- FR-18: Each leaf's need for the operator's attention comes from the first
  of these that applies: the leaf's `h:` score, then the site's measured
  ratio from devagent's actuals, then the site's declared ratio from
  devagent's config, then an estimate on the 0 to 4 scale, shown as an
  estimate. {refines: SR-4}
- FR-19: The binding pool of the planned week is shown. Once devagent's
  forecast models the operator's attention, each site's history of binding
  resources is shown beside it, labelled as history. {refines: SR-4}
- FR-20: A leaf names the requirements it serves in its `satisfies:` key.
  The worksite page shows them, lights every leaf that serves a selected
  requirement, and lights a selected use case's requirements and their
  leaves. {refines: SR-5}
- FR-21: A dependency on another site's leaf, in devagent's cross-project
  notation, is drawn as a cross-site link when that site is in the
  installation, and is reported otherwise. {refines: SR-1}
- FR-22: A demo build from the sample installation produces every view, and
  nothing else reaches the public demo. {refines: SR-3}
- FR-23: Gantry's own planning is a site like any other, and this file is
  its requirements file. {refines: SR-1}
- FR-24: Where devagent's portfolio JSON is available for a site, that
  site's plan is read from it; otherwise it is read from the site's
  `WBS.md`. {refines: SR-7}
- FR-25: For a selected requirement or use case other than a
  constraint, the worksite page shows the path to its serving work: every
  open leaf its serving leaves wait on, an order to work them in, the
  chain with the most hours and the working day the current schedule ends
  that work, labelled as agent capacity only. A path it cannot show whole
  says why. {refines: SR-4}
- FR-26: The week plan divides each day between the sites by priority
  tier (P0 work, then work in progress, then the rest) and then by the
  portfolio file's intended shares. {refines: SR-4}
- FR-27: A requirement may state a threshold and an objective, and a leaf
  may serve a requirement at objective only; a selection shows the path
  and end day of each. {refines: SR-4}
- FR-28: A leaf's details can be read and kept in view from either the
  network or the schedule, by pointer, keyboard and touch, at desktop and
  phone width. {refines: SR-2}
- FR-29: A test names the requirements it verifies inside its results file:
  a testcase property named `verifies`, or a `[verifies: ...]` group that
  ends the test's name, each holding full IDs. {refines: SR-9}
- FR-30: For each site, the results files the installation config names
  are read: each test's outcome and links, when the run was made and its
  commit. A file that cannot be read, holds a DTD or an entity declaration,
  or is over 64 MiB is reported and yields nothing, as is one that holds
  more than 100,000 tests, 4,000,000 characters or 100,000 IDs, or more than
  what is left of the build's budget of 400,000 tests, 12,000,000 characters
  and 400,000 IDs. A failure message, captured output and a host name are
  never kept. {refines: SR-9}
- FR-31: The strategic page shows the agent's time, the operator's time
  and the tokens per finished issue, and the shares of the agent's busy
  time spent on tests, CI and the model, and the Fable share of the tokens,
  for each site and across sites, week by week, from devagent's per-issue
  actuals. {refines: SR-4}
- FR-32: The look-back page shows one stretch of past time from devagent's
  per-issue actuals: on each machine and site, when issues were worked on,
  and for each issue that finished, its phases, its waits for the operator
  and its parked time. What was not measured is said. {refines: SR-4}
- FR-33: `gantry snapshot` writes one machine's live snapshot (EI-12) for the
  projects it is given. It names each part it could not read, changes nothing
  itself, ends within its time limit and, unless it is killed, leaves no
  process it started behind. {refines: SR-3}
- FR-34: `gantry snapshot` says of each listed session whether it works, needs
  the operator, waits for its own background job or is idle, and `unknown`
  when it cannot tell. It takes no command from a transcript. {refines: SR-6}
- FR-35: The lane board shows one row for each lane of the operator's lane
  plan (EI-13): its state in words with the reason, its open issues in order,
  and an arrow to each issue in another lane that waits for one of them. It
  shows each machine's health in words (EI-16). The lanes that need the
  operator, and those whose machine is down, stand out most. A lane whose state
  rests on a snapshot that is no longer current says so. {refines: SR-7}
- FR-39: `gantry machine-serve` answers readers on the one address it is given
  with one machine's live snapshot (EI-12), of the projects its command line
  names. It answers only requests addressed to it, has no login, and lets no
  request choose what is reported. Several readers at once cost one snapshot, and
  stopping it ends the snapshot it was taking. {refines: SR-3}
- FR-40: `gantry machine-serve` also gives a monitoring system counts from that
  snapshot (EI-15): how many sessions are in each state, how many questions are
  held, and whether the records could be read. It gives no text of the snapshot
  and no 0 for what the snapshot names as not read: such a count is left out, and
  a session whose state could not be told counts as `unknown`. {refines: SR-6}
- FR-41: When the installation asks for it, `gantry serve` draws the lane board
  on request, from what the configured machines and Prometheus answer then and
  the planning data of the last build. Readers at the same time share one
  drawing, and an open page keeps itself current. When the page cannot be drawn,
  the reader gets the page of the last build with the reason. {refines: SR-7}
- FR-42: Below its fires, the daily page lists what the operator must do now:
  first what waits for a decision, then what one command settles, then what an
  idle lane can start. Each item says why it is there, since when and on which
  machine, and gives the commands that act on that issue and on no other. The
  page says "nothing needs you" only when every configured machine was read, is
  current and left nothing unknown; otherwise it names what it could not
  confirm. {refines: SR-6}

In FR-17, "(EI-1)" is a reference, not a link. A requirement refines one
target, and FR-17 refines SR-4.

## Quality attributes

- QA-1: On a phone, the daily screen's first view, without scrolling,
  answers both questions of UC-3.
- QA-2: A fire appears on the served daily page within one refresh interval
  (by default 15 minutes) of its record being pushed to the copy the refresh
  job pulls from, or, for a fires list the build reads in place, of its being
  saved. A page already open shows it at its next self-reload, up to one
  interval later.
- QA-3: A page shows when it was built. Past two refresh intervals, or when
  a source could not be read, it says so and never says "nothing on fire":
  it fails closed.
- QA-4: The same inputs and the same as-of date give the same plan and the
  same pages, apart from the build stamp.
- QA-5: Text taken from records is shown as text, never as markup, and a
  page loads nothing from outside itself.
- QA-6: The daily screen works at phone width and on a touch screen.
- QA-7: Gantry works on the latest release of each supported tool and on
  every version back to the oldest the README names for it. For each tool
  the README states its oldest supported version, or that none is stated
  yet, and how each end is checked. Until an oldest version is stated, only
  the latest release is supported; that moves with each upstream release
  and is not a break. Once stated, raising it is a break. Gantry drops a
  Python version only after Python's own support for it has ended, and only
  in a release that says so, as a break; the README names the date the
  oldest supported Python's support is scheduled to end. A failure on a
  tool's latest release is a defect, fixed in a release under the version
  rule. Gantry's full function needs devagent's latest release: on an older
  supported devagent, every page builds, and what needs a newer devagent
  contract is shown as missing (SR-6). A new feature that needs a newer
  devagent contract is not a break.

QA-1 names UC-3 in its text and refines nothing. The link is the use
case's own: UC-3 needs QA-1.

## External interfaces

- EI-1: devagent's `WBS.md` files and its config, and its state files: which
  issues are active or parked, their worktrees, and the recorded dependencies.
- EI-2: devagent's versioned portfolio JSON. An unknown major version is an
  error.
- EI-3: The estimates file, a dated snapshot of effort, model tiers and
  flags (no hours, #13), in a format Gantry defines
  ([the rules](worksite-page.md#the-estimates-file)), so a change to that
  format follows Gantry's version rule.
- EI-4: devagent's per-issue records: stuck markers, the checklist's next
  step and log, and the plan's next task, read through one named adapter.
  The live snapshot's writer alone copies two of the files, the checklist and
  the stuck marker, without parsing them.
  Each is read as the build machine can read it; how per-machine state
  reaches that machine is EI-12.
- EI-5: devagent's per-issue actuals: agent time, operator time and tokens,
  and how busy time and tokens divide.
  Each is read as the build machine can read it; how per-machine state
  reaches that machine is not specified here.
- EI-6: The history of a planning repository's `WBS.md`.
- EI-7: The installation's fires list, which is private and can be edited
  from a phone.
- EI-8: A phone browser.
- EI-9: The installation's private portfolio file: the operator's intended
  shares across sites.
- EI-10: Claude Code's plugin and marketplace manifests,
  `.claude-plugin/plugin.json` and `.claude-plugin/marketplace.json`.
  `plugin.json` carries the version, and the marketplace entry carries
  none.
- EI-11: A project's test results files: JUnit XML that the project's own
  test runs write. Gantry reads them and runs no test.
- EI-12: The live snapshot: one machine at one moment, its Claude sessions
  and its devagent records, as versioned JSON in a format Gantry defines
  ([the format](live-snapshot.md)). It comes from a file or from an address,
  as the installation config says. An unknown version is reported, never
  guessed at.
- EI-13: The installation's private lane plan: which lanes the operator runs,
  on which machines, and which issues each takes in which order, in a format
  Gantry defines ([the format](lane-plan.md)). A bad entry is named, and never
  hides the lanes that can be read.
- EI-14: Claude Code's session list, `claude agents --json`, and its
  transcripts. The transcripts are no promised interface: one module knows
  their format, and skips a line it does not understand
  ([what is taken from them](live-snapshot.md#what-a-transcript-tells)).
- EI-15: The machine service's metrics: their names and their one label, `state`,
  in Prometheus's text format ([the metrics](machine-service.md#the-metrics)).
  Gantry defines the names, so a change to one follows Gantry's version rule.
- EI-16: The installation's Prometheus server: the answers of its instant
  query to the queries Gantry defines, over the metrics of node_exporter and
  windows_exporter ([the queries](machine-health.md#the-queries)). They come from the server
  or from a file, as the installation config says. An answer that cannot be
  read makes a machine's health unknown, never good.

## Constraints

- CON-1: No site and no page needs upkeep of its own. Every number Gantry
  shows comes from records kept as a side effect of the work, and keeping
  the pages true takes no maintenance session. Keeping Gantry itself working
  on current tools is the maintainer's job, delivered in releases (QA-7).
  An operator's part is taking a release, and following its changelog when
  it is a break (BRule-1).
- CON-2: Gantry asks for no more data entry than paper would. A layer is
  derived from an existing record or written once, and the operator is never
  asked to backfill one.
- CON-3: Gantry never exposes personal data publicly. The public repository
  holds only the tool, its docs and made-up sample data, and pages built
  from real data are served only privately.
- CON-4: Gantry is not a dashboard nobody acts on. It must still be used to
  plan in a firefighting week.
- CON-5: Gantry never moves issues out of devagent.

CON-1, CON-4 and CON-5 are anti-goals that every leaf honours and no leaf
serves.

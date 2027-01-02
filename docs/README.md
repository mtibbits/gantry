# Gantry documentation

One line per document. The repository's README says which views exist today
and how to try the demo.

- [config.md](config.md): the installation config reference, every key, the
  roots a build may read and write, supported platforms and the Claude Code
  plugin.
- [concepts.md](concepts.md): the ideas behind Gantry, for a public reader.
- [worksite-page.md](worksite-page.md): how Gantry reads a site from devagent's portfolio JSON,
  what it reports, and what the worksite page and the index show.
- [strategic-page.md](strategic-page.md): the strategic page, each site's
  intended share against its backlog share under the requirements it serves,
  each site's five time thieves, its effort share and attention per finished
  issue from devagent's actuals, its agent time, operator time and tokens per
  finished issue week by week and how busy time and tokens divide, the
  autonomy milestone and the binding resource, and what it adds to the index.
- [rtm.md](rtm.md): the requirements traceability matrix, `rtm.html` and
  its spreadsheet copy `rtm.csv`: every requirement, what serves it and
  what verifies it, with the gaps filterable.
- [requirements-format.md](requirements-format.md): the requirements file
  format, its layers and IDs, and what its reader reports.
- [requirements.md](requirements.md): Gantry's own requirements, in that
  format.
- [verification.md](verification.md): how a test names the requirements it
  verifies inside a JUnit XML results file, the `verification` key, what
  the results reader reads, refuses and reports, and the rules that decide
  each requirement's verification state.
- [portfolio-file.md](portfolio-file.md): the portfolio file, the operator's
  private priorities and capacity, and how `gantry portfolio` checks it.
- [fires-list.md](fires-list.md): the fires list, the operator's private
  list of fires that are not leaves yet, its entries and how they end, and
  how `gantry fires` checks it.
- [refresh-and-serve.md](refresh-and-serve.md): the refresh job, `gantry
  refresh`, and the page server, `gantry serve`: what one run does, the
  refresh folder, the update record, its exit codes, scheduling it, the
  update list, serving the pages, the live lane board, starting the server at
  boot, who can reach the pages, setting up the live lane board and
  first-day failures.
- [daily-screen.md](daily-screen.md): the daily screen: the fires every
  full build collects across sites, what each status means, the `fires:` line
  the build prints, and the page, `daily.html`: what it shows, what stops
  it from confirming that nothing is on fire, and how an open page checks its
  age and reloads itself.
- [week-plan.md](week-plan.md): how Gantry estimates each leaf's attention
  need, how the build plans the week from the portfolio file's capacity or
  the capacity devagent's config declares, what `week-plan.json` holds and
  what the week view page shows.
- [look-back.md](look-back.md): how Gantry works out one week from devagent's
  records: which issues finished, on which machine and in which phases, when
  each was worked on or waited, and what was not measured; the page that
  draws it; and the pages of the last weeks that a full build writes and links.
- [live-snapshot.md](live-snapshot.md): the live snapshot, one machine
  described at one moment: its format, how one is fetched from an address,
  what the reader accepts, refuses and reports, whether an issue's records
  come from a machine or the planning repository, how `gantry snapshot`
  writes one, and what it takes from a session's transcript.
- [machine-service.md](machine-service.md): `gantry machine-serve`, which answers
  readers on a private network with one machine's live snapshot: what it
  answers, its flags, its metrics for Prometheus, who can reach it, starting it
  at boot, stopping it, its exit codes and its limits.
- [machine-health.md](machine-health.md): each machine's health from the
  installation's Prometheus server: how to name the server and label the
  machines, what each health means and how it is decided, the limits, every
  query, and the exporter releases that were tested.
- [lane-plan.md](lane-plan.md): the lane plan, the operator's file of lanes
  and the issues each takes: its format, and what the reader leaves out, keeps
  and reports.
- [lane-board.md](lane-board.md): how each lane's state, its next issue and
  what needs the operator are decided, the one plain value that the lane
  board is drawn from, and what each word on its page means.
- [wbs-history.md](wbs-history.md): how Gantry reads a site's `WBS.md` history
  from its planning repository, and the sample history it is tested on.
- [devagent-formats.md](devagent-formats.md): devagent's per-issue records
  (STUCK markers, checklists, plans) that Gantry reads, the devagent source
  lines and pinned release each mirrors, and the contract test that pins them;
  and the capacity declaration in devagent's config, its keys, the rule
  strings Gantry mirrors and the test that holds Gantry to devagent's reader;
  and devagent's state and dependency files.
- [demo.md](demo.md): the public demo built from the fictional samples, how it
  is checked, and how its Pages deploy is guarded.
- [commit-check.md](commit-check.md): the commit check that checks what is
  committed here for real pages, configs, lane plans, snapshots, local paths and
  private names, and what it can and cannot catch.
- [runner-suite.md](runner-suite.md): how a locked-down Linux host with no
  network runs the whole test suite: the directory an administrator fills, the
  command and its exit codes, the host's entry for it, the skips it allows, and
  what to do after a pin change.
- [page-safety.md](page-safety.md): how a page's tests check it is safe to
  open, with no injected markup and nothing loaded from outside it.

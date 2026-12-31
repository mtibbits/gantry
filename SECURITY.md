# Security policy

Gantry is a Python standard-library program, a Claude Code plugin command and
a launcher script. It reads an operator's private planning records and writes
static HTML pages from them, and `gantry refresh`, the scheduled job, runs the
update programs the installation config lists. It holds no credentials. With a
supported git (see the README's Support section), Gantry itself connects only
to addresses the installation config names, and only from `gantry serve`. It
answers only on the address `gantry serve` or `gantry machine-serve` is given.
It has no telemetry and no update check. `gantry refresh` runs the update
commands the config lists, which connect only where the operator points them.
`gantry serve` listens only on the address the installation config names, and
answers only requests addressed to it. `gantry machine-serve` answers readers
on the one address it is given, and only requests addressed to it. `gantry
snapshot` and `gantry machine-serve` run `claude agents --json`, which may
connect as Claude Code does, and open no connection of their own. The data it
guards is the operator's own: what is in their records, and which projects
they run. That is the surface this policy covers.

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

## Supported versions

Only the latest release is supported. Releases are semver tags cut from
`main` (`claude plugin marketplace update gantry`, then
`claude plugin update gantry@gantry`, picks up the next one). There are no
release branches, and fixes are not backported. A report against an older
release or commit is welcome, but the fix lands on `main` and ships in the
next release, and the remedy is to update.

## Reporting a vulnerability

Use GitHub's private vulnerability reporting: open the repository's
**Security** tab and choose **Report a vulnerability**. Only you and the
maintainer see the report until its advisory is published, and GitHub
notifies the maintainer directly.

Please do not open a public issue for anything exploitable. Do not put real
planning records, configs, pages, project names or other private data in a
report. A description of the path (which input, which command, what it
reaches) is enough, and a reproduction built from made-up data, like the
samples under `samples/`, is ideal.

There is no security email address. For now, only collaborators can open
issues on this repository, so the Security tab is the one route for a
report.

## What is in scope

- **Record text becoming markup.** Anything that lets text from a record
  (a `WBS.md` line, a per-issue record, a fires-list entry, a requirements
  file or the portfolio file) run as script or markup in a page Gantry
  writes, or lets such a page load anything from outside itself
  ([docs/page-safety.md](docs/page-safety.md)).
- **File access outside the configured roots.** Anything that lets a config
  value, a link or a record make Gantry read or write outside the roots an
  installation config names, or read a git repository the config does not
  point it at
  ([docs/config.md](docs/config.md#where-a-build-may-read-and-write)). So does
  anything that makes `gantry snapshot` or `gantry machine-serve` change a file,
  open a file of a project it was not given (the transcripts of listed sessions
  aside), or give more of one than a session's state, the name and issue number in a
  recorded dependency, and the cases that its page states under
  [Limits](docs/live-snapshot.md#limits). So does anything that makes another
  command read what only those two may, and anything that brings a
  transcript's text into a session that has a state only, into
  `stopped_before` or into a reason in `not_read`.
- **Private data reaching the public.** Anything that lets real data into
  this repository or its Pages site: the demo build reading outside the
  samples, or a gap in the commit check
  ([docs/commit-check.md](docs/commit-check.md)). Finding personal data
  already in the repository or on the Pages site counts too: report it
  privately, and do not quote it in a public issue.
- **Data crossing installations.** Anything that makes one installation's
  pages show another installation's data.
- **The plugin running the wrong code.** Anything that makes `/gantry:build`
  run a `gantry` package other than the installed plugin's, or widens the
  `allowed-tools` grant in `commands/build.md`.
- **Network use.** With supported tools, anything that makes a Gantry command
  connect to an address the installation config does not name, and anything
  that makes a command other than `gantry serve` open a connection of its own,
  and anything that makes a command other than `gantry serve` and
  `gantry machine-serve` listen for one, except as the next two items set out for
  those two. What `claude` itself connects to, when `gantry snapshot` or
  `gantry machine-serve` starts it, is Claude Code's.
- **The page server.** Anything that makes `gantry serve` listen on an
  address the installation config does not name, answer a request whose
  `Host` it should refuse, serve anything but a file of the live build or
  [the lane board it draws](docs/refresh-and-serve.md#the-live-lane-board), serve
  the private file `live-data.json`, or let a request choose what it connects to
  ([docs/refresh-and-serve.md](docs/refresh-and-serve.md#serving-the-pages)).
- **The machine service.** Anything that makes `gantry machine-serve` listen on
  another address than the one it is given, answer a request whose `Host` it
  should refuse, answer anything but `/snapshot.json` and `/metrics`, put any text
  of a snapshot in the metrics, let a request change what is reported, or print
  text of a snapshot
  ([The machine service](#the-machine-service)).

## The machine service

`gantry machine-serve` answers `/snapshot.json` with what `gantry snapshot`
prints: session names, what sessions said, checklists and STUCK files. `/metrics`
gives a Prometheus server counts from that, and none of its text. The service has
no login, and it speaks plain HTTP. Whoever can reach its port can read all of
it, other users of the same machine included. That is by design, and not a
vulnerability.

So the operator must run it only on a private network that encrypts traffic, and
let only the reading server and the Prometheus server reach the port. The
Prometheus server can then read `/snapshot.json` too: both are on one port, and
`/metrics` only keeps the text out of what it collects. On a machine shared with
people who must not read this, they must not run it.
[docs/machine-service.md](docs/machine-service.md#who-can-reach-it) says how.

## What is out of scope

- Claude Code itself, the Claude model and the plugin marketplace
  mechanism. Report those to Anthropic through its own security channel.
- devagent, whose files Gantry reads. It has its own security policy.
- Python, git, browsers, GitHub and GitHub Pages.
- The private network an operator serves their pages on, or runs the machine
  service on (who can reach it, its proxy, its access rules), and choices they
  make in their own installation config, such as pointing a root at a shared
  folder.
- What an operator's own records say.

## What to expect

Gantry has one maintainer. A report is acknowledged within seven days.
After that, the fix is best effort, ranked by whether the issue can expose
private data or run code. The fix ships in a release, with a GitHub
security advisory and a `Security` entry in [CHANGELOG.md](CHANGELOG.md).
You will be told when the fix is released and, if you want, credited in
the advisory.

## Good-faith research

Testing against your own installation and made-up data is welcome and will
not be treated as a violation. Please do not test against other people's
installations, pages or repositories.

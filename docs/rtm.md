# The requirements traceability matrix

Every full build (`gantry build --config FILE`, never `--site`) writes the
requirements traceability matrix: `<output_dir>/rtm.html`, titled
"Requirements traceability matrix", and its spreadsheet copy
`<output_dir>/rtm.csv`. The page shows one row per requirement of every
site in the trace, with the leaves that serve it and the tests that verify
it, a second table of leaves, and filters that hide rows. Both files are
drawn from what the build already holds: the trace
([worksite-page.md](worksite-page.md#reading-the-trace)) and the
verification states ([verification.md](verification.md#verification-state)).
Gantry computes nothing new for them.

The index links the page under its view links, after the strategic page
([worksite-page.md](worksite-page.md#the-index)). The page links the CSV
("Download as CSV").

## The requirements table

A site is in the trace when its config table names a `requirements` file
([config.md](config.md)). Each such site has its own section, in config
order, headed by its name. Its rows are its requirements, by layer (business
rules, use cases, system requirements, functional requirements, quality
attributes, external interfaces, constraints) and then by number. Business requirements
have no rows, and their text is never shown: a business requirement
appears only as its ID.

An ID is always written with its site, as `lighthouse:FR-2`. The columns:

- **ID**, **Requirement**: the ID and its text.
- **Needed by**: the use cases whose `needs:` list names it, on any site.
- **Refines**, **Refined by**: what it refines, and what refines it.
- **Serving leaves**: every leaf that serves it, on its own site first and
  then on every other site in config order, each as
  `<site> <issue>: <title> (<state>, <how>)`, where `<how>` is `direct`
  (the leaf names it) or `indirect` (the leaf names something that refines
  it or that a use case needs). A leaf on a site whose page was built links
  to its box there. These are the leaves the worksite page counts (#21).
- **Served**: `served` when a leaf serves it. A constraint no leaf serves
  reads `no serving leaf (a constraint)`; a constraint is never a gap.
  Otherwise, when some site's leaves could not be read, it reads
  `unknown: <sites> not read`, since a leaf there may serve it; when every
  site was read, `unserved`. The column's head is `Served`, or
  `Served (not counted: <sites>)` when sites were not read.
- **Tests**: every test naming it, as
  `<name> [<classname>] (<file>, <outcome>, run <time>, commit <commit>)`,
  leaving out a part with nothing to say. `<file>` is the results file's
  label (`site.<name>.verification[<n>]`), never its path. The time is
  followed by ` (no zone)` when the file's timestamp had no time zone, and
  by ` (file time)` when it is the file's modification time. A classname or
  name longer than 200 characters is shown as its first 200 and `...`.
- **Verification**: `failing`, `verified`, `results not read` or
  `unverified` ([the rules](verification.md#verification-state)).
- **Notes**, **Below it**: the state's notes, and the states of what sits
  below it.

When the verification states could not be decided, every row reads
`not decided`, with no tests, notes or what is below it, and the page says
`verification states not decided: <reason>`. A requirement the decision did
not reach reads `not decided` too. Gantry never shows a state it did not
decide.

A site in the trace whose requirements file could not be read keeps its
section, with no row, headed by `requirements file not read: <reason>`. A
site whose file was read but holds no requirement reads
`no requirement was read from its requirements file`. When the reader
reported entries for a site's file (a malformed or misplaced item, a
duplicate ID, a link that names nothing, a `refines:` cycle; see
[requirements-format.md](requirements-format.md)), the section reads
`its requirements file has <count>: a line the reader dropped has no row; the site's page lists them`,
linked to the site's page, where `<count>` is `1 report entry` or
`N report entries`. When the site's page was not built it reads
`its requirements file has <count>: a line the reader dropped has no row; the site was not built`.
When no site is in the trace, the page says
`This installation has no requirements: no site is in the trace.`

### Failing tests that name no requirement

A failed or errored test whose links name IDs, but no requirement that
takes a state, is drawn as a row after its site's requirement rows: its IDs,
the text `names no requirement that takes a verification state`, the test,
and the state `failing`. A failed test listed because a link of it was not
read whole, with no ID left, is drawn the same way with an empty ID cell.
A site outside the trace holding such tests gets a
section of only these rows. A site with no requirement row whose results
hold errored tests with no link at all (a collection error) gets one row
saying how many, also `failing`. So every failing outcome has a row.

## The leaf table

Below the requirements, one row per leaf that names a requirement
(`satisfies:`) and per untraced leaf, on every site that was read, in config
order and then WBS order. The columns are **Site**, **Issue**, **Title**,
**State** and **Requirements**: each ID the leaf names with its state, as
`lighthouse:FR-2 (failing)`; a business requirement's ID alone; an ID that
names no requirement as `<ID> (names no requirement)`, or as
`<ID> (its file was not read)` when the requirements file or portfolio file
that would define it could not be read. An untraced leaf's row reads
`untraced`, after any such IDs. When sites could not be read, a line above the table
says `leaves of <sites> not read: they are not listed`.

## Results files not read

Above the tables: the label of each results file that could not be read;
`every results file was read` when all were; `no results file is configured`
when no site has a `verification` key; or the not-decided line.

## The filters

With scripts on, a site select ("All sites", then every site with a section
or a leaf row, in config order) acts on both tables. The requirement
filters are All, Unserved, Unverified, Failing and Results not read; the
leaf filters are All and Untraced. Each button shows how many rows it would
show for the chosen site. Unserved shows the rows that read `unserved` or
`unknown`. When the states are not decided, Unverified, Failing and Results
not read are disabled. A filter only hides rows: it never hides a section's
heading or its lines about the site's requirements file, and it never changes the
data. With scripts off, the controls are hidden and every row is shown.

## The CSV

`rtm.csv` holds one requirement per row, in the page's order, under this
header:

```text
ID,Requirement,Needed by,Refines,Refined by,Serving leaves,Served,Tests,Verification,Notes,Below it,Failing tests naming no requirement,Unread results files
```

The columns are the page's, with lists joined by `; `, then two counts
over the whole installation, the same on every row: the failing tests that
name no requirement, and the results files not read. Both read
`not decided` when the states were not decided, as the Verification column
does. A row of the sample:

```text
lighthouse:FR-2,"The log lists the checks of the last thirty nights, newest first.",,,,"quarry Issue-3: Grade the road (pending, direct)",served,"test_the_log_lists_thirty_nights [tests.test_lamp_log] (site.lighthouse.verification[1], failed, run 2026-01-19T08:00:00+00:00)",failing,,,0,1
```

The installation facts (the results files not read, the sites not read and
the failing tests naming no requirement) are on the page; they reach the
CSV only on requirement rows. With no site in the trace, the CSV is the
header row alone.

The file is UTF-8 with a byte-order mark, its records end CRLF, and a cell
is quoted only when it must be (RFC 4180). A cell is prefixed with `'` when
its first character is a tab or a carriage return, or when its first
character other than spaces is `=`, `+`, `-` or `@`, so a spreadsheet reads
it as text and never as a formula. Every cell passes this rule, the
header's too.

## What is never shown

A file's path, a results file's failure messages, `system-out`,
`system-err`, `hostname` or a testcase's `file` attribute, and a business
requirement's text. Every value from a file is escaped on the page.

## When it cannot be built

When the matrix cannot be made or written, the build prints
`gantry: warning: RTM not built: <reason>` on stderr, where `<reason>` is
`cannot render rtm.html: <type>: <message>` (or without the message when it
is empty) or `cannot write <file>: <why>` for `rtm.csv` or `rtm.html`. The
CSV is written first, so a new page never links an old CSV. The index shows
`RTM not built: <reason>` with no link in place of the matrix's link in its
list of views; the [navigation bar](worksite-page.md#the-navigation-bar)
still links a matrix that rendered and could not be written. When
`rtm.csv` cannot be written, neither path is printed and both files an
earlier build left are kept (on Windows, an `rtm.csv` open in a spreadsheet
can block the write). When only `rtm.html` cannot be written,
`rtm.csv` is already the new one and its path is printed; an `rtm.html` an
earlier build left is kept, and its CSV link now opens the new CSV. The exit code is
unchanged. Nothing is attempted when the output folder cannot be made. With
`--output-dir`, the warning names the flag where the reason would name
`output_dir`; the index's copy of the reason keeps the key's name,
`output_dir`.

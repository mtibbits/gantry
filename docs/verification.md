# Test results and verification links

A project's own tests already show whether a requirement works. Gantry reads
that evidence from the results files the project's test runs write, in JUnit
XML, which pytest, bats, Node's test runner and most other frameworks can
write. A test names the requirement IDs it verifies inside that file, so
Gantry needs no parser per framework and runs nothing: it reads each test's
outcome and its links, and reports what it cannot read. Gantry shows that
evidence; it does not judge whether the tests are enough.

A build reads each site's files once per run and decides each
requirement's verification state from the links
([Verification state](#verification-state)). The requirements traceability
matrix shows each state, its tests and its notes ([rtm.md](rtm.md)); each
worksite page shows its site's states, linked tests and verification report
([worksite-page.md](worksite-page.md#reading-the-trace), #74).

<!-- Editor note: the sections below keep this order: The config key, Linking
a test, pytest, bats, Reading, Run facts, Refusals, Memory, What is not kept,
The reader's report, Verification state. tests/test_verification.py,
tests/test_verification_state.py, tests/test_results_budget.py and
tests/test_results_memory.py read several of them by heading, and
tests/test_verification.py runs the first python fence under "## pytest"
verbatim: no python fence may come before it. -->

## The config key

A site names its results files with the `verification` key of its
`[site.<name>]` table in the installation config
([the keys](config.md#keys)): one path, or a list of paths.

```text
[site.lighthouse]
verification = ["lighthouse/results-pytest.xml", "lighthouse/results-bats.xml"]

[site.orchard]
verification = "orchard/results-pytest.xml"
```

- Each path resolves like the config's other paths, against the config's
  folder, and each is a read-only file root: Gantry may read that one file
  and nothing beside it ([roots](config.md#where-a-build-may-read-and-write)).
- Pages and reports name a results file by its site and key, never by its
  path: `site.orchard.verification` for one path, and
  `site.lighthouse.verification[1]`, `site.lighthouse.verification[2]` for a
  list's entries, counted from 1.
- A list is not empty, holds at most 64 paths, and names no file twice (two
  spellings of one file count as one); the config is refused otherwise.
- Absent, the site has no results. A results file that does not exist is
  reported, not refused: it is the file a later run will write.

## Linking a test

A test names the requirements it verifies with full IDs,
`<namespace>:<code>-<n>` such as `gantry:FR-12`, the grammar of
[requirements files](requirements-format.md). A bare `FR-12`, or a number
with a leading zero, is not read. It names them in one of two ways, or both:

- **A property.** A testcase property named `verifies`, whose value lists
  the IDs separated by commas or whitespace. pytest writes one with the
  hooks shown under [pytest](#pytest).

  ```text
  <testcase classname="tests.test_lamp" name="test_lit">
    <properties><property name="verifies" value="gantry:FR-12 gantry:UC-2"/></properties>
  </testcase>
  ```

- **A name suffix.** A `[verifies: <IDs>]` group at the very end of the
  test's name, the IDs separated by commas with optional spaces. bats, which
  writes no properties, uses this ([bats](#bats)).

  ```text
  <testcase classname="lamp.bats" name="the lamp is lit [verifies: gantry:FR-12, gantry:UC-2]"/>
  ```

  Only a trailing group whose key is exactly `verifies` is a link, and
  Gantry shows the name without it (`the lamp is lit`). Any other bracket
  group, such as pytest's parameter ID in `test_x[a-b]`, is part of the
  name. A group that, after any leading space and in any case, starts
  with `verifies` and then a space, `=` or `:` is a near miss: it is not
  read and is reported, and the name is kept as written. Near misses are
  `[Verifies: a:FR-1]`, `[ verifies: a:FR-1]`, `[verifies a:FR-1]` and
  `[verifies=a:FR-1]`, and, reported as a group with no colon after
  `verifies`, `[verifies a]`. A descriptive pytest ID such as
  `[verifies the cookie is set]` is reported too: the report is advisory,
  so the rare false alarm costs one entry. `[verifies]`, `[verifies-1]`,
  `[verifiesx]` and `[verification]` are plain names. An empty
  `[verifies:]` is reported as naming no ID.

A testcase that carries both has their IDs merged, each once, first seen
first. One testcase keeps at most 256 IDs; past that the rest are not read
and the link is reported. An entry that is not a full ID is reported and
dropped; the valid IDs beside it are kept. An ID may be up to 200 characters
long; a longer entry is reported as too long, and the report shows its first
80 characters. An ID that is read is kept whole: it is not cut, and a page
that shows it escapes it.

## pytest

pytest writes JUnit XML with `--junitxml <file>`, and writes a test's
`user_properties` as testcase properties. These two hooks, in the
project's `conftest.py`, register a `verifies` mark and write its IDs as
the `verifies` property:

<!-- tests/test_verification.py runs this fence verbatim
(test_doc_snippet_links_a_real_pytest_run); edit them together. -->

```python
def pytest_configure(config):
    config.addinivalue_line("markers", "verifies(*ids): the requirement IDs this test verifies")


def pytest_collection_modifyitems(items):
    for item in items:
        ids = [str(arg) for mark in item.iter_markers(name="verifies") for arg in mark.args]
        if ids:
            item.user_properties.append(("verifies", " ".join(ids)))
```

A test then names the requirements it verifies with the mark:

```python
@pytest.mark.verifies("gantry:FR-12", "gantry:UC-2")
def test_lamp_is_lit():
    ...
```

and the run writes the results file, for example
`pytest --junitxml results-pytest.xml`.

- The first hook registers the mark, so `--strict-markers` accepts it.
- A class's mark and its test's are both written: a test inside a marked
  class carries the IDs of both.
- Each parametrized case carries the link.
- A test that fails and then errors in teardown is written as two
  entries; Gantry reads them as one errored test. Before pytest 7.4 only
  the teardown error's entry carries the link; Gantry reads that pair the
  same way.
- Before pytest 8.3, pytest writes its `timestamp` with no zone, in the
  local time of the machine that ran it. Gantry reads a timestamp with no
  zone as UTC (see [Run facts](#run-facts)), so such a run's time is off
  by that machine's offset from UTC.

Probed on pytest 7.0.1 and 9.1.1, and these two differences on each minor
release from 7.0 to 8.4.

## bats

bats writes no properties, so a bats test names its IDs in the
`[verifies: ...]` suffix of its name:

```text
@test "the lamp is lit [verifies: lighthouse:FR-1]" {
  [ "$(lamp state)" = lit ]
}
```

`bats --report-formatter junit --output <dir>` writes the results file,
`report.xml`, into `<dir>`. A bats timestamp has no zone and is in UTC,
which is how Gantry reads it. Probed on bats 1.14.0.

## Reading

Gantry reads each results file with the standard library's expat parser
and no other: it needs no package, and nothing in the file is expanded or
fetched. A file is JUnit XML when its root element is `<testsuites>` or
`<testsuite>`.

- Every `<testcase>` is read, at any depth: directly under `<testsuites>`,
  as Node's reporter writes it, or inside nested `<testsuite>` elements.
  A testcase's `classname` and `name` are read as written (empty when
  absent).
- A testcase's outcome comes from its own children: `errored` with an
  `<error>`, `failed` with a `<failure>`, `skipped` with a `<skipped>`, and
  `passed` with none of them. When it has more than one, the worst wins, in
  that order.
- A `verifies` property counts only in the testcase's own `<properties>`.
- Within one file, entries with the same `classname` and `name` are one
  test, as pytest writes a test that fails and then errors in teardown.
  When a testcase carries a `file` attribute, that joins its identity too:
  Node's reporter writes `classname="test"` on every testcase, so two
  same-named tests in two source files stay two tests. Nothing merges
  across files: one test in two files is two results.
- A test read from several entries has the worst outcome among them and
  every ID any of them names, first seen first.
- The file's own encoding declaration is ignored: the bytes must be UTF-8,
  with or without a byte-order mark.

## Run facts

Each file read gives the facts of the run that wrote it:

- **When.** The earliest `timestamp` on any `<testsuites>` or `<testsuite>`
  element, as written. One with a zone offset is a `timestamp`; one with no
  zone is a `timestamp_no_zone`, compared as UTC. That is right for bats,
  which writes its timestamp that way, in UTC; pytest before 8.3 writes
  local time with no zone ([pytest](#pytest)). A timestamp is read only in
  the extended calendar form pytest and bats write, such as
  `2026-01-19T08:00:00+00:00`: ASCII digits, a `T` or a space between the
  date and the time, optional seconds with any fraction, and an optional
  `Z`, `+hh`, `+hhmm` or `+hh:mm` zone; and only when it is a real date and
  time (no month 13). Any other value, such as a week date or a date
  alone, is skipped. With no timestamp read, the file's modification time
  in UTC, a `file_mtime`.
- **Commit.** A `commit` property in the `<properties>` of a `<testsuites>`
  or `<testsuite>` element, the first that is kept, as written with
  surrounding spaces removed. pytest writes one with
  `record_testsuite_property("commit", ...)` in a session fixture; bats
  cannot write properties. A value longer than 200 characters, or holding a
  character that is not printable (a control or format character, or a
  separator other than a space), is not kept.

## Refusals

A results file is reported as `results_unreadable`, and nothing else is read
from it, when it:

- does not exist, is not a file, cannot be read, or is not UTF-8;
- is larger than 64 MiB (refused from its size; when the size cannot be
  read, Gantry reads no more than one byte past the limit);
- is not well-formed XML; the report names the parser's reason, line and
  column;
- holds a DTD or an entity declaration: the parse stops at the DTD, before
  any entity is declared or expanded;
- has a root other than `<testsuites>` or `<testsuite>`;
- nests elements more than 256 deep, uses more than 1024 distinct element
  or attribute names, or uses names that hold more than 1,000,000
  characters in all, either its distinct names or the names of the
  elements open at once, a repeated name counted each time it is open: each
  bounds the parser's memory, which holds every open element's name, and
  every attribute name of a tag, several times over;
- holds one tag or comment longer than 4 MiB: the parser keeps a tag's
  attribute names before it can count them, so a longer tag is refused
  unparsed. A processing instruction counts as a tag. Long text, such as
  captured output, is not one tag. A tag of up to 4 MiB is read, and one up
  to 1 MiB longer may be read too: the reader checks between slices of the
  file, 1 MiB each, whatever characters the tag holds.
  On a Python before 3.11.9 whose expat defers the parse of a long tag, a
  shorter tag can be refused;
- runs out of memory anywhere in its read: reading and checking its bytes,
  the parse, merging its tests, or building what the reader returns;
- holds more than its own limits, or more than what is left of the build's
  budget ([The memory bound](#the-memory-bound)).

A file that fails part-way is read as nothing, not as the tests before the
fault. In one file, the report keeps at most 100 entries of each kind and
then one entry counting the rest: every entry
neither listed nor identical to a listed entry, so one repeated past the
cap is counted each time.

### The memory bound

The reader bounds the memory a results file's tests take, and the memory a
whole build's take. As it reads a file, it charges three counters:

- **tests:** each test it keeps, once, at the first entry of that test;
- **characters:** each entry's classname, name as written (with any link
  suffix) and `file` attribute, and each `verifies` property's value, as
  each is read, whether or not an ID is kept; and the classname, name and
  message of each report entry it lists;
- **IDs:** each ID a test newly keeps.

| Counter | Per file | Per build |
|---|---|---|
| tests | 100,000 | 400,000 |
| characters | 4,000,000 | 12,000,000 |
| IDs | 100,000 | 400,000 |

A file that would pass one of its own limits is `results_unreadable`: "the
results file holds more than 100000 tests; it is not read" (or that
limit's number and unit). The reader stops at the entry that passes the
limit and keeps nothing of the file.

One budget is made for each build. Files are charged in the order the
build reads them: sites in the site list's order, then each site's
`verification` files in order. Both the full build and a `--site` build
read every keyed site's files, so they charge and refuse the same files. A
file that would pass what is left of the build's budget is
`results_unreadable`, naming the build's limit and the file, read earlier
in the build, that charged the most on that counter: "the results file
does not fit in what is left of the build's budget of 400000 tests
(site.a.verification charged the most); it is not read". A file refused
for any reason charges nothing, so a later, smaller file can still fit.
One site can spend the budget and leave later sites' files unread: their
requirements read "results not read", never verified. The remedy is to
split a large results file into smaller runs, or to name fewer files.

Not charged, each bounded another way: the `results_unreadable` entry and
each closing "more entries" entry, whose text is fixed; a file's run facts
(a timestamp of at most 64 characters, a commit of at most 200); and
element and attribute names (at most 1024 distinct names, holding at most
1,000,000 characters, as the names of the elements open at once do too).

## Memory

The reader has three memory targets. They are tracemalloc's figures on
CPython 3.11 and 3.13 on Linux, not the process's size, which ran 7 to 13%
higher when the targets were set:

- Each results file peaks at most 512 MiB.
- A build holds at most 256 MiB of results.
- A build peaks at most 768 MiB: what it holds, plus one file's peak.

`tests/measure_results_memory.py` builds each hostile shape and reads it
under tracemalloc, printing one row per shape and size. Every long string
in a shape carries one character outside the BMP, so text is held at four
bytes a character. Shapes 1 to 6 and 8 run at full size (a 64 MiB file, which
the reader refuses early or reads within the targets) and sized just under
each per-file limit: 1, many short distinct tests; 2, about 6.1 million bare
entries of one test; 3, long names; 4, 256 IDs a test; 5, a long `file`
attribute on every entry; 6, 100 entries of one test, each with a different
bad link; 8, long `verifies` values and, as `-suffix`, a long link suffix.
Shape 7 is a build whose files spend all three of the build's counters at
once. The extra rows are `names16` (16 long attribute names of 16-bit
characters; refused for its names' length), `nested-names` (255 elements nested
under the root, each with a long name and left open, so expat holds every
open name; refused for its names' length), `attr-tag` (one tag of 5 MiB of
distinct attribute names, started just past a 1 MiB slice so the tag limit
sees it last, in a 64 MiB file: expat builds the whole tag before its names
can be counted), `names-and-tag` (`nested-names`' open elements and then
`attr-tag`'s tag, which peaked at 528 MiB before names were bounded by
length), `limits-and-tag` (the per-file limits spent on the costliest tests,
then `attr-tag`'s tag), `shared-open` (250 open elements sharing one long
name, the per-file limits spent, then the tag: 466.9 MiB while only distinct
names counted), `bad-pieces` (one link of many bad pieces), `repeat-pieces`
(two entries of one test with a long name, the second repeating the first's
bad piece a million times), `wide-held` (a build spending its three limits on a
distinct wide classname, a wide name and a two-character ID namespace a
test), `spread` (shape 7's charge over 64 files: what each file adds) and
`own` (Gantry's own results file, when a suite run has written it).

Measured on 2026-12-17 at `ccc5bd5`, the last commit of #241's pull request
that changed the reader, on a quiet host; the tables are the script's
output, copied whole. On CPython 3.11.16:

| shape | size | file MiB | outcome | peak MiB | held MiB | seconds | Python | expat | platform | load |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | full | 64.0 | tests | 96.3 | 0.1 | 1.8 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.49 |
| 1 | under | 2.2 | read | 41.0 | 15.1 | 1.9 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.53 |
| 2 | full | 64.0 | read | 69.0 | 0.0 | 75.2 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.87 |
| 2 | under | 64.0 | read | 69.0 | 0.0 | 45.2 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.94 |
| 3 | full | 63.0 | characters | 102.0 | 0.0 | 0.1 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.94 |
| 3 | under | 3.8 | read | 25.0 | 15.3 | 0.0 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.94 |
| 3 | full-suffix | 63.0 | characters | 107.0 | 0.0 | 0.1 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.94 |
| 3 | under-suffix | 3.8 | read | 38.3 | 0.0 | 0.0 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.94 |
| 4 | full | 64.0 | IDs | 81.4 | 0.0 | 0.6 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.94 |
| 4 | under | 1.5 | read | 17.8 | 15.3 | 0.5 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.94 |
| 5 | full | 63.0 | characters | 102.0 | 0.0 | 0.1 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.94 |
| 5 | under | 3.8 | read | 25.0 | 0.0 | 0.0 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.94 |
| 6 | full | 59.1 | characters | 72.2 | 0.0 | 0.1 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.94 |
| 6 | under | 1.9 | read | 10.6 | 7.7 | 0.0 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.94 |
| 7 | full | 46.9 | read | 201.9 | 172.2 | 20.0 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.96 |
| 8 | full | 62.4 | characters | 89.9 | 0.0 | 0.0 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.96 |
| 8 | under | 3.8 | read | 53.8 | 0.0 | 0.0 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.96 |
| 8 | full-suffix | 62.4 | characters | 89.9 | 0.0 | 0.0 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.96 |
| 8 | under-suffix | 3.8 | read | 9.9 | 0.0 | 0.0 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.96 |
| names16 | full | 62.4 | long-names | 82.1 | 0.0 | 0.1 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.96 |
| nested-names | full | 64.0 | long-names | 71.0 | 0.0 | 0.0 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.96 |
| attr-tag | full | 64.0 | names | 222.3 | 0.0 | 1.7 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.96 |
| names-and-tag | full | 64.0 | long-names | 71.0 | 0.0 | 0.0 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.96 |
| limits-and-tag | full | 64.0 | names | 322.4 | 0.2 | 6.2 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.97 |
| shared-open | full | 64.0 | long-names | 69.1 | 0.0 | 0.0 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.97 |
| bad-pieces | full | 3.8 | read | 30.9 | 0.0 | 7.8 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.97 |
| repeat-pieces | full | 3.2 | read | 15.1 | 2.5 | 3.9 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.97 |
| wide-held | full | 53.0 | read | 256.4 | 225.2 | 21.5 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.98 |
| spread | full | 46.9 | read | 175.7 | 172.2 | 19.8 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.99 |
| own | full | 0.7 | read | 4.2 | 1.7 | 0.2 | 3.11.16 | expat_2.8.3 | Linux x86_64 | 0.99 |

and on CPython 3.13.15:

| shape | size | file MiB | outcome | peak MiB | held MiB | seconds | Python | expat | platform | load |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | full | 64.0 | tests | 95.5 | 0.1 | 1.7 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 0.99 |
| 1 | under | 2.2 | read | 40.2 | 14.3 | 1.8 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 0.99 |
| 2 | full | 64.0 | read | 69.0 | 0.0 | 65.0 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 1.00 |
| 2 | under | 64.0 | read | 69.0 | 0.0 | 40.1 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 1.00 |
| 3 | full | 63.0 | characters | 102.0 | 0.0 | 0.1 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 1.00 |
| 3 | under | 3.8 | read | 25.0 | 15.3 | 0.0 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 1.00 |
| 3 | full-suffix | 63.0 | characters | 107.0 | 0.0 | 0.1 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 1.00 |
| 3 | under-suffix | 3.8 | read | 38.3 | 0.0 | 0.0 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 1.00 |
| 4 | full | 64.0 | IDs | 80.6 | 0.0 | 0.6 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 1.00 |
| 4 | under | 1.5 | read | 17.1 | 14.5 | 0.5 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 1.00 |
| 5 | full | 63.0 | characters | 102.0 | 0.0 | 0.1 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 1.00 |
| 5 | under | 3.8 | read | 25.0 | 0.0 | 0.0 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 1.00 |
| 6 | full | 59.1 | characters | 72.2 | 0.0 | 0.1 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 1.00 |
| 6 | under | 1.9 | read | 10.6 | 7.7 | 0.0 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 1.00 |
| 7 | full | 46.9 | read | 192.7 | 163.0 | 18.9 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 1.00 |
| 8 | full | 62.4 | characters | 89.9 | 0.0 | 0.0 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 1.00 |
| 8 | under | 3.8 | read | 53.8 | 0.0 | 0.0 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 1.00 |
| 8 | full-suffix | 62.4 | characters | 89.9 | 0.0 | 0.0 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 1.00 |
| 8 | under-suffix | 3.8 | read | 9.9 | 0.0 | 0.0 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 1.00 |
| names16 | full | 62.4 | long-names | 82.1 | 0.0 | 0.1 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 1.00 |
| nested-names | full | 64.0 | long-names | 71.0 | 0.0 | 0.0 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 1.00 |
| attr-tag | full | 64.0 | names | 212.2 | 0.0 | 1.7 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 1.00 |
| names-and-tag | full | 64.0 | long-names | 71.0 | 0.0 | 0.0 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 1.00 |
| limits-and-tag | full | 64.0 | names | 304.7 | 0.2 | 5.9 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 1.00 |
| shared-open | full | 64.0 | long-names | 69.1 | 0.0 | 0.0 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 1.00 |
| bad-pieces | full | 3.8 | read | 30.9 | 0.0 | 7.6 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 1.00 |
| repeat-pieces | full | 3.2 | read | 15.1 | 2.5 | 3.6 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 1.00 |
| wide-held | full | 53.0 | read | 238.1 | 206.9 | 20.0 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 1.00 |
| spread | full | 46.9 | read | 166.6 | 163.1 | 18.6 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 1.00 |
| own | full | 0.7 | read | 4.1 | 1.7 | 0.1 | 3.13.15 | expat_2.8.3 | Linux x86_64 | 1.00 |

The largest file peak is 322.4 MiB (`limits-and-tag`), the build that holds
the most (`wide-held`) holds 225.2 MiB, and the two together are 547.6 MiB. Held
bytes per unit, the larger of the two Pythons:

```
held bytes per test: 540.8
held bytes per character: 4.00
held bytes per ID: 158.7
```

The per-test figure is read from 2,000 tests whose names hold 20
characters, one outside the BMP, and one ID each; the per-character and
per-ID figures are slopes between two name lengths and two ID counts. Taking
those 20 characters and one ID out of the per-test figure once, the build
limits times these figures come to 400,000 × 302.1 + 12,000,000 × 4.00 +
400,000 × 158.7 bytes, about 222 MiB. That is an estimate, not a bound:
`wide-held`, whose classnames and ID namespaces are objects of their own for
every test, holds 225.2 MiB on CPython 3.11.

No counter charges a file's bytes while it is read (at most 64 MiB, and
released before the next file), element and attribute names, a file's run
facts, or the report's fixed-text entries; each is bounded another way
([The memory bound](#the-memory-bound)).

The suite keeps three things true on every Python and platform CI runs:
held bytes per unit within 1.25 times the figures above, the build limits'
sum within 256 MiB, and two small peaks (an 8 MiB file, and 200,000 bare
entries of one test). The first two do not add up to the target: figures
1.25 times those above would sum to about 277 MiB. The per-unit check
catches a Python or platform that holds more; the tables are the evidence
for the targets. The full-size peaks and held figures in the tables were
measured once, at the commit named. A later change to what a read holds or
allocates (`read_results` and the code it calls in `gantry/verification.py`,
or `read_utf8_bytes_confined` and `read_bytes_confined` in `gantry/roots.py`)
re-runs the script on both Pythons and replaces the tables and figures here.

## What is not kept

The reader keeps a testcase's classname, name, outcome and links, and the
run facts above. It never keeps a failure message or its text,
captured output (`<system-out>`, `<system-err>`), the `hostname`, or a
testcase's `file` attribute, which usually holds a path on the machine that
ran it. For each test it also keeps one mark, whether any link of it was
not read whole, so that a failed test with a mistyped link reaches
`failing_undefined` (see below).

## The reader's report

The reader reports what it cannot read, or reads with doubt. Each entry
names the site, the results file by its key, and for a test its classname
and shown name. Entries are listed by results file, then by test in the
order each first appears, then in this table's order:

| Kind | When |
|---|---|
| `results_unreadable` | The file is not read at all: see the refusals above. |
| `malformed_verifies` | A link is not read whole: an entry that is not a full ID, an empty or near-miss `[verifies: ...]` group, or more than 256 IDs. |
| `duplicate_test` | Entries of one test in one file name different IDs. They are merged into one test with the worst outcome and every ID: the merge errs toward failing, never toward verified. An entry that names no ID is not a different link. |
| `unlinked_error` | An errored test with no valid link, as a collection error leaves: the test never ran, so it names nothing. |

Identical entries in one file are listed once. Entries of one test with
the same links, such as pytest's failure and teardown error, are merged
without a report.

## Verification state

Every build decides one verification state for each requirement outside
the `br_namespace`, from the tests that name it in any site's results. The
state is mechanical: it says what the results read show, never whether the
tests are enough. The first of these that applies is the state:

1. **failing**: a test naming the requirement itself failed or errored.
2. **verified**: a test naming it passed.
3. **results not read**: no test naming it failed or passed, and one of its
   own site's results files was not read (`results_unreadable`).
4. **unverified**: none of the above: no test names it, or every test
   naming it was skipped.

Only a test naming the requirement itself moves its state; what refines it
or what it needs never does. A requirement's own site is its namespace: a
link in site A's results to `b:FR-1` counts on site `b`'s requirement.

Two notes can join a state, in this order:

- "some results not read" joins a failing or verified requirement whose
  own site has a results file that was not read: the missing file could
  hold another outcome.
- "N tests errored without a link" ("1 test errored without a link") joins
  every requirement of a site whose results hold that many errored tests
  that name no ID (`unlinked_error`): such a test never ran, so it could
  have verified any of them.

### Use cases

A use case (`UC`) has a state of its own by the same rule: only a test
naming the use case itself, a workflow test that walks it end to end,
moves it. Tests of the requirements it needs do not. Each site lists, in
catalog order, its own failing requirements, use cases included, and in
`no_workflow_test` its use cases that read unverified or results not read.

### What sits below

Beside its own state, a requirement shows what sits below it, each
requirement counted once by its own state, in the order verified, failing,
results not read, unverified, zeros left out: "1 verified, 1 failing, 2
unverified". Below a requirement is every requirement whose `refines:`
chain reaches it. Below a use case is also every requirement it needs, and
every requirement whose `refines:` chain reaches one of those. A use case
it needs counts with what refines it, not with what that use case needs in
turn. A requirement that refines a use case counts below it. The
requirement itself and business requirements never count, and a
`refines:` loop is walked once. A requirement with nothing below shows
nothing. The count is for a use case with a `needs:` list "needs", for any
other "refines". It never changes a state.

### Business requirements and links that name nothing

A business requirement takes no verification state. A link counts only
when it names a requirement outside the `br_namespace` that the catalog
defines. Any other link is one `undefined_verifies` entry on the report of
the site whose results hold it, after the reader's entries, by file, then
by test, with the reason the trace gives for an ID that names nothing (the
reasons are listed under [the trace report](requirements-format.md#the-trace-report)).
A link to a business requirement the portfolio file does define reads
"names a business requirement, which takes no verification state". As the
reader's kinds, identical entries in one file are listed once and at most
100 per file, then one entry counting the rest.

An entry carries no outcome, so a failed or errored test that names
well-formed IDs, none of them a requirement outside the `br_namespace`, is
also listed in `failing_undefined` on the site whose results hold it: a
renamed or retired ID, or one mistyped into another full ID, does not hide
a failure. The list is not capped. One link that counts keeps a test off
it. So is a failed test with no ID one of whose links was not read whole: a
mistyped link such as `[verifies: FR-1]` or `[Verifies: a:FR-1]` is a
`malformed_verifies` entry, which carries no outcome either, so the test
carries a mark, `unread_link`, set wherever the finding is made, listed on
the report or only counted past its cap (#241). An errored test with no ID
is counted as an `unlinked_error` instead, and is not listed twice. A failed
or errored test that names no ID and whose links were all read whole, or
that has no link at all, is not listed.

### The installation and each site

The build also keeps each results file's run facts by its label, and one
installation-wide list of the results files that were not read, each with
its `results_unreadable` entry. The reader writes that entry for every file
it does not read; were one missing, the list would still hold the file,
with a `None` message. A site has verification evidence when it
has a `verification` key, or when a read results file of any site links
one of its requirements, a skipped test included. A site with no key whose
requirements no test links has none, whatever another site's files hold.

### When the files are read

Both builds read each keyed site's results files once per run, beside the
catalog, and decide every state from the run's whole site list: a
`--site` build gives that site the same states as a full build. A
`verification` key on a `[site.<name>]` table that names no project is not
read; the site list's "names no project" warning covers it. If the step
itself fails, the states are not decided: the build prints one line,
`gantry: warning: verification states not decided: verification step
failed: <exception type>`, builds every page and keeps its exit code; a
site with a `verification` key then says on its page that the states were
not decided ([worksite-page.md](worksite-page.md#reading-the-trace)), and
every other page renders as before. The full build's result then holds no
states (`None`), as does the
`--site` build's. "Not decided" is not "unverified" and not "verified": a
reader of the states fails closed on it and never draws it as either.

With no `verification` key anywhere, every requirement reads unverified
and has no tests, no notes and no report entries, and the list of unread
files is empty.

A linked test is kept as the reader holds it: its classname and shown name
are the results file's own text, not cut and not escaped, of any length. A
page that shows one cuts and escapes it.

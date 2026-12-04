# Test results and verification links

A project's own tests already show whether a requirement works. Gantry reads
that evidence from the results files the project's test runs write, in JUnit
XML, which pytest, bats, Node's test runner and most other frameworks can
write. A test names the requirement IDs it verifies inside that file, so
Gantry needs no parser per framework and runs nothing: it reads each test's
outcome and its links, and reports what it cannot read. Gantry shows that
evidence; it does not judge whether the tests are enough.

A build does not read the files yet, and nothing is shown on a page: the
reader is in place, and deciding each requirement's state from the links,
and showing it, come later.

<!-- Editor note: the sections below keep this order: The config key, Linking
a test, pytest, bats, Reading, Run facts, Refusals, What is not kept, The
reader's report. tests/test_verification.py reads several of them by heading,
and runs the first python fence under "## pytest" verbatim: no python fence
may come before it. -->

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
  name. A group whose key is `verifies` in another case or with spaces
  (`[Verifies: ...]`, `[ verifies: ...]`) is not read and is reported, as
  is an empty `[verifies:]`.

A testcase that carries both has their IDs merged, each once, first seen
first. One testcase keeps at most 256 IDs; past that the rest are not read
and the link is reported. An entry that is not a full ID is reported and
dropped; the valid IDs beside it are kept.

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
  local time with no zone ([pytest](#pytest)). A value that is not an ISO
  8601 date and time is skipped. With no timestamp, the file's modification
  time in UTC, a `file_mtime`.
- **Commit.** A `commit` property in the `<properties>` of a `<testsuites>`
  or `<testsuite>` element, the first in the file, as written with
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
- nests elements more than 256 deep, or uses more than 1024 distinct
  element or attribute names: both bound the parser's memory;
- holds one tag or comment longer than 4 MiB: the parser keeps a tag's
  attribute names before it can count them, so a longer tag is refused
  unparsed. A processing instruction counts as a tag. Long text, such as
  captured output, is not one tag. A tag of up to 4 MiB is read, and one a
  little longer may be read too: the reader checks between slices of text.
  On a Python before 3.11.9 whose expat defers the parse of a long tag, a
  shorter tag can be refused;
- runs out of memory while it is parsed or its tests are merged.

A file that fails part-way is read as nothing, not as the tests before the
fault. In one file, the report keeps at most 100 entries of each kind and
then one entry with a rough count of the rest: an entry repeated past the
cap is counted each time.

## What is not kept

The reader keeps a testcase's classname, name, outcome and links, and the
run facts above. It never keeps a failure message or its text,
captured output (`<system-out>`, `<system-err>`), the `hostname`, or a
testcase's `file` attribute, which usually holds a path on the machine that
ran it.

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

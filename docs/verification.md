# Test results and verification links

A project's own tests already show whether a requirement works. Gantry reads
that evidence from the results files the project's test runs write, in JUnit
XML, which pytest, bats, Node's test runner and most other frameworks can
write. A test names the requirement IDs it verifies inside that file, so
Gantry needs no parser per framework and runs nothing: it reads each test's
outcome and its links, and reports what it cannot read. Gantry shows that
evidence; it does not judge whether the tests are enough.

Nothing is shown on a page yet. Deciding each requirement's state from the
links, and showing it, come later.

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

# Lane plan

A **lane** is one place where a Claude session works through issues in order.
The **lane plan** is the operator's file that says which lanes exist, on which
machine, and which issues each takes in which order. It is one TOML file in the
format on this page, version 1. The installation config names it with the
`lane_plan` key ([config.md](config.md#keys)), and `gantry/lane_plan.py` reads
it.

`gantry build` draws the lanes on a page of their own and lists the plan's
problems there ([lane-board.md](lane-board.md#the-page)). That document also says
how each lane's state and next issue are decided. With no `lane_plan` key there
is no such page.

These lanes are not the agent lanes the week plan schedules
([week-plan.md](week-plan.md)), which are a number and have no names.

**A lane plan is private.** It names your machines and says what you work on
and when. Keep it out of public places. `tools/commit_check.py` refuses a lane
plan outside `samples/` ([commit-check.md](commit-check.md#rules)). The one in
[`samples/`](../samples/README.md) is made up, as is every name below.

```toml
lane_plan_version = 1

[[lane]]
name = "cranes"
machine = "gannet"
sites = ["harbor"]
issues = [
  "Issue-6",
  "Issue-7",
  {issue = "Issue-8", held_back = true, note = "Wait for a calm week."},
]

[[lane]]
name = "stone"
machine = "tern"
sites = ["quarry", "orchard"]
issues = ["quarry:Issue-9", "orchard:Issue-5"]
```

## The file

The file is UTF-8 with no byte-order mark, and valid TOML.

| Key | Type | Required | Meaning |
|---|---|---|---|
| `lane_plan_version` | integer | yes | the format's version, `1` |
| `lane` | array of tables, `[[lane]]` | no | the [lanes](#a-lane), in the order to show them; with none, the plan is empty |

## A lane

| Key | Type | Required | Meaning |
|---|---|---|---|
| `name` | text on one line, not blank | yes | the lane's name; two lanes on one machine cannot share one, and two on different machines can |
| `machine` | string | yes | the machine it runs on: the name of a `[machine.<name>]` table in the installation config, exactly |
| `sites` | list of strings | yes | the sites it works on, one or more, each a `[project.<name>]` table of the devagent config |
| `issues` | list of [issues](#an-issue) | yes | its issues, in the order they will be worked; `[]` when it has none |

**Text on one line** has no line break of any kind: no LF, CR, VT, FF, U+001C
to U+001E, U+0085, U+2028 or U+2029.

## An issue

An issue is a string, its id, or a table with these keys:

| Key | Type | Required | Meaning |
|---|---|---|---|
| `issue` | string | yes | the issue's id |
| `held_back` | boolean | no | `true` when the issue is not to be started yet; `false` when absent |
| `note` | text on one line | no | a note for the operator; an empty one is no note |

- The id is the `issue:` value of the issue's leaf in its site's `WBS.md`, such
  as `Issue-12`. In a lane that lists more than one site it is written
  `<site>:Issue-12`. A lane with one site may write it either way.
- What counts is the number of sites the lane lists, unknown ones included: an
  issue with no prefix may have meant any of them.
- The two halves of `<site>:<issue>` match `[A-Za-z0-9][A-Za-z0-9_.-]*`, as in
  `depends_on`. A site with another name can only have a lane of its own.
- An issue is listed once in the whole plan.
- The issue's title, state and dependencies are not in the plan. The title and
  the state come from its leaf, which the build reads from devagent's portfolio
  JSON. When two leaves have one id, the first in `WBS.md` counts.

## What a fault costs

Nothing in the file stops a build. Each fault is a [problem](#the-problems) with
a name, a place and a sentence, and it costs as little as it can:

- **The file or its version cannot be read:** no lane is read, and the plan says
  so (`read` is false).
- **`lane` is not an array of tables,** as with `[lane]` for `[[lane]]`: no lane is
  read.
- **A lane's header is misspelt,** as with `[[lanes]]`: that lane is not read, nor
  are its issues and its holds, and the other lanes are. One `unknown_key` problem
  with no place is the only sign of it. A plan with no lanes may be called empty
  only when it has no problems.
- **A lane** with no usable name or machine, with no site left, or with a name
  its machine already has, is left out. It takes neither its name nor its
  issues, so it never hides another lane.
- **A site** that is unknown, repeated or not a string is left out, and the lane
  keeps its others.
- **An issue entry** with any fault is left out, an unknown key included: with
  `{issue = "Issue-7", hold = true}` the operator meant something, and offering
  that issue as the next one could be the opposite of it.
- **An issue with no leaf** is kept and flagged. So is one of a site that was not
  built, whose leaves are not known.
- **An issue listed twice** stays where it is first listed. The later entry is
  left out, with its `held_back` and `note`; when a hold is lost that way, the
  problem says so. A first entry that names a usable id but is left out for
  another fault still counts, so that a second, plain entry cannot drop its hold.
- **A hold protects an issue only when the reader can tell which issue it is.** An
  entry with no usable id, and any entry of a lane that is left out, holds
  nothing: another lane that lists the same issue can offer it.
- **An unknown key** of the file or of a lane is ignored, with one exception.
  `held_back` in a lane, unless it is `false`, holds back every issue of that
  lane. TOML gives a key written on the line after `issues = [...]` to the lane.
- **`issues` that is missing or not a list** leaves the lane with no issues.

A lane whose issues were not all read says so (`complete` is false): `issues`
was missing or not a list, or an entry was left out for any reason but that a
lane already has its issue. A repeat of an entry that was itself left out makes
the lane incomplete, since the issue is then in no lane. Only a complete lane may
be called empty.

## The problems

A place is a key path counted from 1, such as `lane[2].issues[3]`: the third
issue of the second `[[lane]]`. A problem of the whole file has none.

| Problem | When |
|---|---|
| `plan_unreadable` | the file is missing, is a folder, cannot be opened, is outside the configured roots, is not UTF-8 or is not valid TOML, or starts with a byte-order mark |
| `bad_version` | `lane_plan_version` is missing or is not the integer `1` |
| `unknown_key` | a key that does not belong where it is written, `held_back` in a lane included |
| `bad_lane` | `lane` is not an array of tables, a lane is not a table, a lane's name or machine is missing or of the wrong type, or a name is blank or not on one line |
| `unknown_machine` | the installation config has no `[machine.<name>]` table with that name |
| `repeated_lane` | an earlier lane on the same machine has that name |
| `bad_site` | `sites` is missing or not a list, or one of them is not a string or is listed twice |
| `unknown_site` | the devagent config has no such site |
| `no_site` | no site of the lane is left |
| `bad_issue` | `issues` is missing or not a list, an entry has no usable id, the id's site is not one of the lane's, `held_back` or `note` is of the wrong type, or a note is not on one line |
| `no_prefix` | an issue names no site in a lane that lists more than one |
| `repeated_issue` | an earlier entry lists that issue |
| `no_leaf` | no leaf of the site has that issue; the issue is kept |
| `leaves_unknown` | the site was not built, so the issue could not be looked up; the issue is kept |

A problem's sentence is one printable line. It never holds the lane plan file's
path, but it can quote what the file says.

## How it is read

The file is read only through the run's
[roots](config.md#where-a-build-may-read-and-write), and afresh each time, so an
edited plan takes effect the next time it is read. Without a `lane_plan` key
there is no plan and no problem.

A lane's name and an issue's note come back exactly as written, markup and
control characters included. A page that shows one escapes it
([page-safety.md](page-safety.md)).

These things are the operator's to keep, and Gantry does not check them:

- that the order is a good one, and puts an issue after what it depends on;
- that the machine can work on the lane's sites;
- that a `held_back` is taken off when its reason is gone;
- that a real lane plan stays out of public places.

## The version rule

`lane_plan_version` goes up when a plan that was right would be read
differently.

- **Compatible, the version stays:** a new optional key of the file or of a
  lane. An older Gantry names it and ignores it.
- **Incompatible, the version goes up:** a new key of an issue entry, since an
  older Gantry would leave the entry out; removing a key; changing a key's type
  or meaning.

A Gantry that reads version 1 reads no other.

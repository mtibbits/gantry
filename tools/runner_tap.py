"""Turn the suite's results file into one TAP stream, and refuse a skip that is not allowed (#323).

    python3 tools/runner_tap.py <results.xml> <allowed list>

tools/runner_suite.sh runs it on the JUnit XML that tools/suite_results.py
wrote. Standard output is the plan line and one line per test case, in file
order, and nothing else:

    1..<n>
    ok <i> <classname>::<name>
    not ok <i> <classname>::<name>
    ok <i> <classname>::<name> # SKIP <reason>

A `#` in a name or a reason is written %23 and any run of white space is one
space, so a test's name can carry neither a TAP directive nor a line of its
own. A failure or an error wins over a skip.

The allowed list (tools/runner_allowed_skips.txt) names each test that may
skip, with its reason. Any other skip stays an `ok ... # SKIP` line, so the
counts still match the results file, but is named on standard error and makes
the exit code 1.

Exit 0 when every test passed or skipped as allowed; 1 for a failed test or a
skip that is not allowed; 2, with nothing on standard output, when there is
nothing to report: usage, a missing or broken file, no test case, or a
malformed list.
"""

import sys
import xml.etree.ElementTree as ET
from typing import NamedTuple

SEPARATOR = " | "


class Case(NamedTuple):
    test: str
    outcome: str  # passed, failed or skipped
    reason: str  # why it was skipped, else ""


def one_line(text):
    return " ".join(text.split())


def read_allowed(text):
    """The (test, reason) pairs of an allowed list; ValueError names a bad line."""
    allowed = set()
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        test, separator, reason = line.partition(SEPARATOR)
        entry = (one_line(test), one_line(reason))
        if not (separator and all(entry)):
            raise ValueError(f"line {number} is not <classname>::<name>{SEPARATOR}<reason>")
        if entry in allowed:
            raise ValueError(f"line {number} repeats an entry")
        allowed.add(entry)
    return allowed


def read_cases(path):
    """The results file's test cases, in file order."""
    cases = []
    for element in ET.parse(path).getroot().iter("testcase"):
        test = one_line(f"{element.get('classname', '')}::{element.get('name', '')}")
        skipped = element.find("skipped")
        if element.find("failure") is not None or element.find("error") is not None:
            cases.append(Case(test, "failed", ""))
        elif skipped is not None:  # its text adds the file and line; only `message` is the bare reason
            cases.append(Case(test, "skipped", one_line(skipped.get("message", ""))))
        else:
            cases.append(Case(test, "passed", ""))
    return cases


def tap(cases):
    lines = [f"1..{len(cases)}"]
    for i, case in enumerate(cases, 1):
        line = f"{'not ok' if case.outcome == 'failed' else 'ok'} {i} {case.test.replace('#', '%23')}"
        if case.outcome == "skipped":
            line += f" # SKIP {case.reason.replace('#', '%23')}"
        lines.append(line.rstrip())
    return lines


def say(message):
    print(f"runner_suite: {message}", file=sys.stderr)


def main(argv):
    if len(argv) != 2:
        say("usage: python3 tools/runner_tap.py <results.xml> <allowed list>")
        return 2
    results, allowed_list = argv
    try:
        cases = read_cases(results)
    except (OSError, ET.ParseError) as exc:
        say(f"cannot read the results file {results}: {one_line(str(exc))}")
        return 2
    try:
        with open(allowed_list, encoding="utf-8") as file:
            allowed = read_allowed(file.read())
    except (OSError, ValueError) as exc:
        say(f"cannot read the allowed skips {allowed_list}: {one_line(str(exc))}")
        return 2
    if not cases:
        say(f"the results file {results} holds no test")
        return 2
    # Bytes, so the stream is UTF-8 with LF whatever the platform's text mode does.
    sys.stdout.buffer.write("".join(f"{line}\n" for line in tap(cases)).encode("utf-8"))
    sys.stdout.buffer.flush()
    refused = [c for c in cases if c.outcome == "skipped" and (c.test, c.reason) not in allowed]
    for case in refused:
        say(f"skip not allowed: {case.test}: {case.reason}")
    return 1 if refused or any(c.outcome == "failed" for c in cases) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

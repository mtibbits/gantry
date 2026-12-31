"""File access stays in gantry/roots.py: a static allow-list scan of gantry/ (#60).

Every .py file under gantry/ is parsed with ast (the walk shared with
tests/test_source_scan.py) and its imports and names are checked against the
closed lists below. gantry/roots.py, by that exact path, is parsed for its
imports only: other modules may not take a file-touching name through it, and
it is held to the two-origins rule alone.
The walk is the file system, not git's tracked set, so an untracked .py under
gantry/ is scanned too, on purpose.

The rules, each a tag on the report it produces (RULES):
- module: an import must be a PLAIN_MODULES key, a TOUCHING_MODULES key or a
  gantry module, by exact dotted name ("urllib.parse" admits neither
  "urllib.request" nor "urllib"). This holds for "import a.b"; a
  from-import of a plain module's name ("from json import tool") is not
  checked.
- name: from a file-touching module only ALLOWED_NAMES (or, for an
  OPEN_MODULES module, every name but those it refuses) may be imported, or
  reached as an attribute through any alias or getattr with a literal name.
  A refused from-import is reported once, at the import; a chain at each use.
- through-gantry: a name taken from another gantry module, or reached as its
  attribute, passes only if its origin there would pass here. A private
  name (leading underscore) from gantry.roots is refused outright: its
  helpers touch files without the roots check.
- star: "from M import *" from a file-touching or gantry module.
- rebind: a file-touching module bound, passed or returned as a value
  ("x = os", "f(os.path)") rather than used as the root of a chain.
- two-origins: an import that binds a name to another origin than the file's
  first import of that name, in any scope. The import table holds one origin
  per name and module, so a refused use could hide behind it. No exception
  admits it.
- builtin: any read of the builtin open, __import__, exec or eval, called or
  not. This is stricter than #60's wording: a module that defines its own
  "open" and reads it is refused too (rename it). An attribute (leaf.open), a
  keyword argument and a dataclass field "open: bool" are not reads and pass.
- keyword: a fromfile_prefix_chars= keyword on any call.
- roots-builder: a call that builds roots (ROOT_BUILDERS): roots come from
  config, so a module cannot make a path readable by naming it a root.
- fetch: an import of gantry/live_fetch.py, the one module that opens a
  network connection (#282), in any form. Its caller needs an exception, and
  test_only_serve_may_lead_to_the_fetch holds that caller to gantry/serve.py.

Exceptions (EXCEPTIONS) are keyed by module file and exact name, each with the
number of uses it admits and a reason. An unlisted module (fcntl, say) is
reported at its import under its own name, and each use under the name down to
its first attribute (fcntl.flock): an exception for the import admits only the
import, and each name used needs its own entry. Two gaps: a bare read of the
module ("x = fcntl") is reported under the module's own name, so it counts
toward the import's entry; and a dotted unlisted module's use is cut to two
parts ("concurrent.futures.ThreadPoolExecutor" is reported as
"concurrent.futures", the import's name).

One use is one report the scan makes, and an entry's reason covers each use it
counts: a file with more or fewer fails the tree test until every use is
reviewed and the count is set. An exception whose module file does not exist,
or that removes no report, is stale and fails the tree test. What a count does
not see:
- calls through a from-imported name, or a name bound by assignment
  ("p = subprocess.run"): the import or the assignment is the one use (a
  from-import of an unlisted module counts the module once per name);
- a reviewed use replaced by a different one: the count is unchanged;
- a roots builder assigned or passed as a value ("p = add_root"): no use at
  all, since roots-builder reports calls only.

What the scan does not decide, including: getattr with a computed name,
sys.modules, eval of a built string (each is deliberate evasion: review and
the run-time read spy, tests/test_demo_reads.py, own those); a Root or Roots
reference that is not a call, such as dataclasses.replace on a Root;
fromfile_prefix_chars set by attribute assignment, given positionally or
through **kwargs; a gantry module that re-binds a file-touching name by
assignment rather than import; a gantry module bound to another name
("r = roots", then "r.os" or "r.Roots(...)"); and reaches through a plain
module's or an OPEN_MODULES module's attributes ("argparse._os"), or through
__builtins__.
"""

import ast
import shutil
from pathlib import Path
from typing import NamedTuple

import pytest

from helpers_config import append_bytes
from test_samples import ROOT
from test_source_scan import package_modules

ROOTS_FILE = "gantry/roots.py"  # exempt by exact path; parsed for imports only

# Modules that take no file path: exact dotted name -> reason. On an import, a
# parent does not admit a child, nor a child its parent.
PLAIN_MODULES = {
    "re": "regular expressions over strings",
    "json": "loads/dumps on strings; json.load takes a file only roots.py can open",
    "datetime": "dates and times",
    "dataclasses": "record types",
    "html": "escaping text",
    "csv": "writes rows to a text buffer handed to it; opens nothing by name (the RTM's CSV, #73)",
    "string": "string constants and templates",
    "itertools": "iteration helpers",
    "functools": "function helpers",
    "typing": "type annotations",
    "enum": "enumerations",
    "math": "arithmetic",
    "statistics": "the median of a list of numbers (the measured attention ratio, #40)",
    "fractions": "exact rational arithmetic (the week plan's share targets, #37)",
    "hashlib": "hashing bytes",
    "graphlib": "topological sort over values",
    "heapq": "heaps over lists",
    "stat": "interprets a stat result roots.py gave; stats nothing itself",
    "sys": "interpreter state; sys.modules evasion is out of the threat model",
    "tomllib": "tomllib.loads on decoded text; tomllib.load takes a file only roots.py can open",
    "urllib.parse": "quotes and splits URL text (gantry/links.py); opens nothing",
    "time": "the clock and sleep (the refresh job's swap retry, #35); opens nothing",
    "secrets": "random tokens (the refresh job's generation ids, #35); opens nothing",
    "types": "MappingProxyType, a read-only view of a dict (the portfolio reader's actuals, #213); opens nothing",
    "xml.parsers.expat": "parses text handed to it; opens nothing by name (the results reader, #71)",
    "threading": "the servers' threads (#64, #281) and the one that takes a shared snapshot (#338); opens nothing",
    "ipaddress": "parses address text (the [serve] keys, #64, and the servers' address and Host rules, #338); opens nothing",
}

# File-touching modules: importable, but only listed names may be imported
# from them or reached as an attribute. Dotted name -> reason it can touch files.
TOUCHING_MODULES = {
    "os": "opens, lists, stats, removes and runs",
    "os.path": "exists, isfile, realpath and the rest stat",
    "posixpath": "os.path under its POSIX name: exists, isfile and the rest stat",
    "pathlib": "concrete Path reads, writes and lists",
    "shutil": "copies, moves, removes; which stats",
    "io": "io.open and FileIO open files",
    "glob": "lists folders",
    "tempfile": "creates files and folders",
    "subprocess": "starts processes",
    "codecs": "codecs.open opens files",
    "logging": "file handlers open files",
    "http.server": "serves files from a folder",
    "argparse": "FileType and fromfile_prefix_chars open files by name",
}

# Names from file-touching modules that open, list, stat, create or remove
# nothing and start no process: dotted name -> reason.
ALLOWED_NAMES = {
    "os.name": "the platform's name; a value",
    "os.fspath": "returns the path text of a path object; opens nothing",
    "os.path.join": "pure string join",
    "os.path.basename": "pure string split",
    "os.path.dirname": "pure string split",
    "os.path.splitext": "pure string split",
    "os.path.normcase": "pure string case and separator fold",
    "os.path.normpath": "pure string collapse of . and ..",
    "os.path.isabs": "pure string test",
    "os.path.sep": "a constant",
    "os.path.samestat": "compares two stat results; opens nothing",
    "os.path.expanduser": "reads the home folder from process state; opens nothing (#7's ~ rule)",
    "os.path.abspath": "joins the working folder from process state; opens nothing",
    "posixpath.join": "pure string join; builds the HEAD:<path> blob name for git; opens nothing",
    "pathlib.PurePath": "a path value with no file-system methods",
    "pathlib.PurePosixPath": "a path value with no file-system methods",
    "pathlib.PureWindowsPath": "a path value with no file-system methods",
    "io.StringIO": "an in-memory text buffer",
    "io.BytesIO": "an in-memory byte buffer",
    "io.RawIOBase": "a base class for a stream of the caller's own; opens nothing",
    "io.BufferedReader": "a buffer over a stream handed to it; opens nothing by name",
    "logging.getLogger": "returns a logger; handlers are configured elsewhere",
}

# A module whose every name is allowed but these: module -> {name: reason refused}.
OPEN_MODULES = {"argparse": {"FileType": "opens a file by name"}}

FETCH_MODULE = "gantry.live_fetch"
REFUSED_BUILTINS = ("open", "__import__", "exec", "eval")
REFUSED_KEYWORDS = ("fromfile_prefix_chars",)
ROOT_BUILDERS = (
    "gantry.roots.directory_roots",
    "gantry.roots.Root",
    "gantry.roots.Roots",
    "gantry.roots.add_root",
    "gantry.roots.with_file",
    "gantry.roots.bootstrap_roots",
)

RULES = ("module", "name", "through-gantry", "star", "rebind", "two-origins", "builtin", "keyword", "roots-builder",
         "fetch")


class Admit(NamedTuple):
    uses: int  # the hits this exception admits: exactly this many
    why: str


# Exceptions: (module file, exact dotted name) -> Admit(uses, why). An entry for a
# module that does not exist is stale.
WBS_GIT = (
    "run_git is the module's one child process, limited to the git commands _check_args "
    "admits, with no stdin and a timeout; history reads are bounded by #28's repository "
    "rule and #28's outside-roots refusal"
)
FROM_CONFIG = "this module is where roots are built from the loaded config (#59)"
REFRESH = (
    "the refresh job (#35): it runs the update commands and the build as child processes "
    "(no shell, stdin from the null device, output to last-run.log under [refresh] dir, a time "
    "limit, the tree stopped through the live Popen), and locks [refresh] dir's lock file through "
    "the descriptor open_confined gave it; every file it reads or writes goes through gantry/roots.py"
)
SERVE = (
    "the page server (#64): it listens only on the address [serve] address names and answers "
    "only requests addressed to it; every file it serves is read through gantry/roots.py"
)
SERVE_FETCH = (
    "the live lane board (#290): with [serve] live_pages the page server asks the machines and the Prometheus "
    "server that the config names, through the one module that opens a connection"
)
MACHINE_SERVE = (
    "the machine service (#281): it listens only on the address its command line gives, answers only requests "
    "addressed to it and opens no connection of its own"
)
REQUEST_RULES = (
    "the servers' shared request rules (#338): they catch the two signals that stop a server and restore "
    "their handlers; the module imports no server and opens nothing"
)
FETCH = (
    "the fetch (#282): it connects only to addresses the installation config names, only gantry serve may import "
    "it, and the TLS library reads the system's trust store, or the one SSL_CERT_FILE and SSL_CERT_DIR name, "
    "without gantry/roots.py"
)
SNAPSHOT_CLAUDE = (
    "gantry snapshot and gantry machine-serve start one program, claude agents --json, bound it and stop its process "
    "tree (#279, #281); no other command does"
)
SNAPSHOT_STATE = (
    "gantry snapshot and gantry machine-serve read devagent's own folder and the named projects' planning folders, "
    "with no installation config (#279, #281); no other command does"
)
SNAPSHOT_TRANSCRIPTS = (
    "gantry snapshot and gantry machine-serve alone find Claude Code's folder and read a part of each listed "
    "session's transcript there, with no installation config (#280, #281)"
)
SNAPSHOT_COMMAND = (
    "gantry snapshot and gantry machine-serve alone find devagent's folder and claude through the environment, and "
    "name the machine (#279, #281)"
)
EXCEPTIONS = {
    ("gantry/wbs_history.py", "subprocess.run"): Admit(1, f"starts git: {WBS_GIT}"),
    ("gantry/wbs_history.py", "subprocess.DEVNULL"): Admit(1, f"git's stdin: {WBS_GIT}"),
    ("gantry/wbs_history.py", "subprocess.TimeoutExpired"): Admit(1, f"git's timeout: {WBS_GIT}"),
    ("gantry/wbs_history.py", "os.environ"): Admit(
        1,
        "read once, in git_env, to build git's environment with every GIT_* name removed "
        f"and the ceiling set; {WBS_GIT}",
    ),
    ("gantry/config.py", "gantry.roots.bootstrap_roots"): Admit(1, f"the --config file's own root; {FROM_CONFIG}"),
    ("gantry/sites.py", "gantry.roots.bootstrap_roots"): Admit(1, f"the --config file's own root; {FROM_CONFIG}"),
    ("gantry/sites.py", "gantry.roots.with_file"): Admit(
        1, f"the devagent_config file the config names; {FROM_CONFIG}"
    ),
    ("gantry/sites.py", "gantry.roots.add_root"): Admit(2, f"each root key and site planning folder; {FROM_CONFIG}"),
    ("gantry/refresh.py", "subprocess.Popen"): Admit(2, REFRESH),
    ("gantry/refresh.py", "subprocess.DEVNULL"): Admit(4, REFRESH),
    ("gantry/refresh.py", "subprocess.STDOUT"): Admit(1, REFRESH),
    ("gantry/refresh.py", "subprocess.TimeoutExpired"): Admit(3, REFRESH),
    ("gantry/refresh.py", "os.killpg"): Admit(1, REFRESH),
    ("gantry/refresh.py", "os.environ"): Admit(3, REFRESH),
    ("gantry/refresh.py", "signal"): Admit(1, REFRESH),
    ("gantry/refresh.py", "signal.SIGKILL"): Admit(1, REFRESH),
    ("gantry/refresh.py", "fcntl"): Admit(1, REFRESH),
    ("gantry/refresh.py", "fcntl.flock"): Admit(1, REFRESH),
    ("gantry/refresh.py", "fcntl.LOCK_EX"): Admit(1, REFRESH),
    ("gantry/refresh.py", "fcntl.LOCK_NB"): Admit(1, REFRESH),
    ("gantry/refresh.py", "msvcrt"): Admit(1, REFRESH),
    ("gantry/refresh.py", "msvcrt.locking"): Admit(1, REFRESH),
    ("gantry/refresh.py", "msvcrt.LK_NBLCK"): Admit(1, REFRESH),
    ("gantry/live_fetch.py", "http.client"): Admit(2, FETCH),
    ("gantry/live_fetch.py", "http.client.HTTPConnection"): Admit(1, FETCH),
    ("gantry/live_fetch.py", "http.client.HTTPException"): Admit(1, FETCH),
    ("gantry/live_fetch.py", "socket"): Admit(1, FETCH),
    ("gantry/live_fetch.py", "socket.SOCK_STREAM"): Admit(1, FETCH),
    ("gantry/live_fetch.py", "socket.getaddrinfo"): Admit(1, FETCH),
    ("gantry/live_fetch.py", "socket.socket"): Admit(1, FETCH),
    ("gantry/live_fetch.py", "ssl"): Admit(1, FETCH),
    ("gantry/live_fetch.py", "ssl.PROTOCOL_TLS_CLIENT"): Admit(1, FETCH),
    ("gantry/live_fetch.py", "ssl.SSLContext"): Admit(1, FETCH),
    ("gantry/live_fetch.py", "ssl.SSLEOFError"): Admit(1, FETCH),
    ("gantry/live_fetch.py", "ssl.SSLError"): Admit(1, FETCH),
    ("gantry/live_fetch.py", "ssl.SSLZeroReturnError"): Admit(1, FETCH),
    ("gantry/serve.py", "http.server.ThreadingHTTPServer"): Admit(1, SERVE),
    ("gantry/serve.py", "http.server.BaseHTTPRequestHandler"): Admit(1, SERVE),
    ("gantry/serve.py", "http.server.HTTPServer"): Admit(1, SERVE),
    ("gantry/serve.py", "socket"): Admit(1, SERVE),
    ("gantry/serve.py", "socket.AF_INET6"): Admit(1, SERVE),
    ("gantry/serve.py", "gantry.live_fetch"): Admit(1, SERVE_FETCH),
    ("gantry/machine_serve.py", "http.server.BaseHTTPRequestHandler"): Admit(1, MACHINE_SERVE),
    ("gantry/machine_serve.py", "socket"): Admit(1, MACHINE_SERVE),
    ("gantry/machine_serve.py", "socket.AF_INET6"): Admit(1, MACHINE_SERVE),
    ("gantry/machine_serve.py", "socketserver"): Admit(1, MACHINE_SERVE),
    ("gantry/machine_serve.py", "socketserver.ThreadingTCPServer"): Admit(1, MACHINE_SERVE),
    ("gantry/http_rules.py", "signal"): Admit(1, REQUEST_RULES),
    ("gantry/http_rules.py", "signal.signal"): Admit(2, REQUEST_RULES),
    ("gantry/http_rules.py", "signal.SIGINT"): Admit(1, REQUEST_RULES),
    ("gantry/http_rules.py", "signal.SIGTERM"): Admit(1, REQUEST_RULES),
    ("gantry/cli.py", "os.environ"): Admit(2, SNAPSHOT_COMMAND),
    ("gantry/cli.py", "socket"): Admit(1, SNAPSHOT_COMMAND),
    ("gantry/cli.py", "socket.gethostname"): Admit(1, SNAPSHOT_COMMAND),
    ("gantry/claude_sessions.py", "subprocess.Popen"): Admit(1, SNAPSHOT_CLAUDE),
    ("gantry/claude_sessions.py", "subprocess.PIPE"): Admit(1, SNAPSHOT_CLAUDE),
    ("gantry/claude_sessions.py", "subprocess.DEVNULL"): Admit(2, SNAPSHOT_CLAUDE),
    ("gantry/claude_sessions.py", "subprocess.TimeoutExpired"): Admit(1, SNAPSHOT_CLAUDE),
    ("gantry/claude_sessions.py", "os.waitid"): Admit(2, SNAPSHOT_CLAUDE),
    ("gantry/claude_sessions.py", "os.P_PID"): Admit(1, SNAPSHOT_CLAUDE),
    ("gantry/claude_sessions.py", "os.WEXITED"): Admit(1, SNAPSHOT_CLAUDE),
    ("gantry/claude_sessions.py", "os.WNOHANG"): Admit(1, SNAPSHOT_CLAUDE),
    ("gantry/claude_sessions.py", "os.WNOWAIT"): Admit(1, SNAPSHOT_CLAUDE),
    ("gantry/claude_sessions.py", "os.killpg"): Admit(1, SNAPSHOT_CLAUDE),
    ("gantry/claude_sessions.py", "signal"): Admit(1, SNAPSHOT_CLAUDE),
    ("gantry/claude_sessions.py", "signal.SIGKILL"): Admit(1, SNAPSHOT_CLAUDE),
    ("gantry/claude_sessions.py", "ctypes"): Admit(1, SNAPSHOT_CLAUDE),
    ("gantry/claude_sessions.py", "ctypes.WinDLL"): Admit(1, SNAPSHOT_CLAUDE),
    ("gantry/claude_sessions.py", "ctypes.c_void_p"): Admit(1, SNAPSHOT_CLAUDE),
    ("gantry/claude_sessions.py", "ctypes.c_uint32"): Admit(1, SNAPSHOT_CLAUDE),
    ("gantry/claude_sessions.py", "ctypes.c_int"): Admit(1, SNAPSHOT_CLAUDE),
    ("gantry/claude_sessions.py", "ctypes.sizeof"): Admit(1, SNAPSHOT_CLAUDE),
    ("gantry/claude_transcripts.py", "gantry.roots.Roots"): Admit(1, SNAPSHOT_TRANSCRIPTS),
    ("gantry/claude_transcripts.py", "gantry.roots.add_root"): Admit(1, SNAPSHOT_TRANSCRIPTS),
    ("gantry/devagent_state.py", "gantry.roots.Roots"): Admit(2, f"starts from no root at all; {SNAPSHOT_STATE}"),
    ("gantry/devagent_state.py", "gantry.roots.with_file"): Admit(3, SNAPSHOT_STATE),
    ("gantry/devagent_state.py", "gantry.roots.add_root"): Admit(1, SNAPSHOT_STATE),
}

# Every module the scan must parse: the 27 under gantry/ at 39f4afa, less
# the stopgap parser, which #12 deleted. A later issue may extend this list
# but not shrink it by accident: an issue that deletes a kept module removes it
# from KEPT and BASELINE in the same reviewed change, and fixes BASELINE's count.
KEPT = frozenset({
    "gantry/__init__.py",
    "gantry/__main__.py",
    "gantry/attention.py",
    "gantry/build.py",
    "gantry/claude_sessions.py",
    "gantry/claude_transcripts.py",
    "gantry/cli.py",
    "gantry/config.py",
    "gantry/deps.py",
    "gantry/devagent_state.py",
    "gantry/estimates_file.py",
    "gantry/fences.py",
    "gantry/fires_list.py",
    "gantry/http_rules.py",
    "gantry/inputs.py",
    "gantry/lane_board.py",
    "gantry/lane_plan.py",
    "gantry/lane_states.py",
    "gantry/links.py",
    "gantry/live_data.py",
    "gantry/live_fetch.py",
    "gantry/live_page.py",
    "gantry/live_records.py",
    "gantry/live_snapshot.py",
    "gantry/machine_health.py",
    "gantry/machine_serve.py",
    "gantry/metrics.py",
    "gantry/model.py",
    "gantry/network.py",
    "gantry/planner.py",
    "gantry/portfolio_file.py",
    "gantry/priority.py",
    "gantry/render.py",
    "gantry/requirements.py",
    "gantry/roots.py",
    "gantry/schedule.py",
    "gantry/serve.py",
    "gantry/sites.py",
    "gantry/snapshot_keeper.py",
    "gantry/snapshot_writer.py",
    "gantry/stamp.py",
    "gantry/strict_json.py",
    "gantry/trace.py",
    "gantry/verification.py",
    "gantry/wbs_history.py",
    "gantry/views/__init__.py",
    "gantry/views/index.py",
    "gantry/views/lanes.py",
    "gantry/views/worksite.py",
})

# Per rule, what to do about a report; every text names roots.py and the allow-list.
REMEDY = {
    "module": "it is not on the allow-list in tests/test_confine_scan.py: a module that takes "
    "no file path goes in PLAIN_MODULES with a reason; file access goes through gantry/roots.py",
    "name": "file access goes through gantry/roots.py; a name that touches no file goes in "
    "ALLOWED_NAMES with a reason, or a reviewed use in EXCEPTIONS as Admit(uses, reason), on the "
    "allow-list in tests/test_confine_scan.py",
    "through-gantry": "another gantry module took it from a file-touching module: import what "
    "you need from where it is allowed, and file access goes through gantry/roots.py "
    "(allow-list: tests/test_confine_scan.py)",
    "star": "a star import hides which names it takes: import each name, checked against the "
    "allow-list in tests/test_confine_scan.py; file access goes through gantry/roots.py",
    "rebind": "a file-touching module used as a value escapes the name check: reach only its "
    "names on the allow-list in tests/test_confine_scan.py; file access goes through "
    "gantry/roots.py",
    "two-origins": "this module binds the name to two origins, and the scan resolves a name once per "
    "module, so a refused use can hide behind the other: give each import its own name; file access "
    "goes through gantry/roots.py (allow-list: tests/test_confine_scan.py). Fix this first: it can "
    "cause stale and count reports for the same file",
    "builtin": "this builtin reaches files or loads code: file access goes through "
    "gantry/roots.py; a reviewed use goes in EXCEPTIONS as Admit(uses, reason), on the "
    "allow-list in tests/test_confine_scan.py",
    "keyword": "it makes argparse open files named on the command line: drop it; file access "
    "goes through gantry/roots.py (allow-list: tests/test_confine_scan.py)",
    "roots-builder": "roots come from config: only gantry/roots.py builds roots, and a "
    "reviewed caller goes in EXCEPTIONS as Admit(uses, reason), on the allow-list in "
    "tests/test_confine_scan.py",
    "fetch": "it opens network connections, and a build opens none: only gantry/serve.py may import it, "
    "through EXCEPTIONS as Admit(uses, reason), on the allow-list in tests/test_confine_scan.py. A module "
    "that a build uses too takes the answers from its caller, as it takes files through gantry/roots.py",
}


class Hit(NamedTuple):
    file: str  # posix path from the package's parent: gantry/planted_open_call.py
    line: int
    name: str
    rule: str


class Report(NamedTuple):
    refused: list  # Hit, exceptions already removed
    parsed: set  # every module file the scan parsed
    stale: list  # exceptions that removed nothing: (file, name, uses admitted, why)
    miscounted: list  # exceptions with another number of hits: (file, name, uses admitted, hit lines)


def message(hit):
    return f"{hit.file}:{hit.line}: {hit.name} is refused: {REMEDY[hit.rule]}"


def not_parsed_message(file):
    return (
        f"{file}: not parsed: every module on KEPT in tests/test_confine_scan.py must be "
        "parsed, so a walk that finds nothing cannot pass"
    )


def stale_message(file, name, admitted, why):
    return (
        f"{file}: exception for {name} is stale ({why}; {admitted} admitted, 0 found): remove it from "
        "EXCEPTIONS in tests/test_confine_scan.py"
    )


def miscounted_message(file, name, admitted, lines):
    return (
        f"{file}: exception for {name}: {admitted} admitted, {len(lines)} found "
        f"(lines {', '.join(map(str, lines))}): take any added use through gantry/roots.py, or review "
        "every use and set the count in EXCEPTIONS in tests/test_confine_scan.py"
    )


class Bound(NamedTuple):
    origin: str  # dotted: a module (os.path, gantry.roots) or a name in one (os.remove)
    module: bool


def is_gantry(name):
    return name == "gantry" or name.startswith("gantry.")


def module_of(file):
    """gantry/views/index.py -> (gantry.views.index, gantry.views)."""
    parts = file[: -len(".py")].split("/")
    package = ".".join(parts[:-1])
    return (package if parts[-1] == "__init__" else ".".join(parts)), package


def import_from_module(node, package):
    """The absolute module a from-import names, relative levels resolved."""
    if not node.level:
        return node.module
    base = package.split(".")
    if node.level > 1:
        base = base[: -(node.level - 1)]
    return ".".join([*base, *([node.module] if node.module else [])])


def allowed_name(module, name):
    if f"{module}.{name}" in ALLOWED_NAMES:
        return True
    return module in OPEN_MODULES and name not in OPEN_MODULES[module]


def allowed_module(name):
    return name in PLAIN_MODULES or name in TOUCHING_MODULES or is_gantry(name)


class Package:
    """Every module's import table, and the rules that resolve a dotted name."""

    def __init__(self, modules):
        self.modules = {name for name, _, _ in modules}
        self.bound = {name: self.bindings(tree, package) for name, package, tree in modules}
        # A name's first import wins; check_origins reports any other origin.
        self.tables = {
            module: {name: bound for _, name, bound in reversed(rows)} for module, rows in self.bound.items()
        }

    def known(self, name):
        return name in PLAIN_MODULES or name in TOUCHING_MODULES or name in self.modules

    def bindings(self, tree, package):
        """(line, bound name, Bound) for every import in a module, nested ones too, in source order."""
        rows = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.asname:
                        rows.append((alias, alias.asname, Bound(alias.name, True)))
                    else:
                        top = alias.name.split(".")[0]
                        rows.append((alias, top, Bound(top, True)))
            elif isinstance(node, ast.ImportFrom):
                source = import_from_module(node, package)
                for alias in node.names:
                    if alias.name != "*":
                        full = f"{source}.{alias.name}"
                        rows.append((alias, alias.asname or alias.name, Bound(full, self.known(full))))
        rows.sort(key=lambda row: (row[0].lineno, row[0].col_offset))
        return [(alias.lineno, name, bound) for alias, name, bound in rows]

    def split(self, dotted):
        """(longest known module prefix or None, the names after it)."""
        parts = dotted.split(".")
        for i in range(len(parts), 0, -1):
            prefix = ".".join(parts[:i])
            if self.known(prefix):
                return prefix, parts[i:]
        return None, parts

    def refusal(self, dotted, seen=frozenset()):
        """(name, rule) if a reach of dotted is refused, else None."""
        prefix, rest = self.split(dotted)
        if prefix is None:
            return ".".join(rest[:2]), "module"
        if prefix in PLAIN_MODULES:
            return None
        if prefix in TOUCHING_MODULES:
            if not rest:
                return prefix, "rebind"
            return None if allowed_name(prefix, rest[0]) else (f"{prefix}.{rest[0]}", "name")
        if not rest:
            return None
        name, tail = rest[0], rest[1:]
        if prefix == "gantry.roots" and name.startswith("_"):
            return f"{prefix}.{name}", "through-gantry"  # its private helpers touch files unconfined
        if (hop := self.follow(prefix, name, seen)) is None:
            return None
        origin, seen = hop
        if self.refusal(origin, seen) or (tail and self.refusal(".".join([origin, *tail]), seen)):
            return f"{prefix}.{name}", "through-gantry"
        return None

    def canonical(self, dotted, seen=frozenset()):
        """dotted with every re-export through a gantry module followed to its origin."""
        prefix, rest = self.split(dotted)
        if prefix in self.modules and rest and (hop := self.follow(prefix, rest[0], seen)):
            origin, seen = hop
            return self.canonical(".".join([origin, *rest[1:]]), seen)
        return dotted

    def follow(self, module, name, seen):
        """(origin, seen plus this hop) for a name gantry module binds; None if unbound or a cycle."""
        bound = self.tables[module].get(name)
        if bound is None or (module, name) in seen:
            return None
        return bound.origin, seen | {(module, name)}


def chain_of(node, table):
    """(Bound, attribute names) for a Name/Attribute chain rooted at an imported name."""
    attrs = []
    while isinstance(node, ast.Attribute):
        attrs.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name) and node.id in table:
        return table[node.id], attrs[::-1]
    return None


def dotted_of(chain):
    bound, attrs = chain
    return ".".join([bound.origin, *attrs])


def names_module(node, alias, package, module):
    """Whether this name of an import statement is `module`, or a name taken from it."""
    if isinstance(node, ast.Import):
        return alias.name == module
    source = import_from_module(node, package)
    return module in (source, f"{source}.{alias.name}")


def check_imports(node, package, rules, refuse):
    for alias in node.names:
        if names_module(node, alias, package, FETCH_MODULE):
            refuse(alias, FETCH_MODULE, "fetch")
    if isinstance(node, ast.Import):
        for alias in node.names:
            if not allowed_module(alias.name):
                refuse(alias, alias.name, "module")
        return
    source = import_from_module(node, package)
    for alias in node.names:
        if alias.name == "*":
            if source in TOUCHING_MODULES or is_gantry(source):
                refuse(alias, f"{source}.*", "star")
            elif source not in PLAIN_MODULES:
                refuse(alias, source, "module")
            continue
        full = f"{source}.{alias.name}"
        if full in PLAIN_MODULES or full in TOUCHING_MODULES or source in PLAIN_MODULES:
            continue
        if source in TOUCHING_MODULES:
            if not allowed_name(source, alias.name):
                refuse(alias, full, "name")
        elif is_gantry(source):
            if found := rules.refusal(full):
                refuse(alias, *found)
        else:
            refuse(alias, source, "module")
            refuse(alias, full, "module")


def check_origins(file, rules):
    """A Hit for each import that binds a name to another origin than the file's first import of it."""
    module, _ = module_of(file)
    first = rules.tables[module]
    return [
        Hit(file, line, name, "two-origins")
        for line, name, bound in rules.bound[module]
        if bound.origin != first[name].origin
    ]


def check_module(file, tree, rules, hits):
    module, package = module_of(file)
    table = rules.tables[module]

    def refuse(node, name, rule):
        hits.append(Hit(file, node.lineno, name, rule))

    nodes = list(ast.walk(tree))
    inner, subjects = set(), set()
    for node in nodes:
        if isinstance(node, ast.Attribute):
            inner.add(id(node.value))
        elif is_literal_getattr(node) and (chain := chain_of(node.args[0], table)) and chain[0].module:
            subjects.add(id(node.args[0]))

    for node in nodes:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            check_imports(node, package, rules, refuse)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in REFUSED_BUILTINS:
            refuse(node, node.id, "builtin")
        if isinstance(node, ast.Call):
            for keyword in node.keywords:
                if keyword.arg in REFUSED_KEYWORDS:
                    refuse(keyword, keyword.arg, "keyword")
            if (chain := chain_of(node.func, table)) is not None:
                if (builder := rules.canonical(dotted_of(chain))) in ROOT_BUILDERS:
                    refuse(node, builder, "roots-builder")
            if node.args and id(node.args[0]) in subjects:
                subject = dotted_of(chain_of(node.args[0], table))
                if found := rules.refusal(f"{subject}.{node.args[1].value}"):
                    refuse(node, *found)
        if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
            continue
        if isinstance(node, (ast.Name, ast.Attribute)) and id(node) not in inner and id(node) not in subjects:
            chain = chain_of(node, table)
            if chain is not None and chain[0].module and (found := rules.refusal(dotted_of(chain))):
                refuse(node, *found)


def is_literal_getattr(node):
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "getattr"
        and len(node.args) >= 2
        and isinstance(node.args[1], ast.Constant)
        and isinstance(node.args[1].value, str)
    )


def scan(pkg_dir, exceptions=EXCEPTIONS):
    """Report every reach outside the allow-list in the package at pkg_dir."""
    prefix = Path(pkg_dir).name
    files = [(f"{prefix}/{rel}", tree) for rel, tree in package_modules(pkg_dir)]
    rules = Package([(*module_of(file), tree) for file, tree in files])
    # Never excepted, and roots.py is held to it too: other modules' names resolve through its table.
    refused = [hit for file, _ in files for hit in check_origins(file, rules)]
    hits = []
    for file, tree in files:
        if file != ROOTS_FILE:
            check_module(file, tree, rules, hits)
    parsed = {file for file, _ in files}
    used = {key: [] for key in exceptions}  # the line of each hit an exception takes; two on one line are two
    for hit in sorted(hits):
        if (hit.file, hit.name) in used:
            used[hit.file, hit.name].append(hit.line)
        else:
            refused.append(hit)
    stale, miscounted = [], []
    for (file, name), admit in sorted(exceptions.items()):
        lines = used[file, name]
        if not lines:
            why = "the module no longer uses this name" if file in parsed else "its module file does not exist"
            stale.append((file, name, admit.uses, why))
        elif len(lines) != admit.uses:
            miscounted.append((file, name, admit.uses, lines))
    return Report(sorted(refused), parsed, stale, miscounted)


def tree_failures(pkg_dir, exceptions=EXCEPTIONS):
    return failures_of(scan(pkg_dir, exceptions))


def failures_of(report):
    """The tree verdict: every refused name, unparsed kept module, and stale or miscounted exception."""
    return (
        [message(hit) for hit in report.refused]
        + [not_parsed_message(file) for file in sorted(KEPT - report.parsed)]
        + [stale_message(*entry) for entry in report.stale]
        + [miscounted_message(*entry) for entry in report.miscounted]
    )


# --- planted modules -------------------------------------------------------------


def src(*lines):
    return "\n".join(lines) + "\n"


class Fail(NamedTuple):
    id: str
    source: str
    line: int
    name: str
    rule: str
    file: str = ""  # default gantry/planted_<id>.py


class Pass(NamedTuple):
    id: str
    source: str
    file: str = ""


def plant_path(plant):
    return plant.file or f"gantry/planted_{plant.id}.py"


# Support modules other plants import from. The carriers pin the
# through-gantry rule without depending on what live modules import.
SUPPORT = (
    Pass("carrier", src("import os", "from pathlib import Path", "from pathlib import PurePosixPath")),
    Pass("zcarrier", src("import zipfile")),
    Pass("bcarrier", src("from gantry.roots import add_root")),
    Pass("ccarrier", src("from gantry import planted_carrier")),
)

# The via_roots_*, build_*, directory_roots, add_root, with_file and
# roots_annotation plants depend on gantry/roots.py's contents, and
# pure_via_config on gantry/config.py's; the carrier plants are their twins.
FAILS = (
    Fail("open_call", src('open("x")'), 1, "open", "builtin"),
    Fail(
        "path_import",
        src("from pathlib import Path", 'p = Path("x")', 'p.replace("y")', 'Path("x").read_text()'),
        1,
        "pathlib.Path",
        "name",
    ),
    Fail("os_remove", src("import os", 'os.remove("x")'), 2, "os.remove", "name"),
    Fail("from_alias", src("from os import remove as rm"), 1, "os.remove", "name"),
    Fail("module_alias", src("import os as o", 'o.listdir("x")'), 2, "os.listdir", "name"),
    Fail("subprocess_run", src("import subprocess", 'subprocess.run(["x"])'), 2, "subprocess.run", "name"),
    Fail("zipfile", src("import zipfile"), 1, "zipfile", "module"),
    # The page server's classes are allowed in gantry/serve.py alone, and its file server nowhere (#64).
    Fail("simple_handler", src("from http.server import SimpleHTTPRequestHandler"), 1,
         "http.server.SimpleHTTPRequestHandler", "name"),
    Fail("server_elsewhere", src("from http.server import ThreadingHTTPServer"), 1,
         "http.server.ThreadingHTTPServer", "name"),
    # The results reader parses with expat alone (#71); the tree and SAX parsers open files by name.
    Fail("xml_etree", src("import xml.etree.ElementTree"), 1, "xml.etree.ElementTree", "module"),
    Fail("xml_minidom", src("from xml.dom import minidom"), 1, "xml.dom.minidom", "module"),
    Fail("xml_sax", src("import xml.sax"), 1, "xml.sax", "module"),
    Fail("os_stat", src("import os", 'os.stat("x")'), 2, "os.stat", "name"),
    Fail("isfile", src("import os", 'os.path.isfile("x")'), 2, "os.path.isfile", "name"),
    Fail("isfile_from", src("from os import path as p", 'p.isfile("x")'), 2, "os.path.isfile", "name"),
    Fail("realpath", src("import os.path as p", 'p.realpath("x")'), 2, "os.path.realpath", "name"),
    Fail("which", src("import shutil", 'shutil.which("x")'), 2, "shutil.which", "name"),
    Fail("tempfile_use", src("import tempfile", "tempfile.mkstemp()"), 2, "tempfile.mkstemp", "name"),
    Fail("map_open", src("names = []", "list(map(open, names))"), 2, "open", "builtin"),
    Fail("dunder_import", src('__import__("os")'), 1, "__import__", "builtin"),
    Fail("exec_call", src('exec("x = 1")'), 1, "exec", "builtin"),
    Fail("eval_call", src('eval("1")'), 1, "eval", "builtin"),
    Fail(
        "open_field_and_call",
        src("class Leaf:", "    open: bool", "def f(p):", "    return open(p)"),
        4,
        "open",
        "builtin",
    ),
    Fail("roots_named_file", src('open("x")'), 1, "open", "builtin", "gantry/views/roots.py"),
    Fail("getattr_literal", src("import os", 'getattr(os, "remove")'), 2, "os.remove", "name"),
    Fail("getattr_chain", src("import os", 'getattr(os.path, "isfile")'), 2, "os.path.isfile", "name"),
    Fail("importlib", src("import importlib"), 1, "importlib", "module"),
    Fail("importlib_from", src("from importlib import resources"), 1, "importlib", "module"),
    Fail("importlib_dotted", src("import importlib.resources"), 1, "importlib.resources", "module"),
    Fail("logging_handlers", src("import logging.handlers"), 1, "logging.handlers", "module"),
    Fail("posixpath_exists", src("import posixpath", 'posixpath.exists("x")'), 2, "posixpath.exists", "name"),
    Fail("ntpath", src("import ntpath"), 1, "ntpath", "module"),
    Fail("urllib_request", src("import urllib.request"), 1, "urllib.request", "module"),
    Fail("urllib_chain", src("import urllib.parse", 'urllib.request.urlopen("x")'), 2, "urllib.request", "module"),
    # A network client is allowed in gantry/live_fetch.py alone (#282), in any form.
    *(
        Fail(form, src(line), 1, name, "module")
        for form, line, name in (
            ("http_client", "import http.client", "http.client"),
            ("http_client_from", "from http.client import HTTPSConnection", "http.client.HTTPSConnection"),
            ("http_client_name", "from http import client", "http.client"),
            ("socket_import", "import socket", "socket"),
            ("socket_c", "import _socket", "_socket"),
            ("ssl_import", "import ssl", "ssl"),
            ("asyncio", "import asyncio", "asyncio"),
            ("socketserver", "import socketserver", "socketserver"),
            ("ftplib", "import ftplib", "ftplib"),
            ("smtplib", "import smtplib", "smtplib"),
            ("xmlrpc_client", "import xmlrpc.client", "xmlrpc.client"),
        )
    ),
    Fail("fetch_import", src("import gantry.live_fetch"), 1, FETCH_MODULE, "fetch"),
    Fail("fetch_from", src("def f():", "    from gantry.live_fetch import fetch_all"), 2, FETCH_MODULE, "fetch"),
    Fail("fetch_name", src("from gantry import live_fetch as lf"), 1, FETCH_MODULE, "fetch"),
    Fail("fetch_relative", src("from . import live_fetch"), 1, FETCH_MODULE, "fetch"),
    Fail("fetch_views", src("from ..live_fetch import fetch_machines"), 1, FETCH_MODULE, "fetch",
         "gantry/views/planted_fetch_views.py"),
    Fail("filetype", src("import argparse", 'argparse.FileType("r")'), 2, "argparse.FileType", "name"),
    Fail(
        "subprocess_two",
        src("import subprocess", 'subprocess.run(["x"])', 'subprocess.Popen(["x"])'),
        3,
        "subprocess.Popen",
        "name",
    ),
    Fail("local_import", src("def f(p):", "    import os", "    os.remove(p)"), 3, "os.remove", "name"),
    Fail(
        "local_from_import",
        src("def f(p):", "    from os import path as q", "    q.isfile(p)"),
        3,
        "os.path.isfile",
        "name",
    ),
    Fail("json_child", src("import json.tool"), 1, "json.tool", "module"),
    Fail("urllib_parent", src("import urllib"), 1, "urllib", "module"),
    Fail("gantry_prefix", src("import gantryx"), 1, "gantryx", "module"),
    Fail("roots_private", src("from gantry.roots import _makedirs"), 1, "gantry.roots._makedirs", "through-gantry"),
    Fail(
        "fromfile_bare_name",
        src("from argparse import ArgumentParser", 'ArgumentParser(fromfile_prefix_chars="@")'),
        2,
        "fromfile_prefix_chars",
        "keyword",
    ),
    Fail("via_roots_from", src("from gantry.roots import os"), 1, "gantry.roots.os", "through-gantry"),
    Fail(
        "via_roots_attr",
        src("import gantry.roots", 'gantry.roots.os.remove("x")'),
        2,
        "gantry.roots.os",
        "through-gantry",
    ),
    Fail("via_roots_relative", src("from .roots import os"), 1, "gantry.roots.os", "through-gantry"),
    Fail(
        "via_roots_views",
        src("from ..roots import os"),
        1,
        "gantry.roots.os",
        "through-gantry",
        "gantry/views/planted_via_roots_views.py",
    ),
    Fail(
        "via_carrier",
        src("from gantry.planted_carrier import Path"),
        1,
        "gantry.planted_carrier.Path",
        "through-gantry",
    ),
    Fail(
        "via_carrier_os",
        src("from gantry.planted_carrier import os"),
        1,
        "gantry.planted_carrier.os",
        "through-gantry",
    ),
    Fail(
        "via_carrier_attr",
        src("import gantry.planted_carrier", 'gantry.planted_carrier.os.remove("x")'),
        2,
        "gantry.planted_carrier.os",
        "through-gantry",
    ),
    Fail(
        "via_zcarrier",
        src("from gantry.planted_zcarrier import zipfile"),
        1,
        "gantry.planted_zcarrier.zipfile",
        "through-gantry",
    ),
    Fail(
        "via_ccarrier_attr",
        src("import gantry.planted_ccarrier", 'gantry.planted_ccarrier.planted_carrier.os.remove("x")'),
        2,
        "gantry.planted_ccarrier.planted_carrier",
        "through-gantry",
    ),
    Fail("zipfile_from", src("from zipfile import ZipFile"), 1, "zipfile.ZipFile", "module"),
    Fail("star_unlisted", src("from zipfile import *"), 1, "zipfile", "module"),
    Fail("star_touching", src("from os import *"), 1, "os.*", "star"),
    Fail("star_gantry", src("from gantry.config import *"), 1, "gantry.config.*", "star"),
    Fail("rebind", src("import os", "x = os"), 2, "os", "rebind"),
    Fail("rebind_chain", src("import os", "osp = os.path"), 2, "os.path", "rebind"),
    Fail("pass_module", src("import os", "print(os.path)"), 2, "os.path", "rebind"),
    Fail(
        "fromfile_add_parser",
        src(
            "import argparse",
            "s = argparse.ArgumentParser().add_subparsers()",
            's.add_parser("b", fromfile_prefix_chars="@")',
        ),
        3,
        "fromfile_prefix_chars",
        "keyword",
    ),
    Fail(
        "fromfile_parser",
        src("import argparse", 'argparse.ArgumentParser(fromfile_prefix_chars="@")'),
        2,
        "fromfile_prefix_chars",
        "keyword",
    ),
    Fail(
        "directory_roots",
        src("from gantry.roots import directory_roots", 'directory_roots(["x"])'),
        2,
        "gantry.roots.directory_roots",
        "roots-builder",
    ),
    Fail("build_roots", src("from gantry.roots import Roots", "Roots(())"), 2, "gantry.roots.Roots", "roots-builder"),
    Fail(
        "build_root_alias",
        src("from gantry import roots as r", 'r.Root(None, None, "k", "file", False)'),
        2,
        "gantry.roots.Root",
        "roots-builder",
    ),
    Fail(
        "build_root_relative",
        src("from . import roots as r", 'r.Root(None, None, "k", "file", False)'),
        2,
        "gantry.roots.Root",
        "roots-builder",
    ),
    Fail(
        "add_root",
        src("from gantry.roots import add_root", 'add_root(None, "x", key="k", kind="file")'),
        2,
        "gantry.roots.add_root",
        "roots-builder",
    ),
    Fail(
        "with_file",
        src("import gantry.roots", 'gantry.roots.with_file(None, "x", key="k")'),
        2,
        "gantry.roots.with_file",
        "roots-builder",
    ),
    Fail(
        "via_bcarrier_builder",
        src("from gantry.planted_bcarrier import add_root", 'add_root(None, "x", key="k", kind="file")'),
        2,
        "gantry.roots.add_root",
        "roots-builder",
    ),
    # A name bound to two origins (#130): the scan resolves a name once per module, so either could hide a use.
    *(
        Fail(f"rebound_{form}", src(*lines), line, "os", "two-origins")
        for form, line, lines in (
            ("nested", 3, ("import os", "def f():", "    from gantry import roots as os", 'os.remove("x")')),
            ("plain", 3, ("import os", "def f():", "    import json as os", 'os.remove("x")')),
            (
                "sibling",
                5,
                ("def g(p):", "    import os", "    os.remove(p)", "def f():", "    from gantry import roots as os"),
            ),
            ("after", 3, ("import os", 'os.remove("x")', "from gantry import roots as os")),
            (
                "try",
                4,
                (
                    "try:",
                    "    import os",
                    "except ImportError:",
                    "    from gantry import roots as os",
                    'os.remove("x")',
                ),
            ),
            ("class", 3, ("import os", "class C:", "    from gantry import roots as os", 'os.remove("x")')),
            ("one_line", 1, ("import os, json as os", 'os.remove("x")')),
            # The first import by line is the one kept, not the first one ast.walk meets.
            ("above", 3, ("def f():", "    from gantry import roots as os", "import os", 'os.remove("x")')),
        )
    ),
)

PASSES = (
    Pass(
        "str_replace",
        src(
            "import os",
            "from pathlib import PurePath",
            '"a".replace("a", "b")',
            'PurePath("a")',
            'os.path.join("a", "b")',
        ),
    ),
    Pass("posixpath_join", src("import posixpath", 'posixpath.join("a", "b")')),
    Pass(
        "open_field",
        src(
            "from dataclasses import dataclass",
            "@dataclass",
            "class Leaf:",
            "    open: bool",
            "leaf = Leaf(open=True)",
            "leaf.open",
        ),
    ),
    Pass("pure_via_config", src("from gantry.config import PurePosixPath")),
    Pass("pure_via_carrier", src("from gantry.planted_carrier import PurePosixPath")),
    Pass("roots_annotation", src("from gantry.roots import Roots", "def f(roots: Roots):", "    return roots")),
    Pass("getattr_value", src("e = ValueError()", 'getattr(e, "strerror", None)')),
    Pass("getattr_allowed", src("import os", 'getattr(os.path, "join")')),
    Pass("urllib_parse", src("import urllib.parse", 'urllib.parse.quote("a")')),
    Pass("expat_from_import", src("from xml.parsers.expat import ErrorString, ExpatError, ParserCreate")),
    # Each re-exports the other's name: the re-export walk must stop, not recurse.
    Pass("cycle_a", src("from gantry.planted_cycle_b import x")),
    Pass("cycle_b", src("from gantry.planted_cycle_a import x")),
    # The same origin bound again is not a second origin.
    Pass(
        "one_origin_twice",
        src(
            "import os",
            "import os.path",
            "from gantry import roots",
            "from . import roots",
            "def f():",
            "    import os",
            "    import gantry.roots as roots",
            'os.path.join("a", "b")',
        ),
    ),
)


class Planted(NamedTuple):
    base: object
    copy: object
    report: Report
    failures: list


def copy_package(base):
    copy = base / "gantry"
    shutil.copytree(ROOT / "gantry", copy, ignore=shutil.ignore_patterns("__pycache__"))
    return copy


@pytest.fixture(scope="module")
def planted(tmp_path_factory):
    base = tmp_path_factory.mktemp("confine")
    copy = copy_package(base)
    for plant in (*SUPPORT, *FAILS, *PASSES):
        (base / plant_path(plant)).write_bytes(plant.source.encode("utf-8"))
    report = scan(copy)
    return Planted(base, copy, report, failures_of(report))


def by_file(report, file):
    return [hit for hit in report.refused if hit.file == file]


# --- the tree --------------------------------------------------------------------


@pytest.mark.verifies("gantry:SR-3", "gantry:BRule-3", "gantry:BRule-4")
def test_tree_is_confined():
    assert tree_failures(ROOT / "gantry") == []


# --- planted controls ------------------------------------------------------------


@pytest.mark.parametrize("row", FAILS, ids=[row.id for row in FAILS])
def test_planted_form_refused(planted, row):
    path = plant_path(row)
    assert Hit(path, row.line, row.name, row.rule) in planted.report.refused, by_file(planted.report, path)


def test_path_plant_fails_at_its_import_only(planted):
    hits = by_file(planted.report, "gantry/planted_path_import.py")
    assert [(hit.line, hit.name) for hit in hits] == [(1, "pathlib.Path")]


@pytest.mark.parametrize("row", PASSES, ids=[row.id for row in PASSES])
def test_planted_form_passes(planted, row):
    assert plant_path(row) in planted.report.parsed
    assert by_file(planted.report, plant_path(row)) == []


def test_message_names_file_line_and_name(planted):
    for row in FAILS:
        text = message(Hit(plant_path(row), row.line, row.name, row.rule))
        assert text in planted.failures, row.id
        assert text.startswith(f"{plant_path(row)}:{row.line}: {row.name} ")
        assert text.endswith(REMEDY[row.rule])
    for remedy in REMEDY.values():
        assert "gantry/roots.py" in remedy and "allow-list" in remedy
    assert len(set(REMEDY.values())) == len(RULES)


def test_plants_cover_every_rule(planted):
    assert set(REMEDY) == set(RULES)
    assert {row.rule for row in FAILS} == set(RULES)
    assert {hit.rule for hit in planted.report.refused} <= set(RULES)


def test_planted_copy_is_outside_the_work_tree(planted):
    assert not planted.base.resolve().is_relative_to(ROOT.resolve())
    assert list((ROOT / "gantry").rglob("planted_*.py")) == []
    assert not (ROOT / "gantry" / "views" / "roots.py").exists()
    for plant in (*SUPPORT, *FAILS, *PASSES):
        assert (planted.base / plant_path(plant)).is_file()


# --- the allow-list --------------------------------------------------------------


def test_every_entry_has_a_reason():
    reasons = [
        *PLAIN_MODULES.values(),
        *TOUCHING_MODULES.values(),
        *ALLOWED_NAMES.values(),
        *(why for inner in OPEN_MODULES.values() for why in inner.values()),
        *(admit.why for admit in EXCEPTIONS.values()),
    ]
    assert all(isinstance(why, str) and why.strip() for why in reasons)
    assert EXCEPTIONS


def test_exception_removes_only_its_own_name(planted):
    two = "gantry/planted_subprocess_two.py"
    report = scan(planted.copy, {(two, "subprocess.run"): Admit(1, "x")})
    assert Hit(two, 2, "subprocess.run", "name") not in report.refused
    assert Hit(two, 3, "subprocess.Popen", "name") in report.refused  # same file, same module
    assert Hit("gantry/planted_subprocess_run.py", 2, "subprocess.run", "name") in report.refused
    assert report.stale == []
    assert report.miscounted == []  # hits count per file: another plant uses the name too


def test_exception_for_missing_module_is_stale(planted):
    failures = tree_failures(planted.copy, {("gantry/absent.py", "os.remove"): Admit(1, "x")})
    stale = [text for text in failures if "is stale" in text]
    assert len(stale) == 1
    assert stale[0].startswith("gantry/absent.py: exception for os.remove is stale")
    assert "does not exist" in stale[0]
    assert "1 admitted, 0 found" in stale[0]


def test_exception_no_longer_used_is_stale(planted):
    one = "gantry/planted_subprocess_run.py"  # uses subprocess.run only
    exceptions = {(one, "subprocess.run"): Admit(1, "x"), (one, "subprocess.Popen"): Admit(1, "x")}
    failures = tree_failures(planted.copy, exceptions)
    stale = [text for text in failures if "is stale" in text]
    assert len(stale) == 1
    assert stale[0].startswith(f"{one}: exception for subprocess.Popen is stale")
    assert "no longer uses" in stale[0]
    assert "1 admitted, 0 found" in stale[0]


def append_lines(path, *lines):
    """Append lines to a module in a copy; the line number of the last one."""
    append_bytes(path, src(*lines))
    return path.read_bytes().count(b"\n")


def test_second_use_of_an_excepted_name_is_reported(tmp_path):
    copy = copy_package(tmp_path)
    assert tree_failures(copy) == []
    history = copy / "wbs_history.py"
    text = history.read_bytes().decode("utf-8")
    reviewed = [n for n, line in enumerate(text.split("\n"), 1) if "subprocess.run(" in line]
    assert len(reviewed) == 1
    added = append_lines(history, "", "", "def planted():", '    subprocess.run(["x"])')
    failures = tree_failures(copy)
    assert len(failures) == 1, failures
    assert failures[0].startswith(
        "gantry/wbs_history.py: exception for subprocess.run: "
        f"1 admitted, 2 found (lines {reviewed[0]}, {added})"
    )


def test_fewer_uses_than_admitted_is_reported(planted):
    one = "gantry/planted_subprocess_run.py"  # uses subprocess.run once, on line 2
    failures = tree_failures(planted.copy, {(one, "subprocess.run"): Admit(2, "x")})
    counted = [text for text in failures if "admitted" in text]
    assert len(counted) == 1, counted
    assert counted[0].startswith(f"{one}: exception for subprocess.run: 2 admitted, 1 found (lines 2)")


# --- the network (#282) ----------------------------------------------------------


@pytest.mark.verifies("gantry:BRule-3")
def test_a_network_client_in_another_module_fails(tmp_path):
    """gantry/serve.py's own entries, for the socket it listens on, admit no client there."""
    copy = copy_package(tmp_path)
    build = append_lines(copy / "build.py", "", "import http.client")
    client = append_lines(copy / "serve.py", "", "import http.client")
    again = append_lines(copy / "serve.py", "import socket")
    failures = tree_failures(copy)
    assert len(failures) == 3, failures
    assert failures[0].startswith(f"gantry/build.py:{build}: http.client is refused: ")
    assert failures[1].startswith(f"gantry/serve.py:{client}: http.client is refused: ")
    assert failures[2].startswith("gantry/serve.py: exception for socket: 1 admitted, 2 found (lines ")
    assert f", {again})" in failures[2]


def importers(pkg_dir, *modules):
    """For each of `modules`, {(file, the function the import is in, or None)} for its imports, from the statements
    themselves: the scan's table holds `import gantry.serve` as `gantry` only. A nested function is `outer.inner`."""
    found = [set() for _ in modules]
    for rel, tree in package_modules(pkg_dir):
        file = f"{Path(pkg_dir).name}/{rel}"
        _, package = module_of(file)
        imports = [(node, files) for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))
                   for module, files in zip(modules, found)
                   if any(names_module(node, alias, package, module) for alias in node.names)]
        if imports:
            functions = [(function.name, {id(node) for node in ast.walk(function)}) for function in ast.walk(tree)
                         if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef))]  # an outer one comes first
            for node, files in imports:
                files.add((file, ".".join(name for name, nodes in functions if id(node) in nodes) or None))
    return found


SERVE_COMMAND = ("gantry/cli.py", "_serve")


def leads_to_the_fetch(pkg_dir):
    """The imports by which a command other than `gantry serve` could reach the fetch, through any chain."""
    fetch, server = importers(pkg_dir, FETCH_MODULE, "gantry.serve")
    fetch = {(file, function) for file, function in fetch if file != "gantry/serve.py"}
    # The command line reaches every module, so it may import the server only in the function that runs that command.
    return fetch | (server - {SERVE_COMMAND})


@pytest.mark.verifies("gantry:BRule-3")
def test_only_serve_may_lead_to_the_fetch(tmp_path):
    assert importers(ROOT / "gantry", "gantry.serve") == [{SERVE_COMMAND}]
    assert leads_to_the_fetch(ROOT / "gantry") == set()
    copy = copy_package(tmp_path)
    append_lines(copy / "serve.py", "", "from gantry.live_fetch import fetch_machines")
    assert leads_to_the_fetch(copy) == set()  # the one module that may
    append_lines(copy / "views" / "nav.py", "", "def planted():", "    from ..live_fetch import fetch_all")
    append_lines(copy / "lane_board.py", "", "import gantry.live_fetch")
    append_lines(copy / "build.py", "", "import gantry.serve")
    append_lines(copy / "cli.py", "", "from gantry import serve", "", "def _snapshot():",
                 "    from gantry.serve import run", "    def _serve():", "        import gantry.serve")
    assert leads_to_the_fetch(copy) == {
        ("gantry/views/nav.py", "planted"), ("gantry/lane_board.py", None), ("gantry/build.py", None),
        ("gantry/cli.py", None), ("gantry/cli.py", "_snapshot"), ("gantry/cli.py", "_snapshot._serve")}


def test_only_its_command_loads_the_machine_service():
    """So no build loads a server."""
    assert importers(ROOT / "gantry", "gantry.machine_serve") == [{("gantry/cli.py", "_machine_serve")}]


# --- one origin per name ---------------------------------------------------------


def test_roots_py_is_held_to_one_origin_per_name(tmp_path):
    copy = copy_package(tmp_path)
    line = append_lines(copy / "roots.py", "", "", "def planted():", "    import json as shutil")
    failures = tree_failures(copy)
    assert len(failures) == 1, failures
    assert failures[0].startswith(f"gantry/roots.py:{line}: shutil is refused: this module binds the name to two")


def test_no_exception_admits_a_second_origin(tmp_path):
    copy = copy_package(tmp_path)
    line = append_lines(copy / "refresh.py", "", "", "def planted():", "    from gantry import roots as signal")
    key = ("gantry/refresh.py", "signal")  # an excepted name; the count is raised as a miscount report would say
    failures = tree_failures(copy, {**EXCEPTIONS, key: Admit(2, "x")})
    found = [text for text in failures if text.startswith(f"gantry/refresh.py:{line}: signal is refused: ")]
    assert len(found) == 1, failures
    assert "two origins" in found[0]


# --- the kept list ---------------------------------------------------------------


def unparsed(failures):
    return [text for text in failures if ": not parsed:" in text]


def test_empty_copy_fails_the_kept_list(planted, tmp_path):
    assert unparsed(planted.failures) == []
    empty = tmp_path / "gantry"
    empty.mkdir()
    report = scan(empty)
    assert report.parsed == set()
    assert unparsed(failures_of(report)) == [not_parsed_message(file) for file in sorted(KEPT)]


def test_one_missing_module_fails_the_kept_list(tmp_path):
    copy = copy_package(tmp_path)
    (copy / "views" / "worksite.py").unlink()
    assert unparsed(tree_failures(copy)) == [not_parsed_message("gantry/views/worksite.py")]


# The kept list at 39f4afa, spelled out a second time: KEPT may grow, never shrink.
BASELINE = frozenset({
    "gantry/__init__.py", "gantry/__main__.py", "gantry/attention.py", "gantry/build.py",
    "gantry/cli.py", "gantry/config.py", "gantry/deps.py",
    "gantry/estimates_file.py", "gantry/inputs.py", "gantry/links.py", "gantry/model.py",
    "gantry/network.py", "gantry/portfolio_file.py", "gantry/priority.py", "gantry/render.py",
    "gantry/requirements.py", "gantry/roots.py", "gantry/schedule.py", "gantry/sites.py",
    "gantry/stamp.py", "gantry/trace.py", "gantry/wbs_history.py",
    "gantry/views/__init__.py", "gantry/views/index.py", "gantry/views/worksite.py",
})


def test_kept_list_holds_the_39f4afa_modules():
    assert len(BASELINE) == 25  # 27 at 39f4afa; #12 deleted the stopgap parser; #13 deleted est_rules
    assert KEPT >= BASELINE
    for file in KEPT:
        assert (ROOT / file).is_file(), file

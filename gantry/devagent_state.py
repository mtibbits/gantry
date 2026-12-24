"""devagent's own config, state files and recorded dependencies, for the live snapshot (#279).

    read_state(names, environ) -> DevagentState

Unlike gantry.sites, which reads the devagent config that an installation's
config names, this finds devagent's folder by itself: `gantry snapshot` runs on
machines that have no installation. It reads the config, and for each project
it is given that project's two state files; nothing of any other project is
opened. docs/devagent-formats.md states the formats, docs/live-snapshot.md the
rules. Whatever cannot be read becomes a NotRead with one of REASONS, and the
rest is kept.
"""

import os
import re
import time
import tomllib
from dataclasses import dataclass
from functools import cached_property
from pathlib import PurePath

from gantry.config import ID_TOKEN_RE, PathError, classify_path, resolve_path
from gantry.live_snapshot import Dependency, NotRead
from gantry.roots import Roots, add_root, read_utf8_confined, resolved_for_comparison, with_file

KEY = "devagent"  # what a refusal calls every path here
MAX_BYTES = 1024 * 1024
# devagent replaces a state file in one step. On Windows a read at that moment is refused.
TRIES = 3 if os.name == "nt" else 1
RETRY_SECONDS = 0.05

STATE, DEPENDENCIES = "state", "dependencies"
CONFIG_MISSING = "devagent's config was not found"
CONFIG_UNREADABLE = "devagent's config cannot be read"
CONFIG_NOT_TOML = "devagent's config is not valid TOML"
HOME_RELATIVE = "DA_HOME is not an absolute path"
BAD_PROJECT = "the project's entry in devagent's config cannot be used"
FILE_UNREADABLE = "devagent's {part} file cannot be read"
FILE_NOT_TOML = "devagent's {part} file is not valid TOML"
FILE_BAD_ENTRY = "devagent's {part} file has an entry Gantry cannot use"
REASONS = (CONFIG_MISSING, CONFIG_UNREADABLE, CONFIG_NOT_TOML, HOME_RELATIVE, BAD_PROJECT,
           *(text.format(part=part) for text in (FILE_UNREADABLE, FILE_NOT_TOML, FILE_BAD_ENTRY)
             for part in (STATE, DEPENDENCIES)))

ISSUE_RE = re.compile(r"[A-Za-z0-9_-]+")  # devagent's own rule for an issue id
# How Git Bash writes a drive: devagent's scripts record `~` that way on Windows.
GIT_BASH_RE = re.compile(r"/([A-Za-z])(/.*)?", re.DOTALL)


class UnknownProject(Exception):
    """No project of this name is in devagent's config."""

    def __init__(self, name):
        super().__init__(name)
        self.name = name


@dataclass(frozen=True)
class ProjectState:
    """One named project. A None folder is one that could not be used."""

    name: str
    planning: PurePath | None  # as configured, made absolute: what is read
    planning_resolved: PurePath | None  # for comparison only
    source: PurePath | None  # resolved, for comparison only
    active: str | None
    parked: tuple[str, ...]  # the parked and the displaced issues, each once, sorted
    worktrees: tuple[tuple[PurePath, str], ...]  # (resolved folder, issue), spike worktrees included
    dependencies: tuple[Dependency, ...]
    not_read: tuple[NotRead, ...]  # at most one entry per part


@dataclass(frozen=True)
class DevagentState:
    projects: tuple[ProjectState, ...]  # the named ones, in the order given
    # The resolved source, planning and worktree folders of every other project
    # in the config, so that a session there is never taken for a named one's.
    other_folders: tuple[PurePath, ...]
    other_planning: tuple[PurePath, ...]  # of those, the planning folders
    roots: Roots  # read-only: the files read here, and each named project's planning folder

    @cached_property
    def _claims(self) -> dict:
        """{folder: the (project name, issue or None) pairs it belongs to}; the
        name is None for every project that was not named."""
        claims = {folder: {(None, None)} for folder in self.other_folders}
        for project in self.projects:
            for folder, issue in ((project.source, None), (project.planning_resolved, None), *project.worktrees):
                if folder is not None:
                    claims.setdefault(folder, set()).add((project.name, issue))
        return claims

    def owner_of(self, folder) -> tuple[str | None, str | None]:
        """The (project, issue) that `folder` is in, None for what is not known.

        The deepest recorded folder that holds it decides. When that is one of a
        project that was not named, or of two projects, it is in none. The issue is
        known only in a worktree itself, recorded for that one issue."""
        folder = resolved_for_comparison(folder) if folder is not None else None
        holding = self._holding(folder)
        claims = self._claims.get(holding, ())
        names = {name for name, _ in claims}
        if len(names) != 1:
            return None, None
        issues = {issue for _, issue in claims if issue is not None}
        return names.pop(), issues.pop() if holding == folder and len(issues) == 1 else None

    def _holding(self, resolved) -> PurePath | None:
        """The deepest recorded folder that holds a resolved one."""
        if resolved is None:
            return None
        return next((outer for outer in (resolved, *resolved.parents) if outer in self._claims), None)

    def may_be_others(self, folder) -> bool:
        """Whether `folder` is in one of a project that was not named, perhaps beside a named one's claim."""
        resolved = resolved_for_comparison(folder) if folder is not None else None
        return (None, None) in self._claims.get(self._holding(resolved), ())

    def shares_planning(self, project) -> bool:
        """Whether the project's planning folder is also that of one that was not named."""
        return project.planning_resolved in self.other_planning

    def is_foreign(self, project, issue) -> bool:
        """Whether the issue's planning folder is a folder of a project that was not named."""
        return project.planning_resolved / issue in self.other_folders


class _Unusable(Exception):
    """A value Gantry cannot use; the entry that holds it is skipped."""


# --- paths --------------------------------------------------------------------------------


def _native(text) -> str:
    match = GIT_BASH_RE.fullmatch(text) if os.name == "nt" else None
    return f"{match[1]}:{match[2] or '/'}" if match else text


def devagent_home(environ) -> PurePath | None:
    """devagent's folder: DA_HOME when it is not empty, else .claude/devagent in
    the home folder; None when that is no absolute path."""
    given = environ.get("DA_HOME", "")
    text = _native(given) if given else os.path.join(os.path.expanduser("~"), ".claude", "devagent")
    return PurePath(text) if classify_path(text, os.name) == "absolute" else None


def _config_folder(value, base) -> PurePath:
    """A folder the config names; a relative one is beside the config, as Gantry reads it everywhere."""
    if not isinstance(value, str) or not value:
        raise _Unusable
    try:
        return resolve_path(_native(value), base, flavour=os.name)
    except PathError:
        raise _Unusable from None


def _comparable_folder(path) -> PurePath:
    resolved = resolved_for_comparison(path)
    if resolved is None:
        raise _Unusable
    return resolved


# --- files --------------------------------------------------------------------------------


def _read_table(roots, path):
    """(table, None) for one TOML file, or (None, its Unread kind or "not_toml")."""
    for left in reversed(range(TRIES)):
        text, unread = read_utf8_confined(roots, path, key=KEY, limit=MAX_BYTES)
        if unread is None or unread.kind != "error" or not left:
            break
        time.sleep(RETRY_SECONDS)
    if unread is not None:
        return None, unread.kind
    try:
        return tomllib.loads(text), None
    except (ValueError, RecursionError):
        return None, "not_toml"


def _read_config(home, environ):
    """(roots, the project tables or None, why there are none)."""
    if home is None:
        return Roots(()), None, HOME_RELATIVE if environ.get("DA_HOME") else CONFIG_MISSING
    path = home / "config.toml"
    roots = with_file(Roots(()), path, key=KEY)
    table, fault = _read_table(roots, path)
    if fault is not None:
        return roots, None, {"missing": CONFIG_MISSING, "not_toml": CONFIG_NOT_TOML}.get(fault, CONFIG_UNREADABLE)
    projects = table.get("project")
    return roots, projects if isinstance(projects, dict) else {}, None


# --- one project's state --------------------------------------------------------------------


def _issue(value) -> str:
    if not isinstance(value, str) or not ISSUE_RE.fullmatch(value):
        raise _Unusable
    return value


class _Reader:
    """Collects one project's parts; the first fault of a part is the one it names."""

    def __init__(self, name):
        self.name, self.faults = name, {}

    def fault(self, part, reason):
        self.faults.setdefault(part, reason)

    def each(self, part, values, convert):
        """convert(value) for each value, less those it cannot use."""
        kept = []
        for value in values:
            try:
                kept.append(convert(value))
            except _Unusable:
                self.fault(part, FILE_BAD_ENTRY.format(part=part))
        return kept

    def table(self, part, holder, key) -> dict:
        value = holder.get(key, {})
        if isinstance(value, dict):
            return value
        self.fault(part, FILE_BAD_ENTRY.format(part=part))
        return {}

    def file(self, part, roots, path) -> dict:
        """The file's table; empty when devagent has not written it yet, or it cannot be read."""
        table, fault = _read_table(roots, path)
        if fault is not None and fault != "missing":
            self.fault(part, (FILE_NOT_TOML if fault == "not_toml" else FILE_UNREADABLE).format(part=part))
        return table or {}

    @property
    def not_read(self):
        return tuple(NotRead(part, reason, self.name) for part, reason in self.faults.items())


def _worktree(value) -> PurePath | None:
    """A recorded worktree, resolved; None for "", which records none."""
    if value == "":
        return None
    if not isinstance(value, str) or classify_path(_native(value), os.name) != "absolute":
        raise _Unusable
    return _comparable_folder(_native(value))


def _worktrees(reader, state, active) -> list:
    """(folder, issue) for each worktree the state file records.

    An issue's own table decides when it has the key, even an empty one; the
    top-level value is the active issue's. That is devagent's own rule."""
    found, recorded = [], reader.table(STATE, state, "context")
    contexts = {issue: recorded[issue] for issue in reader.each(STATE, recorded, _issue)}
    if active is not None:
        contexts.setdefault(active, {})
    for issue, table in contexts.items():
        if not isinstance(table, dict):
            reader.fault(STATE, FILE_BAD_ENTRY.format(part=STATE))
            continue
        for key in ("worktree_path", "spike_worktree_path"):
            value = table.get(key, state.get(key, "") if issue == active else "")
            found += [(folder, issue) for folder in reader.each(STATE, [value], _worktree) if folder is not None]
    return found


def _dependency(name, issue, table) -> Dependency:
    depends_on = table.get("depends_on") if isinstance(table, dict) else None
    if not isinstance(depends_on, list) or not all(isinstance(on, str) and on for on in depends_on):
        raise _Unusable
    return Dependency(name, _issue(issue), tuple(depends_on))


def _folders(entry, home) -> dict:
    """{key: (the folder as the config gives it, made absolute; the same resolved)} of
    one project, less those devagent cannot find either."""
    if not isinstance(entry, dict):
        return {}
    source = entry.get("source_dir")
    trees = entry.get("worktree_root") or (f"{source}-wt" if isinstance(source, str) and source else None)
    found = {}
    for key, value in (("source_dir", source), ("devdoc_dir", entry.get("devdoc_dir")), ("worktree_root", trees)):
        try:
            folder = _config_folder(value, home)
            found[key] = folder, _comparable_folder(folder)
        except _Unusable:
            pass
    return found


def _read_project(name, entry, reason, home, roots) -> tuple[ProjectState, Roots]:
    """One named project. `entry` is its config table; None, with the reason, when the config was not read."""
    reader = _Reader(name)
    planning = planning_resolved = source = active = None
    parked, worktrees, dependencies = [], [], []
    if reason is not None:
        reader.fault(STATE, reason)
    else:
        folders = _folders(entry, home)
        if not {"source_dir", "devdoc_dir"} <= folders.keys():
            reader.fault(STATE, BAD_PROJECT)
        _, source = folders.get("source_dir", (None, None))
        if "devdoc_dir" in folders:
            folder, resolved = folders["devdoc_dir"]
            try:
                roots = add_root(roots, folder, key=KEY, kind="directory", is_input=True, site=name)
                planning, planning_resolved = folder, resolved
            except (OSError, ValueError):
                reader.fault(STATE, BAD_PROJECT)
        path = home / "state" / f"{name}.toml"
        roots = with_file(roots, path, key=KEY)
        state = reader.file(STATE, roots, path)
        if state.get("active_issue", "") != "":
            active = next(iter(reader.each(STATE, [state["active_issue"]], _issue)), None)
        for key in ("parked", "displaced"):
            parked += reader.each(STATE, reader.table(STATE, state, key), _issue)
        worktrees = [pair for pair in _worktrees(reader, state, active) if pair[0] not in (source, planning_resolved)]
    if home is None:
        reader.fault(DEPENDENCIES, reason)
    else:
        path = home / "state" / f"{name}.depends.toml"
        roots = with_file(roots, path, key=KEY)
        recorded = reader.file(DEPENDENCIES, roots, path)
        dependencies = reader.each(DEPENDENCIES, recorded.items(), lambda item: _dependency(name, *item))
    return ProjectState(name, planning, planning_resolved, source, active, tuple(sorted(set(parked))),
                        tuple(worktrees), tuple(d for d in dependencies if d.depends_on), reader.not_read), roots


def read_state(names, environ) -> DevagentState:
    """What devagent has recorded about the projects `names`, on this machine.

    `environ` gives DA_HOME alone; the home folder is the process's. Raises
    UnknownProject for a name that is not in the config, or that no project
    can have, before any file but the config is opened."""
    names = tuple(dict.fromkeys(names))
    for name in names:
        if not ID_TOKEN_RE.fullmatch(name):  # it becomes part of a file's name
            raise UnknownProject(name)
    home = devagent_home(environ)
    roots, entries, reason = _read_config(home, environ)
    if entries is not None:
        for name in names:
            if name not in entries:
                raise UnknownProject(name)
    entries = entries or {}
    projects = []
    for name in names:
        project, roots = _read_project(name, entries.get(name), reason, home, roots)
        projects.append(project)
    others = [{key: resolved for key, (_, resolved) in _folders(entry, home).items()}
              for name, entry in entries.items() if name not in names]
    return DevagentState(
        tuple(projects),
        other_folders=tuple(dict.fromkeys(folder for found in others for folder in found.values())),
        other_planning=tuple(dict.fromkeys(found["devdoc_dir"] for found in others if "devdoc_dir" in found)),
        roots=roots)

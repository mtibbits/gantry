"""The commands Gantry shows the operator, each built here and nowhere else (#361).

Gantry runs none of them. A command is one of the fixed FORMS with checked parts in it: a part that does not
match its pattern as a whole gives no command, and the caller learns the part's name and never its value.
Nothing that a STUCK file, a snapshot or a transcript holds is shown as a command.

docs/devagent-formats.md "The commands Gantry shows" lists the forms and the devagent release each needs.
"""

import re
from string import Formatter
from typing import NamedTuple

from gantry.config import ID_TOKEN_RE
from gantry.devagent_records import OPTION_ID, QUESTION_NUMBER


class Part(NamedTuple):
    name: str  # as a message gives it
    pattern: re.Pattern  # used with fullmatch; its group, if it has one, is what goes into the command


class Form(NamedTuple):
    template: str
    parts: dict[str, Part]  # {field of the template: its part}, in the template's order


# A project is devagent's own name for it, which is the site's. An issue is its full id. It starts with a letter,
# since some devagent commands read a bare number as an issue's number, and answer.sh takes no `.` in one.
PARTS = {
    "project": Part("site name", ID_TOKEN_RE),
    "issue": Part("issue name", re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,63}")),
    "number": Part("question number", re.compile(QUESTION_NUMBER)),
    "option": Part("option id", re.compile(OPTION_ID)),
}
ORIGIN_ISSUE = Part("issue name", re.compile(r"Issue-([0-9]{1,9})"))
FORK_ISSUE = Part("issue name", re.compile(r"Issue-Fork-([0-9]{1,9})"))


def _form(template, **parts) -> Form:
    fields = [field for _, field, _, _ in Formatter().parse(template) if field is not None]
    return Form(template, {field: parts.get(field, PARTS[field]) for field in fields})


FORMS = {
    "answer": _form("/devagent:answer {project} {issue} {number} {option}"),
    "finish": _form("/devagent:answer {project} {issue} {number} --finish"),
    "mergemr": _form("/devagent:mergemr {project} {issue}"),
    "where": _form("/devagent:where {project}"),
    "clear": _form("/clear"),
    "next": _form("/devagent:next {project} --auto"),
    "open": _form("DEVAGENT_ACTIVE_PROJECT={project} DEVAGENT_ACTIVE_ISSUE={issue} claude"),
    "pull_origin": _form("/devagent:pull {project} {issue} --origin", issue=ORIGIN_ISSUE),
    "pull_fork": _form("/devagent:pull {project} {issue} --fork", issue=FORK_ISSUE),
    "resume": _form("/devagent:resume {project} {issue}"),
}

NO_COMMAND_WHY = "no command, because the {part} is not in the form the command takes"


def command(form: str, **parts: str | None) -> tuple[str | None, str | None]:
    """(the command, None), or (None, the name of the first part that is not in the form the command takes). A
    part that is None is refused; one that is missing, or that the form does not have, is the caller's bug."""
    template, wanted = FORMS[form]
    if parts.keys() != wanted.keys():
        raise TypeError(f"{form} takes {', '.join(wanted) or 'no part'}")
    checked = {}
    for field, part in wanted.items():
        match = part.pattern.fullmatch(parts[field] or "")  # no pattern takes the empty text
        if match is None:
            return None, part.name
        checked[field] = match[match.lastindex or 0]
    return template.format(**checked), None


def pull(project: str | None, issue: str | None) -> tuple[str | None, str | None]:
    """command() for the pull that starts `issue`, given by its full id: from the origin's tracker or from the
    fork's, as the id says. An id of any other shape has no such command."""
    form = "pull_fork" if FORK_ISSUE.pattern.fullmatch(issue or "") else "pull_origin"
    return command(form, project=project, issue=issue)


SHIP_STEP = "ship"
SHIP_RE = re.compile(r"MR https?://(?:(?!://)\S)+/(?:pull|merge_requests)/([0-9]{1,9})(?:\s.*)?")  # fullmatch


def ship_number(log) -> str | None:
    """The number of the pull request in the last `ship` entry of `log` (read_log's), as digits, or None.

    Only a line in the form that devagent's ship step writes counts, since another one can name another pull request.
    None does not mean that there is no pull request: a later `ship` line of another form hides an earlier one."""
    last = next((entry for entry in reversed(log) if entry.step == SHIP_STEP), None)
    match = last and SHIP_RE.fullmatch(last.message)
    return match[1] if match else None

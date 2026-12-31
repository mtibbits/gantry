"""The lane board's page, lanes.html (#288): one row for each lane, with its state in words and its open issues.

It is drawn from the plain value of gantry/lane_board.py and from nothing else, so that a server can draw the same
page from JSON (#290). docs/lane-board.md, "The page", states the words and the rules. The rows have a fixed
geometry, so the arrows are placed here and need no script.
"""

from datetime import datetime

from gantry.phases import PhaseRow
from gantry.render import Markup, asset, embed_json, esc, fill, num, stamp_html
from gantry.views import leafbox, nav
from gantry.views.worksite import _script

PAGE, TITLE = "lanes.html", "Lane board"
LINK = (TITLE, PAGE)

# The geometry, in the sheet's unit --u; the sheet repeats each number. A lane is its head and its lines of boxes.
HEAD, BOX, BOX_HIGH, GAP, DIVIDER, LINE, RULE = 374, 166, 74, 12, 26, 86, 1
PER_LINE = 6
WIDTH = HEAD + PER_LINE * (BOX + GAP) + DIVIDER

FRESH = ("current", "in_part")  # the kinds of machine whose snapshot is recent, and can get old

STATE_WORDS = {"unknown": "unknown", "needs_you": "needs you", "working": "working", "waiting": "waiting",
               "idle": "idle", "blocked": "blocked", "empty": "empty"}
MACHINE_WORDS = {
    "current": "snapshot taken {at}",
    "in_part": "snapshot taken {at}, read in part; not read: {parts}",
    "old": "old snapshot, taken {at}",
    "last_read": "no snapshot now ({reason}); the last one read was taken {at}",
    "never": "no snapshot ({reason})",
    "by_server": "not read by a build",
}
HEALTH_WORDS = {"up": "up", "strained": "strained", "down": "down", "away": "away", "unknown": "health unknown"}
OVER = "{what} at {value}, limit {limit}"
SESSION_WORDS = {"working": "working", "waiting_on_job": "waiting for its own background job",
                 "needs_operator": "waiting for you", "idle": "idle", "unknown": "in a state that is not known"}
NO_LINK_WORDS = {"no_leaf": "no leaf, so no link", "not_built": "its site is not built, so no link",
                 "not_written": "its site has no page, so no link"}
STATUS_WORDS = {"question": "holds a question", "stuck": "stuck", "new": "new", "in_progress": "in progress",
                "parked": "parked"}
NOTICE_WORDS = {
    "conflict": "{issue}: the copy in {source} has parted from the one used",
    "left_over": "{issue}: a STUCK file is left over in {source}; no machine has it any more",
    "unused_stuck": "{issue}: a STUCK file in {source} is not used: {why}",
}
NOTICE_REASONS = {"older": "a newer copy counts", "same_log": "another copy with the same log counts",
                  "parted": "the copies have parted", "not_read": "a part of the copy was not read"}

SERVER_ONLY = "not read by a build"  # the state word of a lane whose own machine only the server reads
SERVER_ONLY_WHY = "only the server reads {machine}; the issues and phases are the planning copy's"
SNAPSHOT_BY_SERVER = "snapshot not read by a build"  # what `by_server` says beside a health
MACHINE_DOWN, MACHINE_AWAY = "machine down", "machine away"  # the state words that a health gives
STRANDED, NONE_STRANDED = "stranded on {machine}: {issues}", "no issue is stranded on {machine}"
AWAY_WHY = "{machine} travels and is out of reach"
AWAY_WORKING = "; a session was working when it was last heard from"
ANSWERED = "the machine answered Prometheus in the last {n} seconds, but Gantry's service is not answering"
IS_STRAINED = "{machine} is strained."
NOT_CURRENT = "{machine} has no current snapshot."
LAST_HEARD = "Last heard from {machine} at {at}: {what}."
NEVER_HEARD = "What it was doing is not known: {machine} was never heard from."
RESTARTED = ("What it was doing is not known: {machine} has given no usable snapshot since the server started at "
             "{at}.")
SERVER_HEARD = "What it was doing is not known: only the server reads {machine}."
IN_PART_HEARD = "{machine}'s sessions were read in part: {what}."
NO_SESSION, SESSIONS_UNREAD = "no session was on its issues", "its sessions could not be read"
OWN_LATE = "{machine}'s snapshot is no longer current."
LATE_WHY = "a snapshot that the state rests on is no longer current: {machines}"
LATE_BEFORE = "Before that: {word}: {reason}"
NEXT, NEXT_UNSURE, NO_STATUS = "next", "next, but its status is not known", "status not known"
OLD_COPY = "only an old copy of its records"
HELD_BACK, NO_ISSUE, NO_LANE = "held back", "no open issue", "The lane plan gives no lane."
NO_NAME = "a session with no name"


# --- words ------------------------------------------------------------------------------------


def _time(at) -> str:
    return f"{at[:10]} {at[11:16]} UTC"


def age_words(seconds) -> str:
    """An age in the largest of days, hours and minutes of which there are two; static/lanes.js says the same."""
    if seconds < 1:
        return "just now"
    for size, unit in ((86400, "days"), (3600, "hours"), (60, "minutes")):
        if seconds >= 2 * size:
            return f"{seconds // size} {unit}"
    return f"{seconds} second{'' if seconds == 1 else 's'}"


def _sample_age(value, taken_at) -> str:
    taken, reference = (datetime.fromisoformat(at) for at in (taken_at, value["reference"]))
    seconds = int((reference - taken).total_seconds())
    if seconds < 1:
        return f", {'after' if seconds else 'at'} the sample's time"
    return f", {age_words(seconds)} before the sample's time"


def _over(figure) -> str:
    """A figure over its limit. One that would round to the limit is shown in full."""
    value, unit = f"{figure['value']:.1f}", figure["unit"]
    if float(value) <= figure["limit"]:
        value = str(figure["value"])
    what = " ".join(part for part in (figure["kind"], figure["where"]) if part)
    return OVER.format(what=what, value=value + unit, limit=f"{figure['limit']}{unit}")


def _health(machine) -> tuple[str, str]:
    """(text, markup) of a machine's health, each ready for the snapshot's words after it; empty when health is not
    configured. The link follows the word, so that a line cut to fit still shows it."""
    health, link = machine["health"], machine["link"]
    if health is None:
        return "", ""
    word, why = HEALTH_WORDS[health["health"]], "; ".join([*map(_over, health["over"]), *health["why"]])
    why = f" ({why}); " if why else "; "
    beside = "" if link is None else " " + nav.outside_link(link["label"], link["href"])
    return word + why, f'<span class="health h-{health["health"]}"><b>{esc(word)}</b>{beside}</span>{esc(why)}'


def _machine_line(value, n, machine) -> str:
    """One line for each machine; the sheet cuts it, and its tooltip has the whole text but the age and the link."""
    at, words = machine["taken_at"], MACHINE_WORDS[machine["kind"]]
    health, drawn = _health(machine)
    if health and machine["kind"] == "by_server":
        words = SNAPSHOT_BY_SERVER
    parts = [" ".join(part[key] for key in ("part", "site", "issue") if part[key] is not None) + f": {part['reason']}"
             for part in machine["not_read"]]
    said = {"reason": machine["reason"], "parts": "; ".join(parts), "at": at and _time(at)}
    shown = {key: esc(text) for key, text in said.items()}
    if at is not None:
        shown["at"] += f'<span class="age">{esc(_sample_age(value, at)) if value["sample"] else ""}</span>'
    name, title = machine["name"], f"{machine['name']}: {health}{words.format(**said)}"
    return f'<li id="machine-{n}" title="{esc(title)}">{esc(name)}: {drawn}{words.format(**shown)}</li>'


def _doing(session) -> str:
    return f"{'was ' if session['past'] else ''}{SESSION_WORDS[session['state']]}"


def _heard(machine, sessions, since) -> str | None:
    """What a lane's sessions on a machine were doing when it was last heard from, if its snapshot is not whole.
    `since` is when the server began to listen, or None."""
    name, kind = machine["name"], machine["kind"]
    if kind in ("current", "by_server"):
        return None
    if kind == "never":
        return RESTARTED.format(machine=name, at=_time(since)) if since else NEVER_HEARD.format(machine=name)
    told = "; ".join(f"a session {'' if one['past'] else 'is '}{_doing(one)} on {one['shown']}"
                     for one in sessions if one["machine"] == name)
    unread = any(part["part"] == "sessions" for part in machine["not_read"])
    if kind == "in_part":
        return IN_PART_HEARD.format(machine=name, what=told) if told and unread else None
    what = told or (SESSIONS_UNREAD if unread else NO_SESSION)
    return LAST_HEARD.format(machine=name, at=_time(machine["taken_at"]), what=what)


def _by_health(lane, machines, answered_within):
    """(state word, reason, class) that the health of a lane's machine gives instead of the state's, or None."""
    health = lane["health"]
    if health is None:
        return None
    kind, name = health["health"], health["machine"]
    if kind == "down":
        lost = [STRANDED.format(machine=one["machine"], issues=", ".join(one["issues"])) for one in health["stranded"]]
        return MACHINE_DOWN, "; ".join(lost) or NONE_STRANDED.format(machine=name), "l-stopped"
    if kind == "away":
        reason, working = AWAY_WHY.format(machine=name), health["was_working"]
        return MACHINE_AWAY, reason + AWAY_WORKING if working else reason, "l-stopped" if working else "l-away"
    if kind == "unknown" or health["silent"] is None or machines[name]["kind"] == "by_server":
        return None
    reason = health["silent"]
    if health["no_answer"]:
        reason = ANSWERED.format(n=answered_within) + (f" (on {name})" if name != lane["machine"] else "")
    return STATE_WORDS["unknown"], reason, "l-unknown"


def _state(lane, machines, value) -> tuple[str, str, str, str]:
    """(state word, reason, second line, class) of a lane, as long as no snapshot gets old."""
    name, rests_on = lane["machine"], lane["rests_on"]
    word, reason, known = STATE_WORDS[lane["state"]], lane["reason"], lane["state"] != "unknown"
    kind = machines[name]["kind"]
    if kind == "by_server" and not known and name in rests_on:
        word, reason = SERVER_ONLY, SERVER_ONLY_WHY.format(machine=name)
    word, reason, look = _by_health(lane, machines, value["answered_within"]) or (word, reason, f"l-{lane['state']}")
    health = lane["health"] or {"health": None}
    gone = health["machine"] if health["health"] in ("down", "away") else None  # the machine to speak of first
    first = [f"since {_time(lane['since'])}"] if known and lane["since"] else []
    if lane["needs"] > 1 and lane["state"] == "needs_you":
        first.append(f"{lane['needs'] - 1} more")
    told = [_heard(machines[one], lane["sessions"], value["heard_since"])
            for one in dict.fromkeys([gone or name, name, *rests_on])]
    if kind not in FRESH and name not in rests_on:
        told.insert(0, NOT_CURRENT.format(machine=name))
    if health["health"] == "strained":
        told.insert(0, IS_STRAINED.format(machine=health["machine"]))
    elif gone and machines[gone]["kind"] == "by_server":
        told.insert(0, SERVER_HEARD.format(machine=gone))
    told = " ".join(one for one in told if one)
    return word, reason, ". ".join(part for part in ("; ".join(first), told) if part), look


def _facts(issue, lane, following) -> list[str]:
    phases = issue["phases"]
    facts = [NO_LINK_WORDS[issue["no_link"]]] if issue["no_link"] else []
    if issue["not_known"] is not None:
        facts.append(f"records not known: {issue['not_known']}")
    else:
        if phases is not None and phases["why"] is not None:
            facts.append(f"phases not known: {phases['why']}")
        if issue["past"]:
            facts.append(OLD_COPY)
    if issue["waits_for"]:
        facts.append(f"waits for {', '.join(wait['text'] for wait in issue['waits_for'])}")
    if following:
        facts += [f"{machine}'s list of dependencies was not read" for machine in lane["next_unsure"]]
    return facts + ([issue["note"]] if issue["note"] else [])


# --- a lane -----------------------------------------------------------------------------------


def _cut(tag, name, text, inner=None) -> str:
    """A line that the sheet cuts to fit, with its whole text as the tooltip."""
    return f'<{tag} class="{name}" title="{esc(text)}">{esc(text) if inner is None else inner}</{tag}>'


def _block(classes, word, reason, more, before="") -> str:
    return (f'<div class="{classes}">'
            + _cut("p", "why", f"{word}: {reason}", f'<b class="word">{esc(word)}</b> {esc(reason)}')
            + _cut("p", "more", more, before + esc(more)) + "</div>")


def _head(lane, machines, value) -> str:
    """The lane's name and its state. A lane that rests on a recent snapshot also has the words for when that gets
    old, hidden; the script only switches between the two."""
    name, rests_on = lane["machine"], lane["rests_on"]
    word, reason, more, look = _state(lane, machines, value)
    own_late = late = ""
    if name not in rests_on:
        said = OWN_LATE.format(machine=name)
        own_late = _cut("span", "own-late gone", said, f"{esc(said)} ")
    if any(machines[one]["kind"] in FRESH for one in rests_on):
        late = _block("late l-unknown gone", STATE_WORDS["unknown"], LATE_WHY.format(machines=", ".join(rests_on)),
                      LATE_BEFORE.format(word=word, reason=reason))
    title = _cut("h2", "lane-name", f"{lane['name']} on {name}", f"{esc(lane['name'])} <span>on {esc(name)}</span>")
    now = _block(f"now {look}", word, reason, more, own_late)
    return f'<div class="head">{title}{now}{late}</div>'


def _box(issue, lane) -> str:
    following = lane["next"] == {"site": issue["site"], "issue": issue["issue"]}
    status = issue["stuck"] or issue["status"]
    shown = esc(issue["shown"])
    if issue["href"] is not None:
        shown = f'<a href="{esc(issue["href"])}">{shown}</a>'
    top = _cut("span", "id", issue["shown"], shown)
    if following:
        top += " " + _cut("span", "next", NEXT if status else NEXT_UNSURE)
    phases = issue["phases"]
    row = leafbox.phase_svg(PhaseRow(tuple(phases["looks"]), phases["why"])) if phases else ""
    words = STATUS_WORDS[status] if status else NO_STATUS
    marked = " stuck" if issue["stuck"] else ""
    return (f'<div class="box"><p class="top">{top}</p>{_cut("p", "name", issue["title"] or "")}'
            f'<p class="steps">{row}<span class="status{marked}">{esc(words)}</span></p>'
            f'{_cut("p", "facts", "; ".join(_facts(issue, lane, following)))}</div>')


def _held_at(lane) -> int | None:
    """The place of the lane's first held-back issue: the divider stands before it."""
    return next((n for n, issue in enumerate(lane["issues"]) if issue["held_back"]), None)


def _lines(lane) -> str:
    boxes, held_at = [_box(issue, lane) for issue in lane["issues"]], _held_at(lane)
    if held_at is not None:
        boxes[held_at] = f'<div class="held">{HELD_BACK}</div>{boxes[held_at]}'
    lines = ["".join(boxes[n:n + PER_LINE]) for n in range(0, len(boxes), PER_LINE)]
    return "".join(f'<div class="line">{line}</div>' for line in lines or [f'<p class="none">{NO_ISSUE}</p>'])


# --- the arrows -------------------------------------------------------------------------------


def _tops(lanes) -> list[int]:
    """Where each lane starts, and where the last one ends."""
    tops = [0]
    for lane in lanes:
        tops.append(tops[-1] + max(1, -(-len(lane["issues"]) // PER_LINE)) * LINE + RULE)
    return tops


def _corner(lane, top, place) -> tuple[int, int]:
    """The top left of the box at `place` of a lane that starts at `top`."""
    line, column = divmod(place, PER_LINE)
    held_at = _held_at(lane)
    shift = DIVIDER if held_at is not None and line * PER_LINE <= held_at <= place else 0
    return HEAD + column * (BOX + GAP) + shift, top + line * LINE + (LINE - BOX_HIGH) // 2


def _gap(row, x, goal) -> float:
    """Where an arrow at `x` that goes to `goal` passes a line of boxes: before one of them, or after the last."""
    gaps = [left - GAP / 2 for left, _ in row] + [max(row[-1][0] + BOX + GAP / 2, x)]
    return min(gaps, key=lambda gap: (abs(gap - x) + abs(gap - goal), abs(gap - x)))


def _stops(start, end, rows) -> list[tuple[int, float]]:
    """(top of the line, x of the gap) where an arrow passes each line of boxes between its two. It is seen there: from
    behind a box it would seem to start at that one."""
    down, x, stops = start[1] < end[1], start[0] + BOX / 2, []
    for row in rows if down else reversed(rows):
        if min(start[1], end[1]) < row[0][1] < max(start[1], end[1]):
            x = _gap(row, x, end[0] + BOX / 2)
            stops.append((row[0][1], x))
    return stops


def _path(start, end, stops) -> str:
    down, at = start[1] < end[1], start[0] + BOX / 2
    y = start[1] + BOX_HIGH * down
    parts = [f"M{num(at)},{num(y)}"]
    for top, to in [*stops, (end[1], end[0] + BOX / 2)]:
        near, far = (top, top + BOX_HIGH) if down else (top + BOX_HIGH, top)
        middle = num((y + near) / 2)
        parts += [f"C{num(at)},{middle} {num(to)},{middle} {num(to)},{num(near)}", f"V{num(far)}"]
        at, y = to, far
    return " ".join(parts[:-1])  # it ends at the edge of its box


def _apart(sources, source) -> float:
    """How far from a gap's middle the arrows from one issue pass, so that no two issues share a line in it."""
    return (sources.index(source) - (len(sources) - 1) / 2) * min(3, 9 / len(sources))


def _arrows(lanes) -> str:
    """An arrow from each issue to the one that waits for it in another lane, all under the boxes."""
    tops, arrows, passing = _tops(lanes), [], {}
    boxes = [[_corner(lane, top, place) for place in range(len(lane["issues"]) or 1)] for lane, top in zip(lanes, tops)]
    rows = [ones[n:n + PER_LINE] for ones in boxes for n in range(0, len(ones), PER_LINE)]
    for n, lane in enumerate(lanes):
        for place, issue in enumerate(lane["issues"]):
            for at in (wait["at"] for wait in issue["waits_for"]):
                if at is None or at[0] == n:
                    continue
                start, end = boxes[at[0]][at[1]], boxes[n][place]
                arrows.append((start, end, _stops(start, end, rows)))
                for stop in arrows[-1][2]:
                    passing.setdefault(stop, {})[start] = None
    if not arrows:
        return ""
    paths = "".join(
        f'<path class="wait" d="{d}" marker-end="url(#wait-end)"/>' for d in (
            _path(start, end, [(top, x + _apart([*passing[top, x]], start)) for top, x in stops])
            for start, end, stops in arrows))
    return (f'<svg class="arrows" viewBox="0 0 {WIDTH} {tops[-1]}" aria-hidden="true">'
            f'<defs>{leafbox.arrowhead("wait-end")}</defs>{paths}</svg>')


# --- the page ---------------------------------------------------------------------------------


def _notice(notice) -> str:
    source = "the planning copy"
    if notice["machine"] is not None:
        source = f"{notice['machine']}'s {'old ' if notice['past'] else ''}snapshot"
    return NOTICE_WORDS[notice["kind"]].format(
        issue=f"{notice['site']}:{notice['issue']}", source=source, why=NOTICE_REASONS.get(notice["why"]))


def _session(session) -> str:
    about = session["shown"] or session["site"]
    return (f"{session['name'] or NO_NAME} on {session['machine']}{f' ({about})' if about else ''}: {_doing(session)}"
            + (f": {session['waiting_for']}" if session["waiting_for"] else ""))


def _list(ident, heading, items) -> str:
    """A list below the lanes, or nothing when it is empty."""
    rows = "".join(f"<li>{esc(item)}</li>" for item in items)
    return f'<section class="list" id="{ident}"><h2>{heading}</h2><ul>{rows}</ul></section>' if rows else ""


def _body(value) -> str:
    machines, lanes = {machine["name"]: machine for machine in value["machines"]}, value["lanes"]
    said = "".join(_machine_line(value, n, one) for n, one in enumerate(value["machines"]))
    rows = "".join(f'<section class="lane" id="lane-{n}">{_head(lane, machines, value)}'
                   f'<div class="issues">{_lines(lane)}</div></section>' for n, lane in enumerate(lanes))
    board = (f'<div class="frame"><div class="board">{_arrows(lanes)}{rows}</div></div>' if lanes
             else f'<p class="none">{NO_LANE}</p>')
    problems = [f"{one['where']}: {one['message']}" if one["where"] else one["message"] for one in value["problems"]]
    return ((f'<ul class="machines">{said}</ul>' if said else "") + board
            + _list("problems", "Problems in the lane plan", problems)
            + _list("records", "Issue records", map(_notice, value["notices"]))
            + _list("sessions", "Sessions in no lane", map(_session, value["sessions"])))


# What `gantry serve` adds to the page (#290), each at a place that must be there exactly once.
LIVE_KINDS = DRAWN, COPY = "drawn", "copy"
LIVE_ANCHORS = POLICY_END, MAIN, BODY_END = "form-action 'none'\">", '<main class="wrap">', "</body>"


def with_live_line(page, kind, text) -> str:
    """The finished page with a line that says when its data was read, the script that asks for a newer page, and
    the policy that lets it ask. `kind` is DRAWN, or COPY for the page of the last build."""
    for anchor in LIVE_ANCHORS:
        if page.count(anchor) != 1:
            raise ValueError(f"the page must hold {anchor!r} once, not {page.count(anchor)} times")
    line = f'<p class="label" id="live" data-live="{esc(kind)}">{esc(text)}</p>'
    script = f'<script id="gantry-live">{_script("static/live.js")}</script>'
    return (page.replace(POLICY_END, "form-action 'none'; connect-src 'self'\">").replace(MAIN, MAIN + line)
            .replace(BODY_END, script + BODY_END))


def render_lanes(value) -> str:
    """The page, from the value of gantry/lane_board.py or from what JSON gives back for it."""
    return fill(asset("templates/lanes.html"), LEAF_COLOURS=leafbox.colours(), PHASE_CSS=leafbox.phases_css(),
                NAV_CSS=nav.css(), TITLE=TITLE,
                STAMP=stamp_html(value["stamp"], sample=value["sample"], from_top=True), BODY=Markup(_body(value)),
                DATA=embed_json(value), PAGE_JS=_script("static/lanes.js"))

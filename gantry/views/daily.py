"""The daily page, daily.html (#34): the fires first, at phone width, the Do list (#296), what could not be
confirmed, and the warm-up list (#33).

daily_value turns a build's fires, its warm-up list, its update record and the sites whose WBS.md is newer than
devagent's portfolio JSON into one plain value; the page is drawn from that value alone. A build says "nothing on fire"
only in sample mode: outside it a clear build says that the page has not checked its age, and static/daily.js, which
only a page outside sample mode has, checks it when the page is open (#330). with_do adds the Do list to that value;
without it the page has no part of the list.
docs/daily-screen.md, "The page", "The Do list" and "The warm-up list", states the states, the words and the rules.
"""

from datetime import datetime, timedelta, timezone

from gantry import do_list
from gantry.fires import OK_STATUSES
from gantry.links import leaf_href
from gantry.portfolio_file import WEEKDAY_NAMES
from gantry.render import Markup, asset, embed_json, esc, fill, stamp_html
from gantry.views import nav
from gantry.views.week import DAY_HEAD
from gantry.views.worksite import _script
from gantry.warmup import NOTHING_TODAY, SAYS, place_text

PAGE, TITLE = "daily.html", "Daily screen"
LINK = (TITLE, PAGE)
FIRST_FIRES = 5

HEADLINES = {
    "fires": "{fires}",
    "fires-unconfirmed": "{fires}; cannot confirm the list is complete",
    "cannot-confirm": do_list.CANNOT_TEXT,
    "unchecked": do_list.UNCHECKED_TEXT,
    "none": "nothing on fire",
    do_list.NONE_AT_BUILD: do_list.AT_BUILD_TEXT,
}
FALLBACK = "cannot confirm: the daily page could not be built"

NO_RECORD = "no data-root update recorded"
RECORD_NOT_READ = "the data-root update record could not be read"
UPDATE_FAILED = "the data-root update failed at step {index} ({program}): {reason}; data last updated {time}"
UPDATE_OLD = "the last data-root update is older than two refresh intervals; data last updated {time}"
RECORD_NO_TIME = "the data-root update record does not say when data was last updated"
RECORD_AFTER_BUILD = "the data-root update record is dated after this build"
NEVER = "never"
# The record's clock and the build's are one machine's: this much is a clock being set, not a wrong record.
AFTER_BUILD = timedelta(minutes=5)
WBS_NEWER = "{site}: WBS.md is newer than devagent's data"

SOURCE_WORDS = {"fires_list": "fires list", "p0_leaf": "P0 leaves", "stuck": "STUCK markers"}
STATUS_WORDS = {"not_read": "{what} not read", "read_with_problems": "{what} read with problems",
                "not_configured": "{what}: not configured"}
OTHER_STATUS = "{what}: {status}"
NO_SOURCES = "fires not read"

STAMP = "built {built}, {data} ({zone})"
DATA_UPDATED, DATA_NEVER = "data updated {time}", "data never updated"
DATA_UNKNOWN = "data update time unknown"

AGE_UNKNOWN, TODAY, UNDER_A_MINUTE = "age unknown", "today", "under a minute"

NO_SITE, NOT_A_SITE = "no site", "@{name} (not a site here)"
UNREADABLE = "this entry could not be read"
STILL_A_FIRE = "still a fire?"
THIS_MACHINE = "as seen by this build machine"
EVERY_REASON, MORE, ALL_FIRES = "every reason", "and {n} more", "All {n} fires"
UPDATED = "data root last updated {time}"
COUNTS = {"stuck-no-open-leaf": "{markers} on issues with no open leaf", "stuck-parked": "{markers} on parked issues"}
NOT_ALL_COUNTED = "not every marker could be counted"
COUNT_SOURCE = "the STUCK files in every site's issue folders"
WARM_UP_LABEL = f"context {THIS_MACHINE}"

DO_TITLE = "Do list"
GROUP_HEADS = {do_list.DECIDE: "Decide", do_list.QUICK: "Quick commands", do_list.START: "Start next"}
RUNNING, UNCONFIRMED_HEAD = "{n} running without you", "Could not confirm"
WHAT_TO_DO = "what to do"  # a fire's link to its item
ON_MACHINE, NO_MACHINE = "on {machine}", "machine not known: only the planning copy shows it"
LAST_SEEN, RECOMMENDED = "last seen {time}", "(recommended)"

# What the page's policy gains outside sample mode, for its script's HEAD of its own address (docs/page-safety.md).
CONNECT = Markup("; connect-src 'self'")


# --- words ------------------------------------------------------------------------------------


def count(n, noun) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


def age_words(age, date_only) -> str:
    """An age in its largest whole unit; a date-only one in days."""
    if age is None:
        return AGE_UNKNOWN
    if date_only and not age.days:
        return TODAY
    for size, unit in ((timedelta(days=1), "day"), (timedelta(hours=1), "hour"), (timedelta(minutes=1), "minute")):
        if age >= size:
            return count(age // size, unit)
    return UNDER_A_MINUTE


def _zone(at) -> str:
    offset = at.strftime("%z")
    return f"UTC{offset[:3]}:{offset[3:5]}"


def _time(at) -> str:
    return f"{at:%Y-%m-%d %H:%M} ({_zone(at)})"


def _source_text(status) -> str:
    """One source and why it was not read, or that it had nothing to read."""
    label = SOURCE_WORDS.get(status.source, status.source)
    what = label if status.site is None else f"{status.site}: {label}"
    if status.status == "absent":
        return f"{label if status.site is None else status.site}: {status.reason or 'nothing to read'}"
    text = STATUS_WORDS.get(status.status, OTHER_STATUS).format(what=what, status=status.status)
    if status.reason and status.status != "not_configured":  # its reason only names the config key
        text += f": {status.reason}"
    return text


# --- the value --------------------------------------------------------------------------------


def _build_time(built_at, local):
    """The build time at a fixed offset: that of `local`, or of the build machine, at the build. Two times in one
    named zone are subtracted as clock times, so an age across a clock change would be an hour out."""
    here = built_at.astimezone(local)
    return here.astimezone(timezone(here.utcoffset()))


def _record(result):
    """The update record, or None when there is none or it could not be read."""
    return None if result.update is None else result.update.record


def _last_update(record, built):
    """When data was last updated, in the build time's zone, or None."""
    if record is None or record.last_ok_at is None:
        return None
    return datetime.fromisoformat(record.last_ok_at).astimezone(built.tzinfo)


def _update_reason(update, built, last) -> str | None:
    """Why the update record does not show fresh data, or None when it does."""
    if update is None or update.status == "missing":
        return NO_RECORD
    if update.status != "ok":
        return RECORD_NOT_READ
    record = update.record
    if not record.ok:
        step = record.failed_step
        return UPDATE_FAILED.format(index=step.index, program=step.program, reason=step.reason,
                                    time=_time(last) if last else NEVER)
    if last is None:
        return RECORD_NO_TIME
    if last - built > AFTER_BUILD:
        return RECORD_AFTER_BUILD
    if built - last > 2 * timedelta(minutes=record.interval_minutes):
        return UPDATE_OLD.format(time=_time(last))
    return None


def _stamp(record, built, last) -> str:
    if last is not None:
        data = DATA_UPDATED.format(time=f"{last:%H:%M}" if last.date() == built.date() else f"{last:%Y-%m-%d %H:%M}")
    elif record is not None and not record.ok:
        data = DATA_NEVER
    else:
        data = DATA_UNKNOWN
    return STAMP.format(built=f"{built:%H:%M}", data=data, zone=_zone(built))


def _source_reasons(report) -> list[str]:
    reasons = [_source_text(one) for one in report.sources if one.status not in OK_STATUSES]
    return reasons if reasons or report.all_read else [NO_SOURCES]


def _href(site, key, pages) -> str | None:
    """A leaf's link, or None when its site's page was not written."""
    return leaf_href(site, key, from_top=True) if site in pages else None


def _fire(fire, pages) -> dict:
    """One fire's row. A leaf links only to a page that was written; a marker with no leaf names its issue."""
    site = fire.site
    if site is None:
        site = NO_SITE if fire.site_as_written is None else NOT_A_SITE.format(name=fire.site_as_written)
    leaf, href = fire.issue, None
    if fire.leaf_key is not None:
        leaf = fire.title if fire.title and fire.title.strip() else fire.leaf_key
        href = _href(fire.site, fire.leaf_key, pages)
    notes = [text for text, holds in ((UNREADABLE, fire.unreadable), (STILL_A_FIRE, fire.still_a_fire),
                                      (THIS_MACHINE, fire.this_machine)) if holds]
    return {"kinds": list(fire.kinds), "site": site, "age": age_words(fire.age, fire.date_only), "leaf": leaf,
            "href": href, "why": list(fire.why), "notes": notes}


def _all_counted(report) -> bool:
    """Whether the STUCK markers were read everywhere; false with no word on them, as when the fires step failed."""
    statuses = [one.status for one in report.sources if one.source == "stuck"]
    return bool(statuses) and all(status in OK_STATUSES for status in statuses)


def _count(figure, by_site, whole) -> dict:
    """One of the two counts of STUCK markers that are no fire, by site; its total is theirs."""
    return {"figure": figure, "total": sum(map(len, by_site.values())), "whole": whole,
            "sites": [{"site": site, "issues": list(issues)} for site, issues in by_site.items()]}


def _headline(fires, reasons, sample) -> tuple[str, str]:
    """(state, text): `fires` and `none` only when nothing stops confirmation."""
    if fires:
        state = "fires-unconfirmed" if reasons else "fires"
    elif reasons:
        state = "cannot-confirm"
    else:
        state = "none" if sample else "unchecked"
    return state, HEADLINES[state].format(fires=count(len(fires), "fire"), reason=reasons[0] if reasons else None)


def _freshness(result, local) -> tuple[dict, list[str]]:
    """(what the page says of its own times, what stops confirmation), outside sample mode. A check that was
    not made raises, so that it never reads as a check that found nothing."""
    if result.built_at is None or result.newer_sites is None:
        raise ValueError("the build time and the sites with a newer WBS.md are required outside sample mode")
    built = _build_time(result.built_at, local)
    record = _record(result)
    last = _last_update(record, built)
    reason = _update_reason(result.update, built, last)
    said = {"stamp": _stamp(record, built, last), "foot": result.stamp, "built_at": built.isoformat(),
            "interval_minutes": _interval(result), "updated": UPDATED.format(time=_time(last)) if last else None}
    return said, ([] if reason is None else [reason]) + [WBS_NEWER.format(site=site) for site in result.newer_sites]


def _interval(result) -> int:
    record = _record(result)
    return result.config.refresh.interval_minutes if record is None else record.interval_minutes


def _warm_up(warm, pages) -> dict:
    """The warm-up list (#33). A task links only to a page that was written."""
    if warm is None:
        raise ValueError("the warm-up list is required")
    says = SAYS[warm.status].format(reason=warm.reason) if warm.status in SAYS else None
    day = None
    if warm.status == NOTHING_TODAY:
        day = DAY_HEAD.format(weekday=WEEKDAY_NAMES[warm.day.weekday()], date=warm.day.isoformat())
    return {"status": warm.status, "says": says, "day": day,
            "tasks": [{"site": one.site, "leaf": one.leaf_key, "title": one.title,
                       "href": _href(one.site, one.leaf_key, pages), "estimate": one.estimate_text,
                       "place": place_text(one), "context": list(one.context)} for one in warm.items]}


def daily_value(result, *, local=None) -> dict:
    """The page's value, from a BuildResult: plain, so that JSON holds it. `local` is the zone of the times
    shown (None: the build machine's offset at the build). In sample mode it holds no time of the build and
    nothing of the update."""
    if result.sample_mode:
        said, reasons = {"stamp": result.stamp, "foot": None, "built_at": None, "interval_minutes": None,
                "updated": None}, []
    else:
        said, reasons = _freshness(result, local)
    report = result.fires
    reasons += _source_reasons(report)
    state, headline = _headline(report.fires, reasons, result.sample_mode)
    return {"state": state, "headline": headline, **said, "reasons": reasons,
            "fires": [_fire(one, result.pages) for one in report.fires],
            "absent": [_source_text(one) for one in report.sources if one.status == "absent"],
            "counts": [_count("stuck-no-open-leaf", report.stuck_no_open_leaf, _all_counted(report)),
                       _count("stuck-parked", report.stuck_parked, _all_counted(report))],
            "warm_up": _warm_up(result.warm_up, result.pages)}


def with_do(value, do, fires, roots) -> dict:
    """daily_value's `value` with the Do list (gantry/do_list.py), as a new value. `fires` are the report's, in the
    order of the value's; `roots` are the run's. A fire that has an item names it, and the headline of a page with no
    fire and no reason becomes what the list lets it say: in sample mode at once, and otherwise once the page's script
    has checked the page's age."""
    there = {item["anchor"] for group in do_list.GROUPS for item in do[group]}
    rows = []
    for row, fire in zip(value["fires"], fires, strict=True):
        known = fire.site is not None and fire.issue is not None
        anchor = do_list.anchor(roots, fire.site, fire.issue) if known else None
        rows.append({**row, "anchor": anchor} if anchor in there else row)
    made = {**value, "fires": rows, "do": do}
    pair = do["at_build"] or {"state": "none", "text": HEADLINES["none"]}
    if value["state"] == "none":
        made.update(state=pair["state"], headline=pair["text"])
    elif value["state"] == "unchecked":
        made["checked"] = pair
    return made


# --- the page ---------------------------------------------------------------------------------


def _leaf(text, href) -> str:
    leaf = esc(text) if href is None else f'<a href="{esc(href)}">{esc(text)}</a>'
    return f'<p class="part">{leaf}</p>'


def _row(fire) -> str:
    parts = [f'<span class="part site">{esc(fire["site"])}</span><span class="part age">{esc(fire["age"])}</span>']
    if fire["leaf"] is not None:
        parts.append(_leaf(fire["leaf"], fire["href"]))
    parts += [f'<p class="part">{esc(why)}</p>' for why in fire["why"]]
    parts += [f'<p class="part note">{esc(note)}</p>' for note in fire["notes"]]
    if "anchor" in fire:
        parts.append(f'<p class="part"><a href="#{esc(fire["anchor"])}">{WHAT_TO_DO}</a></p>')
    return f'<li class="fire" data-kind="{esc(" ".join(fire["kinds"]))}">{"".join(parts)}</li>'


def _items(texts) -> str:
    return "".join(f"<li>{esc(text)}</li>" for text in texts)


def _count_html(one) -> str:
    text = f'{COUNTS[one["figure"]].format(markers=count(one["total"], "STUCK marker"))}, {THIS_MACHINE}'
    if not one["whole"]:
        text += f"; {NOT_ALL_COUNTED}"
    sites = "".join(f'<details><summary>{esc(by["site"])}: {len(by["issues"])}</summary><ul>{_items(by["issues"])}</ul>'
                    "</details>" for by in one["sites"])
    return (f'<section data-figure="{one["figure"]}" data-source="{esc(COUNT_SOURCE)}">'
            f"<p>{text}</p>{sites}</section>")


def _task(task) -> str:
    parts = [f'<span class="part site">{esc(task["site"])}</span><span class="part">{esc(task["estimate"])}</span>',
             _leaf(task["title"], task["href"]), f'<p class="part">{esc(task["place"])}</p>']
    parts += [f'<p class="part note">{esc(line)}</p>' for line in task["context"]]
    return f'<li class="task" data-site="{esc(task["site"])}" data-leaf="{esc(task["leaf"])}">{"".join(parts)}</li>'


def _warm_up_html(warm) -> str:
    parts = ["<h2>Warm-up</h2>"]
    if warm["says"] is not None:
        parts.append(f'<p>{esc(warm["says"])}</p>')
    if warm["day"] is not None:
        parts.append(f'<h3>{esc(warm["day"])}</h3>')
    if warm["tasks"]:
        parts.append(f'<p class="label">{WARM_UP_LABEL}</p><ul class="tasks">{"".join(map(_task, warm["tasks"]))}</ul>')
    return f'<section id="warm-up" data-status="{esc(warm["status"])}">{"".join(parts)}</section>'


def _attrs(given) -> str:
    """The attributes that have a value, each after a space."""
    return "".join(f' {name}="{esc(str(one))}"' for name, one in given if one is not None)


def _state_attrs(state, checked) -> str:
    """A state as built, and the one it has once the page's script has checked the page's age."""
    return _attrs([("data-state", state)] + ([] if checked is None else [
        ("data-checked-state", checked["state"]), ("data-checked-text", checked["text"])]))


class _DoList:
    """The Do list's section (#296). Each text of a question, a STUCK file or a session goes into prose, and each
    command that Gantry built into an element of the class `command`."""

    def __init__(self, do, zone):
        self.do, self.zone = do, zone

    def html(self) -> str:
        do = self.do
        clock = [] if do["oldest"] is None else [
            ("data-oldest", do["oldest"]), ("data-limit-seconds", do["limit"]), ("data-late-text", do["late_text"])]
        parts = [f'<h2>{DO_TITLE}</h2>', f'<p id="do-state"{_state_attrs(do["state"], do["checked"])}{_attrs(clock)}>'
                 f'{esc(do["text"])}</p>']
        for group, head in GROUP_HEADS.items():
            if do[group]:
                parts.append(f'<h3>{head}</h3><ul class="items">{"".join(map(self.item, do[group]))}</ul>')
        if do["running"]:
            listed = "".join(f"<li>{self.link(one)}</li>" for one in do["running"])
            parts.append(f'<details id="running"><summary>{RUNNING.format(n=len(do["running"]))}</summary>'
                         f"<ul>{listed}</ul></details>")
        if do["unconfirmed"]:
            parts.append(f'<h3>{UNCONFIRMED_HEAD}</h3><ul id="do-unconfirmed">{_items(do["unconfirmed"])}</ul>')
        return f'<section id="do">{"".join(parts)}</section>'

    @staticmethod
    def link(one) -> str:
        text = esc(one["text"])
        return text if one["href"] is None else f'<a href="{esc(one["href"])}">{text}</a>'

    def age(self, since) -> str:
        if since is None:
            return AGE_UNKNOWN
        waited = datetime.fromisoformat(self.do["reference"]) - datetime.fromisoformat(since)
        return age_words(max(waited, timedelta(0)), False)

    def where(self, item) -> str:
        text = NO_MACHINE if item["machine"] is None else ON_MACHINE.format(machine=item["machine"])
        if item["seen"] is not None:
            text += ", " + LAST_SEEN.format(time=_time(datetime.fromisoformat(item["seen"]).astimezone(self.zone)))
        return text

    def item(self, item) -> str:
        age = f'<span class="part age">{self.age(item["since"])}</span>'
        if item["issue"] is None:  # a machine
            parts = [f'<span class="part site">{esc(item["title"])}</span>{age}']
        else:
            parts = [f'<span class="part site">{esc(item["site"])}</span><span class="part site">{esc(item["issue"])}'
                     f"</span>{age}", _leaf(item["title"], item["href"]),
                     f'<p class="part note">{esc(self.where(item))}</p>']
        parts += [f'<p class="part">{esc(why)}</p>' for why in item["why"]]
        parts += map(self.said, item["parts"])
        if any(option["command"] is not None for option in item["options"]):
            parts.append(f'<p class="part note">{do_list.ANY_SESSION}</p>')
        if item["options"]:
            parts.append(f'<ul class="options">{"".join(map(self.option, item["options"]))}</ul>')
        for step in item["steps"]:
            parts.append(f'<p class="part note">{esc(step["say"])}</p>{self.command(step["command"])}')
        if item["no_command"] is not None:
            parts.append(f'<p class="part note">{esc(item["no_command"])}</p>')
        if item["more"]:
            names = ", ".join(one["label"] for one in item["more"])
            parts.append(f'<details id="more-{esc(item["anchor"])}"><summary>{names}</summary>'
                         f'{"".join(map(self.said, item["more"]))}</details>')
        return (f'<li class="item" id="{esc(item["anchor"])}" data-kind="{esc(item["kind"])}">'
                f'{"".join(parts)}</li>')

    @staticmethod
    def said(one) -> str:
        return f'<p class="part said"><b>{esc(one["label"])}:</b> {esc(one["text"])}</p>'

    @staticmethod
    def command(text) -> str:
        return f'<p class="command">{esc(text)}</p>'

    def option(self, one) -> str:
        words = [f'<b>{esc(one["id"])}</b>', *([RECOMMENDED] if one["recommended"] else []),
                 *(f"[{esc(tag)}]" for tag in one["tags"]), esc(one["text"])]
        command = "" if one["command"] is None else self.command(one["command"])
        return f'<li class="option"><p class="said">{" ".join(words)}</p>{command}</li>'


def _top(state, headline, checked=None) -> str:
    """The banner's place and the headline, the same on the page and on the fallback page (#330)."""
    return f'<p id="banner" role="alert"></p>\n<h1{_state_attrs(state, checked)}>{esc(headline)}</h1>'


def _main(value) -> str:
    fires = value["fires"]
    sample = value["foot"] is None  # only a sample page has no second stamp at its foot
    parts = [_top(value["state"], value["headline"], value.get("checked")),
             f'<a id="every-reason" href="#reasons">{EVERY_REASON}</a>',
             stamp_html(value["stamp"], sample=True, from_top=True) if sample
             else f'<p class="label">{esc(value["stamp"])}</p>']
    if fires:
        parts.append(f'<ul id="fires" class="fires">{"".join(map(_row, fires[:FIRST_FIRES]))}</ul>')
    more = len(fires) - FIRST_FIRES
    if more > 0:
        parts.append(f'<p><a href="#all-fires">{MORE.format(n=more)}</a></p>')
    if "do" in value:
        zone = timezone.utc if sample else datetime.fromisoformat(value["built_at"]).tzinfo
        parts.append(_DoList(value["do"], zone).html())
    parts.append(f'<h2 id="reasons-head">Not confirmed</h2><ul id="reasons">{_items(value["reasons"])}</ul>')
    if value["absent"]:
        parts.append(f'<h2>Nothing to read</h2><ul id="absent">{_items(value["absent"])}</ul>')
    if value["updated"] is not None:
        parts.append(f'<h2>Data</h2><p id="update">{esc(value["updated"])}</p>')
    parts += ["<h2>STUCK markers that are not fires</h2>", *map(_count_html, value["counts"]),
              _warm_up_html(value["warm_up"])]
    if more > 0:
        parts.append(f'<section id="all-fires"><h2>{ALL_FIRES.format(n=len(fires))}</h2>'
                     f'<ul class="fires">{"".join(map(_row, fires))}</ul></section>')
    if not sample:
        parts.append(stamp_html(value["foot"], sample=False, from_top=True))
    return "\n".join(parts)


def _page(main, data, built_at, interval) -> str:
    """The page around `main`. Only a sample page has no interval, and it has no script and asks for nothing."""
    connect = script = ""
    if interval is not None:
        connect, script = CONNECT, Markup(f'<script id="gantry-page">{_script("static/daily.js")}</script>')
    attrs = _attrs((("data-built-at", built_at), ("data-interval-minutes", interval)))
    return fill(asset("templates/daily.html"), TITLE=TITLE, NAV_CSS=nav.css(), BODY_ATTRS=Markup(attrs),
                MAIN=Markup(main), DATA=embed_json(data), CONNECT=connect, SCRIPT=script)


def render_daily(value) -> str:
    """The page, from daily_value's value or from what JSON gives back for it."""
    return _page(_main(value), value, value["built_at"], value["interval_minutes"])


def fallback_page(result, *, local=None) -> str:
    """The page a build writes when the daily view fails: no record text, and of the update record only its
    interval. It has no list of reasons, which is how a script tells it from the page (#330)."""
    built = interval = None
    if not result.sample_mode:
        interval = _interval(result)
        if result.built_at is not None:
            built = _build_time(result.built_at, local).isoformat()
    main = _top("cannot-confirm", FALLBACK) + "\n" + stamp_html(
        result.stamp, sample=result.sample_mode, from_top=True)
    return _page(main, {"fallback": True}, built, interval)

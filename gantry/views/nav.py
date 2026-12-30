"""The navigation bar on every page a full build writes (#292).

A page template holds one empty SLOT, the first element of its body. A page is
rendered before the build knows which views it can link, so the slot is filled
late, by place(), as the build writes the page. A record cannot put a second
slot on a page: every value is escaped. A --site build fills it with nothing.
The last of Gantry's own entries opens the newest finished week's look-back
page, when a build wrote such pages (#300). The installation's own links, its
`[[link]]` tables, follow it (#293).
docs/worksite-page.md, "The navigation bar", states what the bar shows.
"""

from gantry.links import OUTSIDE_ATTRS
from gantry.render import esc, sheet

SLOT = "<nav></nav>"
LABEL = "Views"
INDEX = "index.html"
# Each view's file and its words in the bar, in the bar's order. The words are short, but on a phone 390 px wide
# only the entries up to Strategic fit (without Lanes): the bar is wider than that, and scrolls sideways.
VIEWS = ((INDEX, "Index"), ("daily.html", "Daily"), ("week.html", "Week plan"), ("lanes.html", "Lanes"),
         ("strategic.html", "Strategic"), ("rtm.html", "Traceability"))
SHEET = "templates/nav.css"
# More rules after SHEET's, on the pages of an installation with links of its own (#293).
OUTSIDE_SHEET = "templates/nav_outside.css"
# The look-back pages' entry (#300), after VIEWS: its file changes from week to week, so it is passed.
LOOK_BACK = "Look-back"
# How the file of every week's look-back page starts (gantry.views.look_back.week_file).
LOOK_BACK_PREFIX = "look-back-week-"
# How an outside link is marked (#293): for the eye an arrow, in its text form so that no phone draws an emoji,
# and for a screen reader the same in words.
OUTSIDE_MARK = " \u2197\ufe0e"
OUTSIDE_WORDS = ", outside link, opens in a new tab"


def css():
    """The bar's sheet, which each page's template inserts into its own <style>."""
    return sheet(SHEET)


def outside_link(label, address) -> str:
    """An outside link: one of the bar's, or a machine's beside its health on the lane board (#289)."""
    return (f'<a href="{esc(address)}" {OUTSIDE_ATTRS} aria-label="{esc(label + OUTSIDE_WORDS)}">'
            f"{esc(label + OUTSIDE_MARK)}</a>")


def bar(views, current, look_back=None, outside=()) -> str:
    """The bar linking each file of VIEWS that is in `views`, then the others below; "" when there is none.

    `current` is the file of the page that holds the bar, or None for a page in sites/: its hrefs
    go up one folder, and it marks the index's entry, which lists it. `look_back` is the file of
    the newest finished week's look-back page, or None when there is none: Gantry's last entry. That
    page marks it as itself, and the page of another week marks it as the entry that lists it.
    `outside` holds the installation's own links (LinkSettings), shown last and in order."""
    entries = [(file, label) for file, label in VIEWS if file in views]
    up, marked, mark = ("../", INDEX, "true") if current is None else ("", current, "page")
    if look_back is not None:
        entries.append((look_back, LOOK_BACK))
        if current is not None and current != look_back and current.startswith(LOOK_BACK_PREFIX):
            marked, mark = look_back, "true"
    links = []
    for file, label in entries:
        attr = f' aria-current="{mark}"' if file == marked else ""
        links.append(f'<a href="{up}{esc(file)}"{attr}>{esc(label)}</a>')
    links += [outside_link(link.label, link.address) for link in outside]
    return f'<nav aria-label="{LABEL}">{"".join(links)}</nav>' if links else ""


def place(page, views, current, look_back=None, outside=()) -> str:
    """`page` with its one slot filled by bar(views, current, look_back, outside); links in `outside` also
    add OUTSIDE_SHEET after the bar's sheet, so a page without them stays as it was."""
    if page.count(SLOT) != 1:
        raise ValueError(f"a page must hold one {SLOT}, not {page.count(SLOT)}")
    if outside:
        page = page.replace(css(), css() + sheet(OUTSIDE_SHEET), 1)
    return page.replace(SLOT, bar(views, current, look_back, outside))

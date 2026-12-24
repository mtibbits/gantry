"""The navigation bar on every page a full build writes (#292).

A page template holds one empty SLOT, the first element of its body. A page is
rendered before the build knows which views it can link, so the slot is filled
late, by place(), as the build writes the page. A record cannot put a second
slot on a page: every value is escaped. A --site build fills it with nothing.
docs/worksite-page.md, "The navigation bar", states what the bar shows.
"""

from gantry.render import esc, sheet

SLOT = "<nav></nav>"
LABEL = "Views"
INDEX = "index.html"
# Each view's file and its words in the bar, in the bar's order: short, so that the bar fits a phone.
VIEWS = ((INDEX, "Index"), ("daily.html", "Daily"), ("week.html", "Week plan"), ("lanes.html", "Lanes"),
         ("strategic.html", "Strategic"), ("rtm.html", "Traceability"))
SHEET = "templates/nav.css"


def css():
    """The bar's sheet, which each page's template inserts into its own <style>."""
    return sheet(SHEET)


def bar(views, current) -> str:
    """The bar linking each file of VIEWS that is in `views`; "" when there is none.

    `current` is the file of the page that holds the bar, or None for a page in sites/: its hrefs
    go up one folder, and it marks the index's entry, which lists it."""
    up, marked, mark = ("../", INDEX, "true") if current is None else ("", current, "page")
    links = []
    for file, label in VIEWS:
        if file in views:
            attr = f' aria-current="{mark}"' if file == marked else ""
            links.append(f'<a href="{up}{file}"{attr}>{esc(label)}</a>')
    return f'<nav aria-label="{LABEL}">{"".join(links)}</nav>' if links else ""


def place(page, views, current) -> str:
    """`page` with its one slot filled by bar(views, current)."""
    if page.count(SLOT) != 1:
        raise ValueError(f"a page must hold one {SLOT}, not {page.count(SLOT)}")
    return page.replace(SLOT, bar(views, current))

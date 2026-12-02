"""The autonomy milestone's state (#24): one leaf's state, as this build read it.

site_leaves is the one function that scans each built site's leaves.
check_portfolio takes its issue sets from it (issues_by_site) and
milestone_status takes its leaf from it, each in its own call, so on a site
built when both ran, "names no leaf" holds exactly when check_portfolio
reports milestone_no_leaf. Nothing here reads a file or the clock:
milestone_status is made from the portfolio file the build read once, its
report entries and the BuildResult. docs/strategic-page.md states the states
and their order.
"""

from dataclasses import dataclass

from gantry import strategic
from gantry.links import leaf_href

# The states in precedence order: the first that applies is the milestone's.
STATES = ("no_portfolio_file", "not_known", "not_configured", "not_readable", "unknown_project",
          "site_not_built", "no_leaf", "reached", "not_reached", "skipped")
# A found leaf's state: done is reached, skipped is skipped, any open state is not reached.
FOUND_STATES = {"done": "reached", "skipped": "skipped"}


@dataclass(frozen=True)
class MilestoneStatus:
    """One of STATES. From unknown_project on, label, site and issue are the
    milestone's; a found leaf adds its state, its href from the output
    folder's top and how many leaves carry the issue id."""

    state: str
    label: str | None = None
    site: str | None = None
    issue: str | None = None
    leaf_state: str | None = None  # the first leaf's state (model.STATE_GLYPHS' words); None when none was found
    href: str | None = None
    leaves: int = 0  # the leaves carrying the issue id; 0 when none was looked up or found
    reason: str | None = None  # why the site was not built


def site_leaves(result) -> dict:
    """{site: its leaves in WBS.md order, or None when not built}, every site in config order."""
    built = set(strategic.built_sites(result))
    return {s.name: tuple(result.inputs[s.name].data.leaves) if s.name in built else None
            for s in result.summaries}


def issues_by_site(leaves_by_site) -> dict:
    """{site: its leaves' issue: values, finished leaves included, or None}: check_portfolio's input."""
    return {name: None if leaves is None else frozenset(leaf.issue for leaf in leaves if leaf.issue is not None)
            for name, leaves in leaves_by_site.items()}


def _on_milestone(entry) -> bool:
    path = entry.key_path
    return path is not None and (path == "milestone" or path.startswith("milestone."))


def milestone_status(portfolio, portfolio_entries, result) -> MilestoneStatus:
    """The milestone's state: the first of STATES that applies."""
    if portfolio is None:
        return MilestoneStatus("no_portfolio_file")
    if not portfolio.settings_read:
        return MilestoneStatus("not_known")
    m = portfolio.milestone
    if m is None:
        # Every unusable [milestone] leaves an entry on it; an absent table leaves none.
        return MilestoneStatus("not_readable" if any(_on_milestone(e) for e in portfolio_entries)
                               else "not_configured")
    named = {"label": m.label, "site": m.project, "issue": m.issue}
    summary = next((s for s in result.summaries if s.name == m.project), None)
    if summary is None or any(e.kind == "unknown_project" and e.key_path == "milestone.project"
                              for e in portfolio_entries):
        return MilestoneStatus("unknown_project", **named)
    if summary.status != "built":
        return MilestoneStatus("site_not_built", reason=summary.reason, **named)
    found = [leaf for leaf in site_leaves(result)[m.project] if leaf.issue == m.issue]
    if not found:
        return MilestoneStatus("no_leaf", **named)
    leaf = found[0]  # the first in file order, as a foreign entry naming a duplicated issue resolves (#11)
    return MilestoneStatus(FOUND_STATES.get(leaf.state, "not_reached"), leaf_state=leaf.state,
                           href=leaf_href(m.project, leaf.key, from_top=True), leaves=len(found), **named)

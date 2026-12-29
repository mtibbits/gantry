"""The build stamp and the sample-mode test (#11).

Every page and the index carry a stamp: when they were built, the as-of
date and, since the build reads devagent's portfolio JSON (#12), when
devagent wrote it (its `generated_at`). In sample mode the stamp names only
the as-of date, so two builds of the same sample data write the same bytes. Sample mode holds when every root
of the run resolves inside the sample directory, `samples/` under the gantry
root: `outside(config_roots(config), sample_dir())` is empty, the one
definition #59's confinement uses too. A copy of the samples anywhere else is
never sample mode, and neither is a config that gives a machine (#282) or
Prometheus (#287) an address. No flag or config key switches it on.
docs/worksite-page.md states the stamp.
"""

from datetime import datetime, timezone

from gantry.roots import CONFIG_KEY, outside, sample_dir
from gantry.sites import config_roots, shown

SAMPLE_STAMP = "sample data as of {date}"
BUILT_STAMP = "built {when}; data as of {date}"
# Appended to BUILT_STAMP (#12): a stale document still builds with exit 0; this line shows the data time,
# and build.wbs_newer reports a WBS.md modified after it (#205).
DATA_WRITTEN = "; devagent data written {when}"
UTC_MINUTES = "%Y-%m-%d %H:%M UTC"


def _label(root) -> str:
    """How a reason names a root: by its key or file kind, never its path."""
    if root.key == CONFIG_KEY:
        return "the Gantry config"
    if root.key == "devagent_config":
        return "the devagent config"
    if root.key == "devdoc_dir":
        return f"devdoc_dir of {shown(root.site)}"
    return root.key


def path_labels(roots) -> list[tuple[str, str]]:
    """(path, label) for each root's path, as configured and as resolved, the
    longest text first: what public_text replaces.

    Each path is there as str(), as_posix() and repr() write it (#127), the last
    without its quotes. A text that is some root's str() keeps that root's label,
    whichever other root it also spells."""
    pairs = {}
    for root in roots.roots:
        for path in (str(root.given), str(root.path)):
            pairs.setdefault(path, _label(root))
    for root in roots.roots:
        for path in (root.given, root.path):
            for text in (path.as_posix(), repr(str(path))[1:-1]):
                pairs.setdefault(text, _label(root))
    return sorted(pairs.items(), key=lambda pair: len(pair[0]), reverse=True)


def label_paths(text: str, labels) -> str:
    """`text` with each path of `labels` (path_labels') replaced by its label."""
    for path, label in labels:
        text = text.replace(path, label)
    return text


def public_text(text: str, roots) -> str:
    """`text` with each root's path replaced by its label. For many texts, call
    path_labels once and label_paths for each."""
    return label_paths(text, path_labels(roots))


def sample_mode(config, *, samples=None, roots=None) -> bool:
    """Whether every root of the run resolves inside the sample directory, and neither a machine (#282) nor
    Prometheus (#287) has an address: what a service answers is not sample data."""
    services = (*config.machines.values(), config.prometheus)
    if any(service is not None and service.url is not None for service in services):
        return False
    if samples is None:
        # The module global at call time, so a test can patch it.
        samples = sample_dir()
    if roots is None:
        roots = config_roots(config)
    return not outside(roots, samples)


def _aware(when, what):
    if when.tzinfo is None or when.utcoffset() is None:
        raise ValueError(f"the {what} must be timezone-aware")
    return when.astimezone(timezone.utc).strftime(UTC_MINUTES)


def stamp_text(config, *, generated_at, now=None, samples=None, roots=None) -> str:
    """The stamp every page and the index carry. `generated_at` is the portfolio JSON's
    (required: a caller cannot leave the data time out by default); it and `now` must be
    timezone-aware. `roots` is the run's, when the caller has built them already."""
    if now is None:
        now = datetime.now(timezone.utc)
    when, written = _aware(now, "build time"), _aware(generated_at, "document's generation time")
    date = config.as_of.isoformat()
    if sample_mode(config, samples=samples, roots=roots):
        return SAMPLE_STAMP.format(date=date)
    return BUILT_STAMP.format(when=when, date=date) + DATA_WRITTEN.format(when=written)

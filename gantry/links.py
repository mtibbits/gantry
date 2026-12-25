"""Leaf anchors and page hrefs: the one encoding every view links with (#11).

A leaf's anchor is `leaf-` and its key percent-encoded with nothing kept
safe, so an anchor holds no whitespace or markup. A worksite page is
`sites/<name>.html` under the output folder, and every href is relative to
the page that holds it: `from_top=False` between pages in `sites/`,
`from_top=True` from a page at the output folder's top level, such as the
index. docs/worksite-page.md states the forms.

id_href is the one rule for where a requirement ID links (#21): to the page
of the site whose namespace it is, when that is another site with a page in
this build, and never for br_namespace, which a site may share.

An outside link is the exception to "relative" (#293): an absolute address the
installation config lists. ADDRESS_RE is the one rule for what it may look
like, used with fullmatch on the value as written; tests/page_safety.py holds
the same string.
"""

import re
from urllib.parse import quote

# The parts of an outside link's address. Explicit ASCII ranges only: \d and \w differ between Python and JavaScript.
_HOST = r"[a-z0-9-]+(?:\.[a-z0-9-]+)*"
_PORT = r"(?::(?:[1-9][0-9]{0,3}|[1-5][0-9]{4}|6[0-4][0-9]{3}|65[0-4][0-9]{2}|655[0-2][0-9]|6553[0-5]))?"
_SEGMENTS = r"(?:/(?!\.\.?(?![A-Za-z0-9._~-]))[A-Za-z0-9._~-]+)*"  # no segment is "." or ".."
_QUERY = r"(?:\?[A-Za-z0-9._~&=-]+)?"
ADDRESS_PATTERN = "https?://" + _HOST + _PORT + _SEGMENTS + "/?" + _QUERY
ADDRESS_RE = re.compile(ADDRESS_PATTERN)
# What every outside link carries: a new tab, and nothing that tells the other site where it was opened from.
OUTSIDE_ATTRS = 'target="_blank" rel="noopener noreferrer"'


def leaf_anchor(key: str) -> str:
    return "leaf-" + quote(key, safe="")


def page_href(site: str, *, from_top: bool) -> str:
    return ("sites/" if from_top else "") + quote(site, safe="") + ".html"


def leaf_href(site: str, key: str, *, from_top: bool) -> str:
    return page_href(site, from_top=from_top) + "#" + leaf_anchor(key)


def id_href(rid, page_site: str, built, br_namespace: str) -> str | None:
    """The href of requirement ID `rid` on page_site's page, or None when it stays plain text."""
    ns = rid.namespace
    if ns == page_site or ns == br_namespace or ns not in built:
        return None
    return page_href(ns, from_top=False)

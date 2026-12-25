"""The installation's own links (#293): the `[[link]]` list, the address grammar, the page
checkers' one exception for them, and the links in the navigation bar."""

import time

import pytest

from gantry import links
from gantry.config import ADDRESS_MAX, CONFIG_VERSION, ConfigError, LinkSettings, load_config
from helpers_config import write_config

SL = "/"
PROTOCOL_RELATIVE = SL * 2 + "x.example/a"
FILE_URL = "file" + ":" + SL * 3 + "x.html"
ROOT_RELATIVE = SL + "x.html"
ARABIC_ONE = chr(0x661)

# (id, address, accepted): the outside-link address grammar, which both checkers and the config share.
ADDRESSES = [
    ("no-path", "https://x.example", True),
    ("no-path-slash", "https://x.example/", True),
    ("path", "https://x.example/a/b.html", True),
    ("path-slash", "https://x.example/a/", True),
    ("query-no-path", "https://x.example?a=1", True),
    ("query-after-slash", "https://x.example/?a=1", True),
    ("path-and-query", "https://x.example/a?view=all&range=day-1_2.3~4", True),
    ("http-host-port", "http://garage:3000", True),
    ("port-max", "https://x.example:65535/a", True),
    ("xn-host", "https://xn--bcher-kva.example/a", True),
    ("three-dots", "https://x.example/...", True),
    ("dot-name", "https://x.example/.well-known/a", True),
    ("javascript", "javascript:alert(1)", False),
    ("data", "data:text/html,x", False),
    ("file", FILE_URL, False),
    ("relative", "x.html", False),
    ("root-relative", ROOT_RELATIVE, False),
    ("protocol-relative", PROTOCOL_RELATIVE, False),
    ("user", "https://me@x.example/a", False),
    ("user-and-password", "https://me:hunter2@x.example/a", False),
    ("leading-space", " https://x.example/a", False),
    ("trailing-newline", "https://x.example/a\n", False),
    ("tab-inside", "https://x.example/a\tb", False),
    ("c1-control", "https://x.example/a" + chr(0x85), False),
    ("upper-scheme", "HTTPS://x.example/a", False),
    ("upper-host", "https://X.example/a", False),
    ("empty-host", "https://", False),
    ("empty-host-label", "https://x..example/a", False),
    ("port-0", "https://x.example:0/a", False),
    ("port-leading-zero", "https://x.example:08443/a", False),
    ("port-65536", "https://x.example:65536/a", False),
    ("two-slashes-no-path", "https://x.example" + SL * 2, False),
    ("two-slashes-after-path", "https://x.example/a" + SL * 2, False),
    ("empty-segment", "https://x.example/a" + SL * 2 + "b", False),
    ("dot-last", "https://x.example/a/.", False),
    ("dots-last", "https://x.example/a/..", False),
    ("dots-middle", "https://x.example/a/../b", False),
    ("dots-slash", "https://x.example/../", False),
    ("dots-before-query", "https://x.example/..?a=1", False),
    ("percent-dots", "https://x.example/%2e%2e/a", False),
    ("fragment", "https://x.example/a#b", False),
    ("empty-query", "https://x.example/a?", False),
    ("query-quote", 'https://x.example/a?b="', False),
    ("query-single-quote", "https://x.example/a?b='", False),
    ("query-space", "https://x.example/a?b= c", False),
    ("query-less-than", "https://x.example/a?b=<", False),
    ("query-backslash", "https://x.example/a?b=" + chr(92), False),
    ("query-percent", "https://x.example/a?b=%20", False),
    ("query-slash", "https://x.example/a?b=/", False),
    ("query-second-mark", "https://x.example/a?b=1?c", False),
    ("non-ascii-digit-port", "https://x.example:8" + ARABIC_ONE, False),
    ("non-ascii-digit-path", "https://x.example/" + ARABIC_ONE, False),
]
ACCEPTED = [address for _, address, ok in ADDRESSES if ok]
REFUSED = [address for _, address, ok in ADDRESSES if not ok]


def toml(text):
    """`text` as a TOML basic string: every character but a printable ASCII one escaped."""
    return '"' + "".join(c if " " <= c <= "~" and c not in '"\\' else f"\\U{ord(c):08x}" for c in text) + '"'


def link_tables(*links):
    """`[[link]]` tables, one per (label, address)."""
    return "".join(f"\n[[link]]\nlabel = {toml(label)}\naddress = {toml(address)}\n"
                   + ("allow_http = true\n" if address.startswith("http:") else "") for label, address in links)


# --- the config list ------------------------------------------------------------------


@pytest.mark.parametrize(("address", "accepted"), [row[1:] for row in ADDRESSES], ids=[row[0] for row in ADDRESSES])
def test_config_reads_the_table(tmp_path, address, accepted):
    path = write_config(tmp_path, tail=link_tables(("A page", address)))
    if accepted:
        assert load_config(path).links == (LinkSettings("A page", address, address.startswith("http:")),)
        return
    with pytest.raises(ConfigError) as refused:
        load_config(path)
    message = str(refused.value).removeprefix(str(path))
    assert "key 'link[1].address' must be an address such as " in message
    # The message's own example is an address too.
    assert address not in message.replace("https://monitor.example/", "") and "hunter2" not in message


def test_http_needs_allow_http(tmp_path):
    table = '\n[[link]]\nlabel = "Garage"\naddress = "http://garage:3000/secret-path"\n'
    for name, tail in (("absent", ""), ("false", "allow_http = false\n")):
        with pytest.raises(ConfigError, match=r"key 'link\[1\]\.address' is http: write https, or set allow_http = true"
                           ) as refused:
            load_config(write_config(tmp_path / name, tail=table + tail))
        assert "secret-path" not in str(refused.value)
    (link,) = load_config(write_config(tmp_path / "true", tail=table + "allow_http = true\n")).links
    assert link == LinkSettings("Garage", "http://garage:3000/secret-path", True)


def test_links_load_in_order(tmp_path):
    assert load_config(write_config(tmp_path / "none")).links == ()
    assert load_config(write_config(tmp_path / "empty", link="[]")).links == ()
    longest = "https://x.example/" + "a" * (ADDRESS_MAX - len("https://x.example/"))
    assert len(longest) == ADDRESS_MAX == 2048
    eight = [(f"Page {n}", f"https://x.example/{n}") for n in range(7)] + [("L" * 30, longest)]
    config = load_config(write_config(tmp_path / "eight", tail=link_tables(*eight)))
    assert [(link.label, link.address) for link in config.links] == eight
    assert config.config_version == CONFIG_VERSION == 2
    inline = 'link = [{label = "Page 0", address = "https://x.example/0"}]\n'
    assert load_config(write_config(tmp_path / "inline", tail=inline)).links == config.links[:1]


def test_pattern_is_linear():
    for worst in ("https://" + "a." * 50000 + "!", "https://x.example" + "/a" * 50000 + "!",
                  "https://x.example/" + "." * 100000 + "!", "https://x.example?" + "a" * 100000 + "!",
                  "https://" + "a" * 100000 + "!"):
        start = time.process_time()
        assert links.ADDRESS_RE.fullmatch(worst) is None
        assert time.process_time() - start < 2

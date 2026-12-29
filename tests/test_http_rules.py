"""The request rules two servers share (#338): gantry/http_rules.py, and that both servers use them.

What the rules answer over a socket is tests/test_serve.py's to judge, through gantry serve, and
tests/test_machine_serve.py's, through gantry machine-serve.
"""

import inspect
import ipaddress
import json
import os
import subprocess
import sys

import pytest

from gantry import http_rules, machine_serve, serve
from helpers_demo import child_env
from test_confine_scan import EXCEPTIONS, PLAIN_MODULES
from test_samples import ROOT
from test_serve import free_port, quick_shutdown, request, running, site, with_serve  # noqa: F401 (two are fixtures)

CON_3 = pytest.mark.verifies("gantry:CON-3")

# The parts of the standard library that serve requests.
SERVER_PARTS = ("asyncio", "http.server", "socketserver", "wsgiref", "xmlrpc")

REFUSED = {
    "v4-unspecified": ("0.0.0.0", http_rules.WHY_UNSPECIFIED),
    "v6-unspecified": ("::", http_rules.WHY_UNSPECIFIED),
    "v6-unspecified-0": ("::0", http_rules.WHY_UNSPECIFIED),
    "mapped-unspecified": ("::ffff:0.0.0.0", http_rules.WHY_UNSPECIFIED),
    "mapped-unspecified-hex": ("::ffff:0:0", http_rules.WHY_UNSPECIFIED),
    "mapped": ("::ffff:127.0.0.1", http_rules.WHY_MAPPED),
    "empty": ("", http_rules.WHY_NOT_LITERAL),
    "host-name": ("localhost", http_rules.WHY_NOT_LITERAL),
    "short": ("127.1", http_rules.WHY_NOT_LITERAL),
    "zone": ("fe80::1%eth0", http_rules.WHY_NOT_LITERAL),
    "line-break": ("127.0.0.1\n", http_rules.WHY_NOT_LITERAL),
}


@CON_3
@pytest.mark.parametrize("row", sorted(REFUSED), ids=sorted(REFUSED))
def test_listen_address_refuses(row):
    text, why = REFUSED[row]
    with pytest.raises(http_rules.AddressRefused) as refused:
        http_rules.listen_address(text)
    assert refused.value.why == why
    assert refused.value.address == (None if why == http_rules.WHY_NOT_LITERAL else ipaddress.ip_address(text))


@pytest.mark.parametrize("server", [serve._Server, machine_serve._Server], ids=["serve", "machine-serve"])
def test_both_servers_take_the_listener_settings(server):
    assert (server.daemon_threads, server.request_queue_size) == (True, 128)
    # True on Windows would let a second listener take the same port.
    assert server.allow_reuse_address is (os.name != "nt")


def test_each_refusal_has_a_reason_of_its_own():
    assert len({http_rules.WHY_NOT_LITERAL, http_rules.WHY_UNSPECIFIED, http_rules.WHY_MAPPED}) == 3


@CON_3
@pytest.mark.parametrize("text", ["127.0.0.1", "::1"])
def test_listen_address_gives_the_address(text):
    assert http_rules.listen_address(text) == ipaddress.ip_address(text)


class Planted(Exception):
    pass


@CON_3
def test_gantry_serve_uses_the_shared_rules(site, monkeypatch, capsys):  # noqa: F811
    shared = {name for name, value in vars(http_rules.Answers).items() if inspect.isfunction(value)}
    assert len(shared) == 9
    assert issubclass(serve._Handler, http_rules.Answers)
    assert shared.isdisjoint(vars(serve._Handler))
    assert "timeout" not in vars(serve._Handler) and serve._Handler.timeout == http_rules.READ_TIMEOUT_SECONDS == 10

    with running(site.config) as server:
        assert request(server, "/").status == 200
        with monkeypatch.context() as patch:
            patch.setattr(http_rules, "host_allowed", lambda *args: False)
            assert request(server, "/").status == 421

    config = with_serve(site.config, "127.0.0.1", free_port())

    def refuses(*args, **kwargs):
        raise Planted

    with monkeypatch.context() as patch:
        patch.setattr(serve, "listen_address", refuses)
        with pytest.raises(Planted):
            serve.run(config, until=lambda: None)

    def closes(server, *args, **kwargs):  # so no port or thread outlives the test
        server.shutdown()
        server.server_close()
        raise Planted

    monkeypatch.setattr(serve, "serve_until_stopped", closes)
    with pytest.raises(Planted):
        serve.run(config, until=lambda: None)
    assert capsys.readouterr().out == ""


@CON_3
def test_gantry_machine_serve_uses_the_shared_rules():
    shared = {name for name, value in vars(http_rules.Answers).items() if inspect.isfunction(value)}
    assert issubclass(machine_serve._Handler, http_rules.Answers)
    assert vars(machine_serve._Handler).keys() & (shared | {"timeout"}) == set()
    for name in ("listen_address", "serve_until_stopped", "wait_for_stop"):
        assert getattr(machine_serve, name) is getattr(http_rules, name)


def loaded_by(module):
    """The SERVER_PARTS a fresh Python has loaded once it imported `module`."""
    code = ("import importlib, json, sys; importlib.import_module(sys.argv[1]); "
            "print(json.dumps([name for name in sys.argv[2:] if name in sys.modules]))")
    done = subprocess.run([sys.executable, "-c", code, module, *SERVER_PARTS], cwd=ROOT, env=child_env(ROOT),
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_the_shared_module_loads_no_server():
    assert loaded_by("gantry.http_rules") == []
    assert loaded_by("gantry.serve") == ["http.server", "socketserver"]  # control: the check sees one


def test_server_parts_are_admitted_in_two_modules_alone():
    def server_part(name):
        return any(name == part or name.startswith(part + ".") for part in SERVER_PARTS)

    assert {file for file, name in EXCEPTIONS if server_part(name)} == {
        "gantry/serve.py", "gantry/machine_serve.py"}
    assert not [name for name in PLAIN_MODULES if server_part(name)]

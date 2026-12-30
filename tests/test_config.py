"""The installation-config loader and its path rules (#7).

Every drive-letter, UNC and home-folder fixture below is built at run time
by concatenation, so this source holds none of those forms.
"""

import dataclasses
import itertools
import json
import os
import tomllib
from datetime import date, time
from pathlib import Path, PurePath

import pytest

from gantry import config as cfg
from gantry.cli import main
from gantry.sites import load_sites
from helpers_config import open_strerror, write_config
from helpers_docs import markdown_text, section
from test_samples import GANTRY_SAMPLE, ROOT, SAMPLES, git, git_work_tree, md_tables, needs_git

BS = "\\"
DRIVE = "C" + ":"

def norm(p):
    return os.path.normcase(os.path.normpath(str(p)))


def under(child, parent):
    return Path(norm(child)).is_relative_to(norm(parent))


# --- refusals: each exits 1 naming the file and the key or version ------------


def _missing(tmp):
    return tmp / "nope.toml"


def _directory(tmp):
    d = tmp / "a-folder.toml"
    d.mkdir()
    return d


def _bytes(data):
    def make(tmp):
        p = tmp / "gantry.toml"
        p.write_bytes(data)
        return p
    return make


def _raw(tail="", **raw):
    return lambda tmp: write_config(tmp, tail=tail, **raw)


HARBOR = "\n[site.harbor]\n"
REQ = "\n[requirements]\n"
RF = "\n[refresh]\n"
FROM_1_TO_1440 = "an integer from 1 to 1440"
COMMANDS = "a list of commands, each a non-empty list of strings"
GANNET = "\n[machine.gannet]\n"
LIVE = "\n[live]\n"
FROM_1_TO_86400 = "an integer from 1 to 86400"
FROM_3_TO_60 = "an integer from 3 to 60"
URL_RULE = ("key 'machine.gannet.url' must be an address such as \"https://gannet.example:8443/snapshot.json\": http or "
            "https, a host of lower-case letters, digits, '-' and '.' or an IPv6 address in brackets, an optional port, "
            "and a path of letters, digits and '._~-', with no user name, query or fragment")
PROM = "\n[prometheus]\n"
PROM_URL = PROM + 'url = "http://prometheus.example:9090"\n'
PROM_URL_RULE = URL_RULE.replace("machine.gannet.url", "prometheus.url").replace(
    "https://gannet.example:8443/snapshot.json", "https://prometheus.example:9090")
FROM_90_TO_3600 = "an integer from 90 to 3600"
PERCENT = "a number over 0 and at most 100"
LOAD_LIMIT = "a number over 0 and at most 1000"
STRINGS = "a list of non-empty strings"
LIMIT_KEYS = ("cpu_percent_limit", "memory_percent_limit", "disk_percent_limit", "sensor_percent_limit")
PATHS = "must be a path string or a non-empty list of path strings"
SV = "\n[serve]\n"
PORT = "an integer from 1 to 65535"
NAMES = "a list of DNS names"
LB = "\n[look_back]\n"
DAY_AND_TIME = 'must be a day and a 24-hour time, such as "friday 09:00", not '
FROM_1_TO_26 = "must be an integer from 1 to 26, not "
LK = "\n[[link]]\n"
LK_LABEL = 'label = "Page"\n'
LK_PAGE = LK + LK_LABEL + 'address = "https://x.example/a"\n'
LABEL_RULE = "key 'link[1].label' must be 1 to 30 printable characters with no space at either end, not "

ERROR_CASES = {
    "missing": (_missing, ["cannot read the config: "]),
    "unreadable": (_directory, ["cannot read the config: not a file"]),
    "invalid-toml": (_bytes(b"config_version = \n"), ["not valid TOML"]),
    "invalid-utf8": (_bytes(b"config_version = 1\nx = \"\xff\"\n"), ["is not valid UTF-8 at byte 24"]),
    "bom-invalid-utf8": (_bytes(b"\xef\xbb\xbfconfig_version = 1\nx = \"\xff\"\n"), ["is not valid UTF-8 at byte 27"]),
    "huge-int": (_bytes(b"config_version = " + b"9" * 5000 + b"\n"), ["not valid TOML"]),
    "bom": (_bytes(b"\xef\xbb\xbfconfig_version = 1\n"), ["starts with a UTF-8 byte-order mark; save it without one"]),
    "no-version": (_raw(config_version=None), ["config_version", "config_version 2"]),
    "newer": (_raw(config_version="3"), ["config_version 3", "config_version 2"]),
    "older": (_raw(config_version="0"), ["config_version 0", "config_version 2"]),
    "missing-portfolio-json": (_raw(portfolio_json=None), ["missing required key 'portfolio_json'"]),
    "portfolio-json-int": (_raw(portfolio_json="3"), ["'portfolio_json'", "must be a path string"]),
    "version-string": (_raw(config_version='"1"'), ["config_version must be an integer"]),
    "version-bool": (_raw(config_version="true"), ["config_version must be an integer"]),
    "unknown-top": (_raw(foo="1"), ["'foo'"]),
    "unknown-site-key": (_raw(tail=HARBOR + "foo = 1\n"), ["'site.harbor.foo'"]),
    "missing-output-dir": (_raw(output_dir=None), ["'output_dir'"]),
    "missing-devagent-config": (_raw(devagent_config=None), ["'devagent_config'"]),
    "as-of-string": (_raw(as_of='"2026-01-20"'), ["'as_of'"]),
    "as-of-datetime": (_raw(as_of="2026-01-20T10:00:00"), ["'as_of'"]),
    "unit-zero": (_raw(default_unit_hours="0"), ["'default_unit_hours'"]),
    "unit-negative": (_raw(default_unit_hours="-1"), ["'default_unit_hours'"]),
    "unit-bool": (_raw(default_unit_hours="true"), ["'default_unit_hours'"]),
    "unit-inf": (_raw(default_unit_hours="inf"), ["'default_unit_hours'"]),
    "estimates-true": (_raw(tail=HARBOR + "estimates = true\n"), ["'site.harbor.estimates'"]),
    "estimates-int": (_raw(tail=HARBOR + "estimates = 3\n"), ["'site.harbor.estimates'"]),
    "history-int": (_raw(tail=HARBOR + "history = 3\n"), ["'site.harbor.history'", "must be a path string"]),
    "history-false": (_raw(tail=HARBOR + "history = false\n"), ["'site.harbor.history'", "must be a path string"]),
    "verification-int": (_raw(tail=HARBOR + "verification = 3\n"), ["'site.harbor.verification'", PATHS]),
    "verification-false": (_raw(tail=HARBOR + "verification = false\n"), ["'site.harbor.verification'", PATHS]),
    "verification-empty-string": (_raw(tail=HARBOR + 'verification = ""\n'), ["'site.harbor.verification'", PATHS]),
    "verification-empty-list": (_raw(tail=HARBOR + "verification = []\n"), ["'site.harbor.verification'", PATHS]),
    "verification-list-int": (_raw(tail=HARBOR + 'verification = ["a.xml", 3]\n'),
                              ["'site.harbor.verification'", PATHS]),
    "verification-list-empty-string": (_raw(tail=HARBOR + 'verification = ["a.xml", ""]\n'),
                                       ["'site.harbor.verification'", PATHS]),
    "verification-nested-list": (_raw(tail=HARBOR + 'verification = [["a.xml"]]\n'),
                                 ["'site.harbor.verification'", PATHS]),
    "verification-duplicate": (_raw(tail=HARBOR + 'verification = ["a.xml", "./a.xml"]\n'),
                               ["'site.harbor.verification'", "names one results file twice"]),
    "verification-too-many": (_raw(tail=HARBOR + "verification = ["
                                   + ", ".join(f'"r{i}.xml"' for i in range(65)) + "]\n"),
                              ["'site.harbor.verification'", "lists more than 64 results files"]),
    "br-space": (_raw(tail=REQ + 'br_namespace = "life x"\n'), ["'requirements.br_namespace'"]),
    "br-colon": (_raw(tail=REQ + 'br_namespace = "a:b"\n'), ["'requirements.br_namespace'"]),
    "br-empty": (_raw(tail=REQ + 'br_namespace = ""\n'), ["'requirements.br_namespace'"]),
    "br-int": (_raw(tail=REQ + "br_namespace = 3\n"), ["'requirements.br_namespace'"]),
    "requirements-not-table": (_raw(requirements='"x"'), ["'requirements'"]),
    "unknown-requirements-key": (_raw(tail=REQ + "foo = 1\n"), ["'requirements.foo'"]),
    "fires-days-zero": (_raw(fires_check_days="0"), ["'fires_check_days'", "an integer, 1 or more"]),
    "fires-days-negative": (_raw(fires_check_days="-1"), ["'fires_check_days'", "an integer, 1 or more"]),
    "fires-days-float": (_raw(fires_check_days="3.0"), ["'fires_check_days'", "an integer, 1 or more"]),
    "fires-days-bool": (_raw(fires_check_days="true"), ["'fires_check_days'", "an integer, 1 or more"]),
    "fires-days-string": (_raw(fires_check_days='"3"'), ["'fires_check_days'", "an integer, 1 or more"]),
    "lane-plan-int": (_raw(lane_plan="3"), ["'lane_plan'", "must be a path string"]),
    "lane-plan-empty": (_raw(lane_plan='""'), ["'lane_plan'", "must be a path string"]),
    "refresh-not-table": (_raw(refresh="1"), ["'refresh'", "must be a table"]),
    "refresh-unknown-key": (_raw(tail=RF + "foo = 1\n"), ["'refresh.foo'"]),
    "refresh-dir-int": (_raw(tail=RF + "dir = 3\n"), ["'refresh.dir'", "must be a path string"]),
    "refresh-interval-zero": (_raw(tail=RF + "interval_minutes = 0\n"), ["'refresh.interval_minutes'", FROM_1_TO_1440]),
    "refresh-interval-1441": (_raw(tail=RF + "interval_minutes = 1441\n"), ["'refresh.interval_minutes'", FROM_1_TO_1440]),
    "refresh-interval-bool": (_raw(tail=RF + "interval_minutes = true\n"), ["'refresh.interval_minutes'", FROM_1_TO_1440]),
    "refresh-timeout-zero": (_raw(tail=RF + "step_timeout_minutes = 0\n"),
                             ["'refresh.step_timeout_minutes'", FROM_1_TO_1440]),
    "refresh-timeout-1441": (_raw(tail=RF + "step_timeout_minutes = 1441\n"),
                             ["'refresh.step_timeout_minutes'", FROM_1_TO_1440]),
    "refresh-update-string": (_raw(tail=RF + 'update = "git pull"\n'), ["'refresh.update'", COMMANDS]),
    "refresh-update-flat": (_raw(tail=RF + 'update = ["git", "pull"]\n'), ["'refresh.update'", COMMANDS]),
    "refresh-update-empty-command": (_raw(tail=RF + "update = [[]]\n"), ["'refresh.update'", COMMANDS]),
    "refresh-update-int-word": (_raw(tail=RF + 'update = [["git", 1]]\n'), ["'refresh.update'", COMMANDS]),
    "machine-not-table": (_raw(machine="1"), ["key 'machine' must be a table, not 1"]),
    "machine-name-not-table": (_raw(tail="\n[machine]\ngannet = 1\n"), ["key 'machine.gannet' must be a table, not 1"]),
    "machine-neither": (_raw(tail=GANNET),
                        ["key 'machine.gannet' has neither 'file' nor 'url'; a machine has one of them"]),
    "machine-both": (_raw(tail=GANNET + 'file = "g.json"\nurl = "http://gannet.example/"\n'),
                     ["keys 'machine.gannet.file' and 'machine.gannet.url' are both set; a machine has one of them"]),
    "machine-url-int": (_raw(tail=GANNET + "url = 3\n"), ["key 'machine.gannet.url' must be a string, not 3"]),
    "machine-url-empty": (_raw(tail=GANNET + 'url = ""\n'), [URL_RULE]),
    "machine-file-int": (_raw(tail=GANNET + "file = 3\n"), ["'machine.gannet.file'", "must be a path string, not 3"]),
    "machine-file-empty": (_raw(tail=GANNET + 'file = ""\n'), ["'machine.gannet.file'", "not an empty string"]),
    "machine-unknown-key": (_raw(tail=GANNET + 'file = "g.json"\nport = 1\n'), ["unknown key 'machine.gannet.port'"]),
    "machine-name-space": (_raw(tail='\n[machine."gan net"]\nfile = "g.json"\n'),
                           ["machine name 'gan net' must be a name matching [A-Za-z0-9][A-Za-z0-9_.-]*"]),
    "machine-name-empty": (_raw(tail='\n[machine.""]\nfile = "g.json"\n'), ["machine name '' must be a name matching"]),
    "live-not-table": (_raw(live="1"), ["key 'live' must be a table, not 1"]),
    "live-unknown-key": (_raw(tail=LIVE + "foo = 1\n"), ["unknown key 'live.foo'"]),
    "live-age-zero": (_raw(tail=LIVE + "max_age_seconds = 0\n"), ["'live.max_age_seconds'", FROM_1_TO_86400]),
    "live-age-86401": (_raw(tail=LIVE + "max_age_seconds = 86401\n"), ["'live.max_age_seconds'", FROM_1_TO_86400]),
    "live-age-bool": (_raw(tail=LIVE + "max_age_seconds = true\n"), ["'live.max_age_seconds'", FROM_1_TO_86400]),
    "live-age-float": (_raw(tail=LIVE + "max_age_seconds = 2.0\n"), ["'live.max_age_seconds'", FROM_1_TO_86400]),
    "live-age-string": (_raw(tail=LIVE + 'max_age_seconds = "120"\n'), ["'live.max_age_seconds'", FROM_1_TO_86400]),
    **{f"live-fetch-{name}": (_raw(tail=LIVE + f"fetch_timeout_seconds = {value}\n"),
                              ["'live.fetch_timeout_seconds'", FROM_3_TO_60])
       for name, value in {"2": "2", "61": "61", "bool": "true", "float": "3.0", "string": '"3"'}.items()},
    "machine-travels-int": (_raw(tail=GANNET + 'file = "g.json"\ntravels = 1\n'),
                            ["key 'machine.gannet.travels' must be true or false, not 1"]),
    "prometheus-not-table": (_raw(prometheus="1"), ["key 'prometheus' must be a table, not 1"]),
    "prometheus-unknown-key": (_raw(tail=PROM_URL + "foo = 1\n"), ["unknown key 'prometheus.foo'"]),
    "prometheus-both": (_raw(tail=PROM_URL + 'file = "h.json"\n'),
                        ["keys 'prometheus.url' and 'prometheus.file' are both set; [prometheus] has one of them"]),
    "prometheus-neither": (_raw(tail=PROM), ["key 'prometheus' has neither 'url' nor 'file'; it has one of them"]),
    "prometheus-url-int": (_raw(tail=PROM + "url = 3\n"), ["key 'prometheus.url' must be a string, not 3"]),
    "prometheus-file-int": (_raw(tail=PROM + "file = 3\n"), ["key 'prometheus.file' must be a path string, not 3"]),
    "prometheus-file-empty": (_raw(tail=PROM + 'file = ""\n'),
                              ["key 'prometheus.file' must be a path string, not an empty string"]),
    **{f"prometheus-window-{value}": (_raw(tail=PROM_URL + f"answered_within_seconds = {value}\n"),
                                      ["key 'prometheus.answered_within_seconds' must be " + FROM_90_TO_3600])
       for value in ("89", "3601", "true", "90.0")},
    **{f"prometheus-{key}-{value}": (_raw(tail=PROM_URL + f"{key} = {value}\n"),
                                     [f"key 'prometheus.{key}' must be {PERCENT}, not "])
       for key in LIMIT_KEYS for value in ("0", "-1", "101", "true", "inf", "nan", '"90"')},
    **{f"prometheus-load-{value}": (_raw(tail=PROM_URL + f"load_per_core_limit = {value}\n"),
                                    [f"key 'prometheus.load_per_core_limit' must be {LOAD_LIMIT}, not "])
       for value in ("0", "1001", "true", "nan")},
    **{f"prometheus-leave-out-{name}": (_raw(tail=PROM_URL + f"leave_out_disks = {value}\n"),
                                        [f"key 'prometheus.leave_out_disks' must be {STRINGS}, not "])
       for name, value in {"string": '"/x"', "empty-entry": '[""]', "int-entry": "[1]"}.items()},
    **{f"prometheus-leave-out-sensors-{name}": (_raw(tail=PROM_URL + f"leave_out_sensors = {value}\n"),
                                                [f"key 'prometheus.leave_out_sensors' must be {STRINGS}, not "])
       for name, value in {"string": '"/x"', "empty-entry": '[""]', "int-entry": "[1]"}.items()},
    "serve-not-table": (_raw(serve="1"), ["'serve'", "must be a table"]),
    "serve-unknown-key": (_raw(tail=SV + "foo = 1\n"), ["'serve.foo'"]),
    "serve-port-0": (_raw(tail=SV + "port = 0\n"), ["'serve.port'", PORT]),
    "serve-port-65536": (_raw(tail=SV + "port = 65536\n"), ["'serve.port'", PORT]),
    "serve-port-bool": (_raw(tail=SV + "port = true\n"), ["'serve.port'", PORT]),
    "serve-hostnames-string": (_raw(tail=SV + 'hostnames = "build.example"\n'), ["'serve.hostnames'", NAMES]),
    "serve-hostnames-int-entry": (_raw(tail=SV + "hostnames = [1]\n"), ["'serve.hostnames'", NAMES]),
    "serve-hostnames-empty-entry": (_raw(tail=SV + 'hostnames = [""]\n'), ["'serve.hostnames'", NAMES]),
    "serve-hostnames-wildcard": (_raw(tail=SV + 'hostnames = ["*"]\n'), ["'serve.hostnames'", NAMES]),
    "serve-hostnames-port": (_raw(tail=SV + 'hostnames = ["name:8080"]\n'), ["'serve.hostnames'", NAMES]),
    "serve-hostnames-ip": (_raw(tail=SV + 'hostnames = ["192.0.2.7"]\n'), ["'serve.hostnames'", NAMES]),
    "serve-address-int": (_raw(tail=SV + "address = 1\n"), ["'serve.address'", "must be a string"]),
    "look-back-not-table": (_raw(look_back="1"), ["key 'look_back' must be a table, not 1"]),
    "look-back-unknown-key": (_raw(tail=LB + "foo = 1\n"), ["unknown key 'look_back.foo'"]),
    "look-back-day": (_raw(tail=LB + 'week_start = "funday 09:00"\n'),
                      ["key 'look_back.week_start' " + DAY_AND_TIME + "'funday 09:00'"]),
    "look-back-hour": (_raw(tail=LB + 'week_start = "friday 24:00"\n'),
                       ["key 'look_back.week_start' " + DAY_AND_TIME + "'friday 24:00'"]),
    "look-back-minute": (_raw(tail=LB + 'week_start = "friday 09:60"\n'),
                         ["key 'look_back.week_start' " + DAY_AND_TIME + "'friday 09:60'"]),
    "look-back-no-time": (_raw(tail=LB + 'week_start = "friday"\n'),
                          ["key 'look_back.week_start' " + DAY_AND_TIME + "'friday'"]),
    "look-back-spaces": (_raw(tail=LB + 'week_start = " friday 09:00"\n'),
                         ["key 'look_back.week_start' " + DAY_AND_TIME + "' friday 09:00'"]),
    "look-back-start-int": (_raw(tail=LB + "week_start = 9\n"),
                            ["key 'look_back.week_start' must be a string, not 9"]),
    "look-back-weeks-0": (_raw(tail=LB + "weeks = 0\n"), ["key 'look_back.weeks' " + FROM_1_TO_26 + "0"]),
    "look-back-weeks-27": (_raw(tail=LB + "weeks = 27\n"), ["key 'look_back.weeks' " + FROM_1_TO_26 + "27"]),
    "look-back-weeks-bool": (_raw(tail=LB + "weeks = true\n"),
                             ["key 'look_back.weeks' " + FROM_1_TO_26 + "a boolean"]),
    "look-back-weeks-float": (_raw(tail=LB + "weeks = 4.0\n"), ["key 'look_back.weeks' " + FROM_1_TO_26 + "4.0"]),
    "link-table": (_raw(tail="\n[link]\n" + LK_LABEL),
                   ["key 'link' must be a list of tables, each written as [[link]], not a table"]),
    "link-list-of-int": (_raw(link="[1]"),
                         ["key 'link' must be a list of tables, each written as [[link]], not an array"]),
    "link-nine": (_raw(tail=LK_PAGE * 9), ["key 'link' lists more than 8 links (9)"]),
    "link-unknown-key": (_raw(tail=LK_PAGE + "foo = 1\n"), ["unknown key 'link[1].foo'"]),
    "link-no-label": (_raw(tail=LK + 'address = "https://x.example/a"\n'), ["missing required key 'link[1].label'"]),
    "link-no-address": (_raw(tail=LK + LK_LABEL), ["missing required key 'link[1].address'"]),
    "link-label-int": (_raw(tail=LK_PAGE.replace('"Page"', "3")), ["key 'link[1].label' must be a string, not 3"]),
    "link-label-empty": (_raw(tail=LK_PAGE.replace("Page", "")), [LABEL_RULE + "''"]),
    "link-label-31": (_raw(tail=LK_PAGE.replace("Page", "x" * 31)), [LABEL_RULE + "'" + "x" * 31 + "'"]),
    "link-label-space-end": (_raw(tail=LK_PAGE.replace("Page", "Page ")), [LABEL_RULE + "'Page '"]),
    "link-label-control": (_raw(tail=LK_PAGE.replace("Page", "a\\u202eb")), [LABEL_RULE + "'a\\u202eb'"]),
    "link-allow-http-string": (_raw(tail=LK_PAGE + 'allow_http = "yes"\n'),
                               ["key 'link[1].allow_http' must be true or false, not a string"]),
    "link-address-int": (_raw(tail=LK + LK_LABEL + "address = 3\n"), ["key 'link[1].address' must be a string, not 3"]),
    "link-address-2049": (_raw(tail=LK_PAGE.replace("/a", "/" + "a" * (2049 - len("https://x.example/")))),
                          ["key 'link[1].address' must be at most 2048 characters"]),
    "link-second": (_raw(tail=LK_PAGE + LK_PAGE.replace("/a", "/a#b")),
                    ["key 'link[2].address' must be an address such as "]),
}
SERVE_ROWS = 12


@pytest.mark.parametrize("case", sorted(ERROR_CASES))
def test_config_errors_exit_1(tmp_path, capsys, case):
    make, fragments = ERROR_CASES[case]
    p = make(tmp_path)
    assert main(["build", "--config", str(p)]) == 1
    err = capsys.readouterr().err
    assert str(p) in err
    assert [f for f in fragments if f not in err] == [], err
    if any("UTF-8 at byte" in f for f in fragments):
        assert "not valid TOML" not in err, err


def test_look_back_defaults_and_values(tmp_path):
    """No table is None, so a build can tell that nothing was asked for; an empty one is the defaults (#300)."""
    assert cfg.load_config(write_config(tmp_path / "none")).look_back is None
    empty = cfg.load_config(write_config(tmp_path / "empty", tail=LB)).look_back
    assert empty == cfg.LookBackSettings(week_start=cfg.WeekStart(weekday=0, at=time(0, 0)), weeks=4)
    full = cfg.load_config(write_config(tmp_path / "full", tail=LB + 'week_start = "Friday 09:00"\nweeks = 26\n'))
    assert full.look_back == cfg.LookBackSettings(week_start=cfg.WeekStart(weekday=4, at=time(9, 0)), weeks=26)
    sunday = cfg.load_config(write_config(tmp_path / "sunday", tail=LB + 'week_start = "SUNDAY 23:59"\n'))
    assert sunday.look_back.week_start == cfg.WeekStart(weekday=6, at=time(23, 59))


def test_serve_error_rows_are_counted():
    assert len([case for case in ERROR_CASES if case.startswith("serve-")]) == SERVE_ROWS


# --- the path predicate --------------------------------------------------------

CLASSIFY_INPUTS = [
    DRIVE + "/x",
    DRIVE + BS + "x",
    DRIVE + "x",
    "/x",
    BS + "x",
    BS * 2 + "host" + BS + "share" + BS + "x",
    "rel/x",
    "../x",
]
CLASSIFY_EXPECTED = {
    "nt": ["absolute", "absolute", "foreign", "foreign", "foreign", "absolute", "relative", "relative"],
    "posix": ["foreign", "foreign", "foreign", "absolute", "foreign", "foreign", "relative", "relative"],
}


@pytest.mark.parametrize("flavour", sorted(CLASSIFY_EXPECTED))
def test_classify_path_both_flavours(flavour):
    got = [cfg.classify_path(raw, flavour) for raw in CLASSIFY_INPUTS]
    assert got == CLASSIFY_EXPECTED[flavour]


def set_home(monkeypatch, home):
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))


def test_resolve_path_reasons(tmp_path, monkeypatch):
    home = tmp_path / "home"
    set_home(monkeypatch, home)
    with pytest.raises(cfg.PathError, match="drive-relative"):
        cfg.resolve_path(DRIVE + "x", tmp_path, flavour="nt")
    with pytest.raises(cfg.PathError, match="another OS"):
        cfg.resolve_path(DRIVE + "x", tmp_path, flavour="posix")
    for flavour in ("nt", "posix"):
        with pytest.raises(cfg.PathError, match="only a bare ~ is expanded"):
            cfg.resolve_path("~" + "someone" + "/x", tmp_path, flavour=flavour)
    assert norm(cfg.resolve_path("~", tmp_path, flavour=os.name)) == norm(home)


@pytest.mark.verifies("gantry:SR-3")
def test_relative_paths_resolve_against_config_dir(tmp_path, monkeypatch):
    folder = tmp_path / "cfg"
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    p = write_config(
        folder,
        portfolio_file='"p.toml"',
        tail=HARBOR + 'requirements = "r.md"\n',
    )
    monkeypatch.chdir(cwd)
    c = cfg.load_config(os.path.relpath(p, cwd))
    assert norm(c.output_dir) == norm(folder / "out")
    assert norm(c.portfolio_file) == norm(folder / "p.toml")
    assert norm(c.sites["harbor"].requirements) == norm(folder / "r.md")
    assert norm(c.devagent_config) == norm(folder / "devagent.toml")
    for path in (c.output_dir, c.portfolio_file, c.sites["harbor"].requirements):
        assert not under(path, cwd)


def test_tilde_expands_in_installation_config(tmp_path, monkeypatch):
    home = tmp_path / "home"
    set_home(monkeypatch, home)
    p = write_config(tmp_path / "cfg", output_dir='"' + "~" + "/gout" + '"')
    c = cfg.load_config(p)
    assert norm(c.output_dir) == norm(home / "gout")


def test_estimates_false_loads(tmp_path):
    p = write_config(tmp_path, tail=HARBOR + "estimates = false\n")
    c = cfg.load_config(p)
    assert c.sites["harbor"].estimates is False


def test_br_namespace_default_and_set(tmp_path):
    c = cfg.load_config(write_config(tmp_path / "a"))
    assert c.requirements.br_namespace == "life" == cfg.DEFAULT_BR_NAMESPACE
    c = cfg.load_config(write_config(tmp_path / "b", tail=REQ + 'br_namespace = "biz"\n'))
    assert c.requirements.br_namespace == "biz"
    c = cfg.load_config(write_config(tmp_path / "c", tail=REQ))
    assert c.requirements.br_namespace == "life"


def test_neither_new_key_no_trace(tmp_path):
    from gantry.requirements import in_trace_sites

    c = cfg.load_config(write_config(tmp_path))
    assert in_trace_sites(c, load_sites(c)[0]) == ({}, [])
    assert c.requirements.br_namespace == "life"


def test_as_of_absent_is_today(tmp_path):
    p = write_config(tmp_path)
    before = date.today()
    c = cfg.load_config(p)
    after = date.today()
    assert c.as_of in {before, after}
    assert type(c.as_of) is date


def test_as_of_date_loads(tmp_path):
    c = cfg.load_config(write_config(tmp_path, as_of="2026-01-20"))
    assert c.as_of == date(2026, 1, 20)


def test_default_unit_hours_default_and_float(tmp_path):
    assert cfg.load_config(write_config(tmp_path / "a")).default_unit_hours == 6
    assert cfg.load_config(write_config(tmp_path / "b", default_unit_hours="2.5")).default_unit_hours == 2.5


def test_huge_unit_hours_is_refused(tmp_path):
    # An int too large to convert to a float is not a positive number (#117).
    p = write_config(tmp_path, default_unit_hours="1" * 400)
    with pytest.raises(cfg.ConfigError) as e:
        cfg.load_config(p)
    assert str(e.value) == f"{p}: key 'default_unit_hours' must be a positive number, not a very large integer"


def test_local_time_config_value_is_a_time(tmp_path):
    # A TOML local time is named "a time", like "a date" and "a date-time" (#129).
    p = write_config(tmp_path, as_of="10:30:00")
    with pytest.raises(cfg.ConfigError) as e:
        cfg.load_config(p)
    assert str(e.value) == f"{p}: key 'as_of' must be a TOML date (YYYY-MM-DD), not a time"


def test_describe_names_a_local_time():
    assert cfg.describe(time(10, 30)) == "a time"


def test_deeply_nested_toml_is_refused(tmp_path):
    # Valid TOML, but nested too deeply for tomllib to parse (#117).
    p = write_config(tmp_path, x="[" * 3000 + "]" * 3000)
    with pytest.raises(cfg.ConfigError) as e:
        cfg.load_config(p)
    assert str(e.value).startswith(f"{p}: is not valid TOML: ")


@pytest.mark.skipif(os.name == "nt", reason="a drive-letter path is absolute on Windows")
def test_other_os_output_dir_is_error_on_linux(tmp_path, capsys):
    p = write_config(tmp_path, output_dir='"' + DRIVE + "/" + "out" + '"')
    assert main(["build", "--config", str(p)]) == 1
    err = capsys.readouterr().err
    assert "'output_dir'" in err and str(p) in err


@pytest.mark.skipif(os.name != "nt", reason="a /-rooted path is absolute on Linux")
def test_rooted_output_dir_is_error_on_windows(tmp_path, capsys):
    p = write_config(tmp_path, output_dir='"' + "/" + "srv" + "/out" + '"')
    assert main(["build", "--config", str(p)]) == 1
    err = capsys.readouterr().err
    assert "'output_dir'" in err and str(p) in err


# fires_list (#30, gantry fires only), portfolio_file (#22, gantry portfolio only),
# requirements (#15) and estimates (#10) are live. Every path key resolves alike.
@pytest.mark.verifies("gantry:SR-3")
def test_path_keys_load_and_resolve(tmp_path):
    folder = tmp_path / "cfg"
    p = write_config(
        folder,
        portfolio_file='"none/portfolio.toml"',
        fires_list='"none/fires.md"',
        lane_plan='"none/lanes.toml"',
        tail=HARBOR + 'requirements = "none/req.md"\nestimates = "none/est.md"\n',
    )
    c = cfg.load_config(p)
    got = {
        "portfolio_file": c.portfolio_file,
        "fires_list": c.fires_list,
        "lane_plan": c.lane_plan,
        "requirements": c.sites["harbor"].requirements,
        "estimates": c.sites["harbor"].estimates,
    }
    for key, path in got.items():
        assert isinstance(path, PurePath) and not isinstance(path, Path), key
        assert path.is_absolute(), key
        assert under(path, folder), key
        assert not Path(path).exists(), key


def test_history_key_loads_and_resolves(tmp_path):
    """`[site.<name>] history` is a path resolved against the config's folder (#28)."""
    p = write_config(tmp_path, tail='\n[site.harbor]\nhistory = "hist/harbor"\n[site.orchard]\n')
    c = cfg.load_config(p)
    history = c.sites["harbor"].history
    assert isinstance(history, PurePath) and not isinstance(history, Path)
    assert history.is_absolute()
    assert norm(history) == norm(tmp_path / "hist" / "harbor")
    assert c.sites["orchard"].history is None


def test_verification_key_loads_and_resolves(tmp_path):
    """`[site.<name>] verification` is a path or a list of paths, each resolved
    against the config's folder like `requirements` beside it (#71)."""
    folder = tmp_path / "cfg"
    p = write_config(folder, tail=(
        '\n[site.harbor]\nrequirements = "r.md"\nverification = "out/results.xml"\n'
        '[site.orchard]\nverification = ["b.xml", "a/c.xml"]\n[site.quarry]\n'))
    c = cfg.load_config(p)
    one = c.sites["harbor"].verification
    assert isinstance(one, PurePath) and not isinstance(one, Path)
    assert one.is_absolute() and under(one, folder)
    assert norm(one) == norm(folder / "out" / "results.xml")
    assert norm(c.sites["harbor"].requirements.parent) == norm(folder)
    many = c.sites["orchard"].verification
    assert isinstance(many, tuple)
    assert [norm(x) for x in many] == [norm(folder / "b.xml"), norm(folder / "a" / "c.xml")]
    assert all(isinstance(x, PurePath) and x.is_absolute() for x in many)
    assert c.sites["quarry"].verification is None


def test_verification_path_error_names_the_entry(tmp_path, capsys):
    """A bad list entry is named by its 1-based label, never the whole key (#71 D2)."""
    p = write_config(tmp_path, tail=HARBOR + 'verification = ["a.xml", "' + "~" + 'someone/x.xml"]\n')
    assert main(["build", "--config", str(p)]) == 1
    err = capsys.readouterr().err
    assert "key 'site.harbor.verification[2]'" in err, err
    assert "only a bare ~ is expanded" in err, err


def test_labelled_paths():
    """D2's one home: a single value is unindexed, a list's entries are 1-based."""
    dotted = "site.s.verification"
    a, b = PurePath("a.xml"), PurePath("b.xml")
    assert cfg.labelled_paths(dotted, None) == ()
    assert cfg.labelled_paths(dotted, False) == ()
    assert cfg.labelled_paths(dotted, a) == ((dotted, a),)
    assert cfg.labelled_paths(dotted, (a, b)) == ((dotted + "[1]", a), (dotted + "[2]", b))
    assert cfg.labelled_paths(dotted, (a,)) == ((dotted + "[1]", a),)
    # The raw TOML shapes too: a string is one entry, never one per character.
    assert cfg.labelled_paths(dotted, "ab.xml") == ((dotted, "ab.xml"),)
    assert cfg.labelled_paths(dotted, ["x.xml", "y.xml"]) == ((dotted + "[1]", "x.xml"), (dotted + "[2]", "y.xml"))


def test_config_doc_verification_row():
    doc = (ROOT / "docs" / "config.md").read_bytes().decode("utf-8")
    row = next(line for line in doc.splitlines() if line.startswith("| `verification` |"))
    assert "verification.md" in row
    assert "site.<name>.verification[2]" in row
    assert "never by its path" in row
    roots = section(markdown_text(ROOT / "docs" / "config.md"), "## Where a build may read and write")
    assert "`verification`" in roots and "a path or a list of paths" in roots
    adding = section(markdown_text(ROOT / "docs" / "config.md"), "## Adding a key")
    assert "a path or a list of paths" in adding


@pytest.mark.parametrize("phrase", [
    "compares as the same path without it",
    "cannot be listed through it",
    "must act below some writable root",
])
def test_config_doc_states_the_roots_rules(phrase):
    text = section(markdown_text(ROOT / "docs" / "config.md"), "## Where a build may read and write")
    assert phrase in " ".join(text.split())


# --- the sample installation config (#7) ---------------------------------------


def test_sample_config_loads_inside_samples():
    assert GANTRY_SAMPLE.is_file()
    c = cfg.load_config(GANTRY_SAMPLE)
    samples = os.path.normcase(str(SAMPLES.resolve()))
    paths = [c.devagent_config, c.output_dir, c.portfolio_file, c.fires_list, c.lane_plan]
    for site in c.sites.values():
        paths += [site.requirements, site.estimates, site.history]
    histories = [s.history for s in c.sites.values() if isinstance(s.history, PurePath)]
    assert len(histories) == 3
    results = [path for name, site in c.sites.items() for _, path in cfg.labelled_paths(name, site.verification)]
    assert len(results) == 3
    paths += results
    assert list(c.machines) == ["gannet", "tern", "plover"]
    paths += [machine.file for machine in c.machines.values()]
    paths = [p for p in paths if isinstance(p, PurePath)]
    assert len(paths) >= 5
    for p in paths:
        assert Path(os.path.normcase(str(p))).is_relative_to(samples), p
    assert "out" in c.output_dir.parts
    raw = tomllib.loads(GANTRY_SAMPLE.read_bytes().decode("utf-8"))
    assert type(raw["as_of"]) is date


@needs_git
def test_sample_config_not_ignored():
    if not git_work_tree(ROOT):
        pytest.skip("the gantry root is not a git work tree")
    result = git(ROOT, "check-ignore", "-q", "--no-index", "samples/gantry.sample.toml")
    assert result.returncode == 1


# --- the devagent config: refusals and its own path base ------------------------


def _devagent_missing(folder):
    return write_config(folder, devagent_config='"nope.toml"'), folder / "nope.toml"


def _devagent_dir(folder):
    (folder / "dvdir").mkdir(parents=True)
    return write_config(folder, devagent_config='"dvdir"'), folder / "dvdir"


def _devagent_text(text):
    def make(folder):
        p = write_config(folder, devagent_config='"bad.toml"')
        (folder / "bad.toml").write_bytes(text)
        return p, folder / "bad.toml"
    return make


DEVAGENT_ERRORS = {
    "missing": (_devagent_missing, ["cannot read the devagent config: "]),
    "directory": (_devagent_dir, ["cannot read the devagent config: not a file"]),
    "invalid-utf8": (_devagent_text(b'[project.p]\ndevdoc_dir = "\xff"\n'),
                     ["the devagent config is not valid UTF-8 at byte 26"]),
    "invalid-toml": (_devagent_text(b"[project\n"), ["not valid TOML"]),
    "no-project-table": (_devagent_text(b"[defaults]\nx = 1\n"), ["[project]"]),
    "project-not-table": (_devagent_text(b"project = 3\n"), ["[project]"]),
    "empty-project": (_devagent_text(b"[project]\n"), ["[project]"]),
    "bom": (_devagent_text(b"\xef\xbb\xbf[project.p]\ndevdoc_dir = \"p\"\n"),
            ["starts with a UTF-8 byte-order mark; save it without one"]),
    "deep-nesting": (_devagent_text(b"x = " + b"[" * 3000 + b"]" * 3000 + b"\n"), ["not valid TOML"]),
}


def test_nul_config_path_cannot_be_read(capsys):
    assert main(["build", "--config", "a\0b.toml"]) == 1
    err = capsys.readouterr().err
    assert "cannot read the config" in err
    assert "not valid TOML" not in err


def test_nul_devagent_config_cannot_be_read(tmp_path, capsys):
    p = write_config(tmp_path, devagent_config='"a\\u0000b.toml"')
    assert main(["build", "--config", str(p)]) == 1
    err = capsys.readouterr().err
    assert "cannot read the devagent config" in err
    assert "not valid TOML" not in err


@pytest.mark.parametrize("case", sorted(DEVAGENT_ERRORS))
def test_devagent_config_errors_exit_1(tmp_path, capsys, case):
    make, fragments = DEVAGENT_ERRORS[case]
    p, dfile = make(tmp_path)
    assert main(["build", "--config", str(p)]) == 1
    err = capsys.readouterr().err
    assert str(dfile) in err, err
    assert [f for f in fragments if f not in err] == [], err
    if any("UTF-8 at byte" in f for f in fragments):
        assert "not valid TOML" not in err, err


def _config_missing(folder):
    return _missing(folder), _missing(folder), "cannot read the config: "


def _devagent_missing_reason(folder):
    p, dfile = _devagent_missing(folder)
    return p, dfile, "cannot read the devagent config: "


def _devagent_under_file(folder):
    (folder / "f").write_bytes(b"x")
    return write_config(folder, devagent_config='"f/x.toml"'), folder / "f" / "x.toml", "cannot read the devagent config: "


@pytest.mark.parametrize("make", [_config_missing, _devagent_missing_reason, _devagent_under_file],
                         ids=["config-missing", "devagent-missing", "devagent-under-file"])
def test_missing_config_keeps_the_open_reason(tmp_path, capsys, make):
    """A missing config names the open's own reason, unchanged by #128 (Q1 (a)
    changes only the {label} readers)."""
    p, dfile, prefix = make(tmp_path)
    assert main(["build", "--config", str(p)]) == 1
    err = capsys.readouterr().err
    assert f"{dfile}: {prefix}{open_strerror(dfile)}" in err, err


def test_config_doc_states_read_reasons():
    """docs/config.md "Encoding" states each read reason (#128, AC 8)."""
    text = section(markdown_text(ROOT / "docs" / "config.md"), "## Encoding")
    assert text is not None
    flat = " ".join(text.split())
    missing = [s for s in ("not a file", "not valid UTF-8 at byte", "save it without one") if s not in flat]
    assert missing == [], flat


def _devagent_site(tmp_path, devdoc_literal):
    """A gantry config in g/, a devagent config in d/, one project p."""
    d = tmp_path / "d"
    d.mkdir(parents=True)
    (d / "config.toml").write_bytes(("[project.p]\ndevdoc_dir = " + devdoc_literal + "\n").encode("utf-8"))
    p = write_config(tmp_path / "g", devagent_config='"../d/config.toml"')
    return p, d


def test_relative_devdoc_resolves_against_devagent_dir(tmp_path, monkeypatch):
    p, d = _devagent_site(tmp_path, '"plans"')
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    sites, _ = load_sites(cfg.load_config(os.path.relpath(p, cwd)))
    assert norm(sites[0].planning_dir) == norm(d / "plans")
    assert not under(sites[0].planning_dir, p.parent)
    assert not under(sites[0].planning_dir, cwd)


def test_tilde_expands_in_devdoc_dir(tmp_path, monkeypatch):
    home = tmp_path / "home"
    set_home(monkeypatch, home)
    p, _ = _devagent_site(tmp_path, '"' + "~" + "/plans" + '"')
    sites, _ = load_sites(cfg.load_config(p))
    assert norm(sites[0].planning_dir) == norm(home / "plans")


@pytest.mark.skipif(os.name == "nt", reason="a drive-letter path is absolute on Windows")
def test_drive_devdoc_is_site_problem_on_linux(tmp_path, capsys):
    p, _ = _devagent_site(tmp_path, '"' + DRIVE + "/" + "plans" + '"')
    sites, _ = load_sites(cfg.load_config(p))
    assert sites[0].problem.startswith("devdoc_dir is rooted but not absolute")
    assert sites[0].planning_dir is None
    # The only site is not built, so no page is written: a problem, not a crash.
    assert main(["build", "--config", str(p)]) == 1


@pytest.mark.skipif(os.name != "nt", reason="a /-rooted path is absolute on Linux")
def test_rooted_devdoc_is_site_problem_on_windows(tmp_path, capsys):
    p, _ = _devagent_site(tmp_path, '"' + "/" + "srv" + "/plans" + '"')
    sites, _ = load_sites(cfg.load_config(p))
    assert sites[0].problem.startswith("devdoc_dir is rooted but not absolute")
    assert sites[0].planning_dir is None
    # The only site is not built, so no page is written: a problem, not a crash.
    assert main(["build", "--config", str(p)]) == 1


# --- docs/config.md lists every registry key ---------------------------------------


def test_config_doc_unit_hours_refuses_huge_int():
    # #117: an int too large to convert to a float is refused, not raised.
    text = (ROOT / "docs" / "config.md").read_text(encoding="utf-8")
    (row,) = [row for table in md_tables(text) for row in table.rows if row[0] == "`default_unit_hours`"]
    assert "too large to convert to a float" in row[1]


def test_docs_list_every_key():
    text = (ROOT / "docs" / "config.md").read_text(encoding="utf-8")
    rows = [row for table in md_tables(text) for row in table.rows]
    missing = [
        key.name
        for key in (cfg.KEYS + cfg.SITE_KEYS + cfg.REQUIREMENTS_KEYS + cfg.REFRESH_KEYS + cfg.MACHINE_KEYS
                    + cfg.LIVE_KEYS + cfg.PROMETHEUS_KEYS + cfg.SERVE_KEYS + cfg.LOOK_BACK_KEYS + cfg.LINK_KEYS)
        if not any(row[0] == key.doc_name and key.owner in row for row in rows)
    ]
    assert missing == []


# --- every registry key has a field that load_config fills -------------------------


# The keys whose field on Config has another name.
FIELD_OF = {"site": "sites", "machine": "machines", "link": "links"}


def test_every_key_has_a_field():
    fields = {f.name for f in dataclasses.fields(cfg.Config)}
    site_fields = {f.name for f in dataclasses.fields(cfg.SiteOverride)}
    missing = [key.name for key in cfg.KEYS if FIELD_OF.get(key.name, key.name) not in fields]
    missing += [key.name for key in cfg.SITE_KEYS if key.name not in site_fields]
    requirements_fields = {f.name for f in dataclasses.fields(cfg.RequirementsSettings)}
    missing += [key.name for key in cfg.REQUIREMENTS_KEYS if key.name not in requirements_fields]
    refresh_fields = {f.name for f in dataclasses.fields(cfg.RefreshSettings)}
    missing += [key.name for key in cfg.REFRESH_KEYS if key.name not in refresh_fields]
    for registry, record in ((cfg.MACHINE_KEYS, cfg.MachineSettings), (cfg.LIVE_KEYS, cfg.LiveSettings),
                             (cfg.PROMETHEUS_KEYS, cfg.PrometheusSettings), (cfg.LINK_KEYS, cfg.LinkSettings)):
        named = {f.name for f in dataclasses.fields(record)}
        missing += [key.name for key in registry if key.name not in named]
    serve_fields = {f.name for f in dataclasses.fields(cfg.ServeSettings)}
    missing += [key.name for key in cfg.SERVE_KEYS if key.name not in serve_fields]
    look_back_fields = {f.name for f in dataclasses.fields(cfg.LookBackSettings)}
    missing += [key.name for key in cfg.LOOK_BACK_KEYS if key.name not in look_back_fields]
    assert missing == []


def test_id_token_re_has_one_home():
    import gantry.cli
    import gantry.sites

    assert gantry.sites.ID_TOKEN_RE is cfg.ID_TOKEN_RE
    assert cfg.ID_TOKEN_RE.pattern == "[A-Za-z0-9][A-Za-z0-9_.-]*"
    assert gantry.cli.shown is gantry.sites.shown


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, True),
        (6, True),
        (2.5, True),
        (10**308, True),
        (1e308, True),
        (10**400, False),
        (-(10**400), False),
        (float("inf"), False),
        (float("-inf"), False),
        (float("nan"), False),
        (True, False),
        (False, False),
        ("1", False),
        (None, False),
        ([1], False),
    ],
    ids=repr,
)
def test_finite_number(value, expected):
    # Never raises: an int too large to convert to a float is not finite (#117).
    assert cfg.finite_number(value) is expected


def test_finite_rule_has_one_home():
    import gantry.attention
    import gantry.portfolio_file

    assert gantry.portfolio_file.finite_number is cfg.finite_number
    assert gantry.attention.finite_number is cfg.finite_number


def test_config_doc_estimates_key():
    doc = (ROOT / "docs" / "config.md").read_bytes().decode("utf-8")
    row = next(line for line in doc.splitlines() if line.startswith("| `estimates` |"))
    assert "`false` turns discovery off" in row
    assert "read whatever its name" in row
    assert "no effect on the build" not in row


def test_config_doc_requirements_rows():
    doc = (ROOT / "docs" / "config.md").read_bytes().decode("utf-8")
    lines = doc.splitlines()
    row = next(line for line in lines if line.startswith("| `requirements` |"))
    assert "requirements-format.md" in row and "in the trace" in row
    row = next(line for line in lines if line.startswith("| `br_namespace` |"))
    assert "`life`" in row
    sites = " ".join(doc.split("## Sites", 1)[1].split("\n## ", 1)[0].split())
    assert "cannot be in the trace" in sites
    assert "[site.lighthouse]" in doc


# --- fires_check_days and whether as_of was written (#30) ---------------------------


def test_fires_check_days_default_and_set(tmp_path):
    c = cfg.load_config(write_config(tmp_path / "absent"))
    assert c.fires_check_days == 3 and type(c.fires_check_days) is int
    c = cfg.load_config(write_config(tmp_path / "five", fires_check_days="5"))
    assert c.fires_check_days == 5
    # Any integer of at least 1 loads; still_a_fire cannot overflow on it (#30).
    c = cfg.load_config(write_config(tmp_path / "huge", fires_check_days=str(10**30)))
    assert c.fires_check_days == 10**30


def test_as_of_pinned(tmp_path):
    c = cfg.load_config(write_config(tmp_path / "pinned", as_of="2026-01-20"))
    assert c.as_of_pinned is True and c.as_of == date(2026, 1, 20)
    c = cfg.load_config(write_config(tmp_path / "unpinned"))
    assert c.as_of_pinned is False  # test_as_of_absent_is_today owns the date


def _doc_row(name, owner=None):
    """The one row of docs/config.md for the key `name`; `owner` tells apart two tables' keys of one name."""
    from helpers_docs import markdown_text

    lines = markdown_text(ROOT / "docs" / "config.md").split("\n")
    rows = [line for line in lines if line.startswith(f"| `{name}` |")
            and (owner is None or line.endswith(f"| {owner} |"))]
    assert len(rows) == 1, name
    return rows[0]


def test_config_doc_fires_rows():
    # docs/config.md's editor note names this test beside the two rows (#30).
    row = _doc_row("fires_list")
    assert "`gantry fires`" in row and "(fires-list.md)" in row
    row = _doc_row("fires_check_days")
    assert "`3`" in row and "portfolio" in row


# --- the [refresh] table (#35) ------------------------------------------------------


def test_refresh_defaults_and_values(tmp_path):
    c = cfg.load_config(write_config(tmp_path / "absent"))
    assert c.refresh == cfg.RefreshSettings(None, 15, (), 10)
    p = write_config(tmp_path / "set", tail=RF + 'dir = "rf"\ninterval_minutes = 1\n'
                     'update = [["git", "pull"], ["x"]]\nstep_timeout_minutes = 3\n')
    c = cfg.load_config(p)
    assert isinstance(c.refresh.dir, PurePath) and norm(c.refresh.dir) == norm(tmp_path / "set" / "rf")
    assert c.refresh.interval_minutes == 1
    assert c.refresh.update == (("git", "pull"), ("x",))
    assert c.refresh.step_timeout_minutes == 3
    c = cfg.load_config(write_config(tmp_path / "max", tail=RF + "interval_minutes = 1440\n"))
    assert c.refresh == cfg.RefreshSettings(None, 1440, (), 10)


def test_config_doc_refresh_rows():
    expected = {
        "[refresh]": ("table", "none"),
        "dir": ("path", "none"),
        "interval_minutes": (FROM_1_TO_1440, "`15`"),
        "update": (COMMANDS, "`[]`"),
        "step_timeout_minutes": (FROM_1_TO_1440, "`10`"),
    }
    for name, (kind, default) in expected.items():
        cells = [cell.strip() for cell in _doc_row(name).split("|")[1:-1]]
        assert kind in cells[1] and cells[3].startswith(default) and cells[5] == "#35", cells


def test_sample_config_has_no_refresh_table():
    # The sample installation has no refresh job; the refresh tests write their own tables.
    assert "refresh" not in tomllib.loads(Path(GANTRY_SAMPLE).read_text(encoding="utf-8"))


# --- the [machine.<name>] and [live] tables (#278) ------------------------------------


def test_machine_tables_load_in_file_order(tmp_path):
    p = write_config(tmp_path, tail='\n[machine.tern]\nfile = "live/tern.json"\n' + GANNET + 'file = "g.json"\n')
    c = cfg.load_config(p)
    assert list(c.machines) == ["tern", "gannet"]
    assert [type(m) for m in c.machines.values()] == [cfg.MachineSettings] * 2
    assert norm(c.machines["tern"].file) == norm(tmp_path / "live" / "tern.json")
    assert norm(c.machines["gannet"].file) == norm(tmp_path / "g.json")
    assert cfg.load_config(write_config(tmp_path / "none")).machines == {}


ON_GANNET = "http://gannet.example"
BAD_URLS = {
    "ftp": "ftp://gannet.example/s3cret",
    "no-scheme": "gannet.example/s3cret",
    "slashes-only": "/" + "/gannet.example/s3cret",
    "user": "http://s3cret@gannet.example/",
    "user-password": "https://keeper:s3cret@gannet.example/",
    "query": ON_GANNET + "/snapshot.json?token=s3cret",
    "empty-query": ON_GANNET + "/s3cret?",
    "fragment": ON_GANNET + "/snapshot.json#s3cret",
    "upper-host": "http://Gannet.example/s3cret",
    "space": ON_GANNET + "/s3cret snapshot",
    "newline": ON_GANNET + "/s3cret\n",
    "port-0": ON_GANNET + ":0/s3cret",
    "port-65536": ON_GANNET + ":65536/s3cret",
    "dots": ON_GANNET + "/../s3cret",
    "number-host": "http://192.168.1.300/s3cret",
    "bracket-open": "http://[::1/s3cret",
    "bracket-zz": "http://[::zz]/s3cret",
    "bracket-not-an-address": "http://[1:2]/s3cret",
    "bracket-zone": "http://[fe80::1%25eth0]/s3cret",
    "long": ON_GANNET + "/s3cret" + "a" * (2049 - len(ON_GANNET + "/s3cret")),
}


@pytest.mark.parametrize("case", sorted(BAD_URLS))
def test_machine_url_is_refused(tmp_path, case):
    """No refusal prints the address: it may hold a password (#282)."""
    url = BAD_URLS[case]
    assert "s3cret" in url
    with pytest.raises(cfg.ConfigError) as refused:
        cfg.load_config(write_config(tmp_path, tail=GANNET + f"url = {json.dumps(url)}\n"))
    message = str(refused.value).split(": ", 1)[1]
    assert "'machine.gannet.url'" in message and "s3cret" not in message and url not in message
    if case == "long":
        assert message.endswith("must be at most 2048 characters")
    elif case == "number-host":
        assert message.endswith("has a host that ends in a number but is not an IP address of four numbers from 0 to 255")
    else:
        assert URL_RULE in message


@pytest.mark.parametrize("url", [
    ON_GANNET, "https://gannet.example", ON_GANNET + "/", "https://gannet.example:8443/snapshot.json",
    ON_GANNET + ":65535/a/b_c/", "http://192.0.2.7:8080/snapshot.json", "https://[2001:db8::7]:8443/snapshot.json",
    "http://[::1]/"])
def test_machine_url_loads(tmp_path, url):
    c = cfg.load_config(write_config(tmp_path, tail=GANNET + f'url = "{url}"\n'))
    assert c.machines == {"gannet": cfg.MachineSettings(file=None, url=url)}
    assert c.config_version == 2


def test_live_defaults_and_bounds(tmp_path):
    assert cfg.load_config(write_config(tmp_path / "absent")).live == cfg.LiveSettings(120, 3)
    for value in (3, 60):
        c = cfg.load_config(write_config(tmp_path / f"fetch-{value}", tail=LIVE + f"fetch_timeout_seconds = {value}\n"))
        assert c.live == cfg.LiveSettings(120, value)
    for value in (1, 86400):
        c = cfg.load_config(write_config(tmp_path / str(value), tail=LIVE + f"max_age_seconds = {value}\n"))
        assert c.live.max_age_seconds == value


def test_config_version_did_not_move(tmp_path):
    p = write_config(tmp_path, tail=GANNET + 'file = "g.json"\ntravels = true\nprometheus_label = "host"\n'
                     'prometheus_value = "gannet"\n' + LIVE + "max_age_seconds = 60\n"
                     + PROM_URL + "answered_within_seconds = 600\n")
    assert cfg.CONFIG_VERSION == cfg.load_config(p).config_version == 2


def test_config_doc_machine_rows():
    expected = {
        "[machine.<name>]": ("table", "none", "#278"),
        "file": ("path", "none", "#278"),
        "[live]": ("table", "none", "#278"),
        "max_age_seconds": (FROM_1_TO_86400, "`120`", "#278"),
        "url": ("a string", "none", "#282"),
        "fetch_timeout_seconds": (FROM_3_TO_60, "`3`", "#282"),
    }
    for name, (kind, default, owner) in expected.items():
        cells = [cell.strip() for cell in _doc_row(name, owner).split("|")[1:-1]]
        assert kind in cells[1] and cells[3].startswith(default), cells
        assert cells[5] == owner, cells
    file_row, url_row = _doc_row("file", "#278"), _doc_row("url", "#282")
    assert "only when `lane_plan` is set" in file_row
    for row in (file_row, url_row):
        assert "one of `file` and `url`" in row
    assert "never connects" in url_row and "`not read by a build`" in url_row
    assert "not [sample mode]" in url_row
    assert "more than the two seconds" in _doc_row("fetch_timeout_seconds")


# --- the [prometheus] table and each machine's label (#287) ---------------------------


def _labelled(label, value='"gannet"'):
    """A machine table's text with a Prometheus label; json.dumps gives a TOML basic string."""
    return GANNET + f'file = "g.json"\nprometheus_label = {json.dumps(label)}\nprometheus_value = {value}\n'


def _refusal(folder, tail):
    with pytest.raises(cfg.ConfigError) as refused:
        cfg.load_config(write_config(folder, tail=tail))
    return str(refused.value).split(": ", 1)[1]


@pytest.mark.parametrize("name", ["my-label", "1a", "", "__name__", "__x", "h\xf4te", "a b", 'a"b', "host\n"])
def test_prometheus_label_name_is_refused(tmp_path, name):
    assert _refusal(tmp_path, _labelled(name)) == (
        "key 'machine.gannet.prometheus_label' must be a Prometheus label name of ASCII letters, digits and '_', "
        f"with no digit first and not '__' first, not {ascii(name)}")


@pytest.mark.parametrize("name", ["host", "_h1", "Machine"])
def test_prometheus_label_name_loads(tmp_path, name):
    machine = cfg.load_config(write_config(tmp_path, tail=_labelled(name))).machines["gannet"]
    assert (machine.prometheus_label, machine.prometheus_value, machine.travels) == (name, "gannet", False)


def test_prometheus_value(tmp_path):
    for n, value in enumerate(['we"ird', "a\\b", "{}", "h\xf4te", "x" * 128]):
        c = cfg.load_config(write_config(tmp_path / f"good-{n}", tail=_labelled("host", json.dumps(value))))
        assert c.machines["gannet"].prometheus_value == value
    for n, value in enumerate(["", "x" * 129, "a\nb", "a\tb"]):
        assert _refusal(tmp_path / f"bad-{n}", _labelled("host", json.dumps(value))) == (
            f"key 'machine.gannet.prometheus_value' must be 1 to 128 printable characters, not {ascii(value)}")
    for only in ("prometheus_label", "prometheus_value"):
        assert _refusal(tmp_path / only, GANNET + f'file = "g.json"\n{only} = "host"\n') == (
            "keys 'machine.gannet.prometheus_label' and 'machine.gannet.prometheus_value' go together; "
            f"only '{only}' is set")


@pytest.mark.parametrize("url", ["https://keeper:s3cret@prometheus.example/", "http://prometheus.example/?token=s3cret",
                                 "http://prometheus.example/#s3cret", "ftp://prometheus.example/s3cret"])
def test_prometheus_url_is_refused(tmp_path, url):
    """No refusal prints the address: it may hold a password."""
    message = _refusal(tmp_path, PROM + f'url = "{url}"\n')
    assert message == PROM_URL_RULE and "s3cret" not in message


@pytest.mark.parametrize("url", ["http://prometheus.example", "https://prometheus.example:9090",
                                 "https://monitor.example/prometheus/", "http://[::1]:9090/"])
def test_prometheus_url_loads(tmp_path, url):
    assert cfg.load_config(write_config(tmp_path, tail=PROM + f'url = "{url}"\n')).prometheus.url == url


def test_prometheus_defaults_and_values(tmp_path):
    assert cfg.load_config(write_config(tmp_path / "none")).prometheus is None
    c = cfg.load_config(write_config(tmp_path / "url", tail=PROM_URL))
    assert c.prometheus == cfg.PrometheusSettings(
        url="http://prometheus.example:9090", file=None, answered_within_seconds=90, load_per_core_limit=2,
        cpu_percent_limit=95, memory_percent_limit=90, disk_percent_limit=95, sensor_percent_limit=98,
        leave_out_disks=(), leave_out_sensors=())
    ends = {"low": (90, 0.001, 0.001), "high": (3600, 1000, 100)}
    for name, (window, load, percent) in ends.items():
        c = cfg.load_config(write_config(
            tmp_path / name, tail=PROM_URL + f"answered_within_seconds = {window}\nload_per_core_limit = {load}\n"
            + "".join(f"{key} = {percent}\n" for key in LIMIT_KEYS)))
        assert (c.prometheus.answered_within_seconds, c.prometheus.load_per_core_limit) == (window, load)
        assert [getattr(c.prometheus, key) for key in LIMIT_KEYS] == [percent] * 4
    c = cfg.load_config(write_config(tmp_path / "file", tail=PROM + 'file = "live/h.json"\n'
                                     'leave_out_disks = ["/boot", "E:"]\n'
                                     'leave_out_sensors = ["coretemp temp1", "nvme temp1"]\n'))
    assert c.prometheus.url is None and norm(c.prometheus.file) == norm(tmp_path / "file" / "live" / "h.json")
    assert c.prometheus.leave_out_disks == ("/boot", "E:")
    assert c.prometheus.leave_out_sensors == ("coretemp temp1", "nvme temp1")
    # The machine's keys stand without a [prometheus] table.
    c = cfg.load_config(write_config(tmp_path / "keys", tail=_labelled("host") + "travels = true\n"))
    assert c.prometheus is None and c.machines["gannet"].travels is True


def test_config_doc_prometheus_rows():
    expected = {
        "[prometheus]": ("table", "none"),
        "url": ("a string", "none"),
        "file": ("path", "none"),
        "answered_within_seconds": (FROM_90_TO_3600, "`90`"),
        "load_per_core_limit": (LOAD_LIMIT, "`2`"),
        "cpu_percent_limit": (PERCENT, "`95`"),
        "memory_percent_limit": (PERCENT, "`90`"),
        "disk_percent_limit": (PERCENT, "`95`"),
        "sensor_percent_limit": (PERCENT, "`98`"),
        "leave_out_disks": (STRINGS, "`[]`"),
        "leave_out_sensors": (STRINGS, "`[]`"),
        "prometheus_label": ("a string", "none"),
        "prometheus_value": ("a string of 1 to 128 printable characters", "none"),
        "travels": ("true or false", "`false`"),
    }
    assert {key.name for key in cfg.PROMETHEUS_KEYS} < set(expected)
    for name, (kind, default) in expected.items():
        owner = "#348" if name == "leave_out_sensors" else "#287"
        cells = [cell.strip() for cell in _doc_row(name, owner).split("|")[1:-1]]
        assert kind in cells[1] and cells[3].startswith(default) and cells[5] == owner, cells
    assert "target label" in _doc_row("prometheus_label", "#287")
    assert "not [sample mode]" in _doc_row("url", "#287")
    adding = section(markdown_text(ROOT / "docs" / "config.md"), "## Adding a key")
    assert "`PROMETHEUS_KEYS`" in adding and "`PrometheusSettings`" in adding


# --- lane_plan (#283) ----------------------------------------------------------------


def test_lane_plan_is_optional(tmp_path):
    assert cfg.load_config(write_config(tmp_path / "absent")).lane_plan is None
    c = cfg.load_config(write_config(tmp_path / "set", lane_plan='"lanes.toml"'))
    assert norm(c.lane_plan) == norm(tmp_path / "set" / "lanes.toml")
    assert cfg.CONFIG_VERSION == c.config_version == 2


def test_config_doc_lane_plan_row():
    cells = [cell.strip() for cell in _doc_row("lane_plan").split("|")[1:-1]]
    assert (cells[1], cells[2], cells[3], cells[5]) == ("path", "no", "none", "#283")
    assert "(lane-plan.md)" in cells[4] and "without it there is no such page" in cells[4]


# --- the [serve] table (#64) --------------------------------------------------------


def test_serve_defaults_and_values(tmp_path):
    c = cfg.load_config(write_config(tmp_path / "absent"))
    assert c.serve == cfg.ServeSettings(None, 8080, ())
    p = write_config(tmp_path / "set", tail=SV + 'address = "192.0.2.1"\nport = 8443\n'
                     'hostnames = ["Build.Example", "b.example"]\n')
    assert cfg.load_config(p).serve == cfg.ServeSettings("192.0.2.1", 8443, ("Build.Example", "b.example"))
    for port in (1, 65535):
        p = write_config(tmp_path / f"port-{port}", tail=SV + f"port = {port}\n")
        assert cfg.load_config(p).serve.port == port
    # The loader checks only that address is a string; gantry serve judges its value (D2).
    for n, address in enumerate(("0.0.0.0", "")):
        p = write_config(tmp_path / f"address-{n}", tail=SV + f'address = "{address}"\n')
        assert cfg.load_config(p).serve.address == address


def test_live_pages_key(tmp_path, capsys):
    """A test of its own, not rows of ERROR_CASES: SERVE_ROWS counts #64's (#290)."""
    assert cfg.load_config(write_config(tmp_path / "absent", tail=SV)).serve.live_pages is False
    for given, expected in (("true", True), ("false", False)):
        p = write_config(tmp_path / given, tail=SV + f"live_pages = {given}\n")
        assert cfg.load_config(p).serve == cfg.ServeSettings(None, 8080, (), expected)
    for n, (given, shown) in enumerate((("1", "1"), ('"yes"', "a string"))):
        p = write_config(tmp_path / f"bad-{n}", tail=SV + f"live_pages = {given}\n")
        assert main(["build", "--config", str(p)]) == 1
        assert f"key 'serve.live_pages' must be true or false, not {shown}" in (
            capsys.readouterr().err)


def test_live_pages_on_needs_a_lane_plan_and_machines(tmp_path):
    found = {}
    for n, (key, plan, machine) in enumerate(itertools.product((False, True), repeat=3)):
        tail = (SV + "live_pages = true\n" if key else "") + (GANNET + 'file = "g.json"\n' if machine else "")
        p = write_config(tmp_path / str(n), lane_plan='"lanes.toml"' if plan else None, tail=tail)
        found[key, plan, machine] = cfg.live_pages_on(cfg.load_config(p))
    assert len(found) == 8 and [case for case, on in found.items() if on] == [(True, True, True)]


def test_config_doc_live_pages_row():
    cells = [cell.strip() for cell in _doc_row("live_pages", "#290").split("|")[1:-1]]
    assert (cells[1], cells[2], cells[3], cells[5]) == ("true or false", "no", "`false`", "#290")
    assert "`lane_plan`" in cells[4] and "`[machine.<name>]`" in cells[4]


def test_config_doc_serve_rows():
    expected = {
        "[serve]": ("table", "none"),
        "address": ("a string", "none"),
        "port": (PORT, "`8080`"),
        "hostnames": (NAMES, "`[]`"),
    }
    for name, (kind, default) in expected.items():
        cells = [cell.strip() for cell in _doc_row(name, "#64").split("|")[1:-1]]
        assert kind in cells[1] and cells[3].startswith(default) and cells[5] == "#64", cells


def test_config_doc_link_rows():
    expected = {
        "[[link]]": ("a list of tables", "no", "none"),
        "label": ("1 to 30 printable characters", "yes", "none"),
        "address": ("at most 2048 characters", "yes", "none"),
        "allow_http": ("true or false", "no", "`false`"),
    }
    for name, (kind, required, default) in expected.items():
        cells = [cell.strip() for cell in _doc_row(name, "#293").split("|")[1:-1]]
        assert kind in cells[1] and (cells[2], cells[3], cells[5]) == (required, default, "#293"), cells
    adding = section(markdown_text(ROOT / "docs" / "config.md"), "## Adding a key")
    assert "`LINK_KEYS`" in adding and "`LinkSettings`" in adding


def test_sample_config_has_no_serve_table():
    # The demo is built, not served (#64).
    assert "serve" not in tomllib.loads(Path(GANTRY_SAMPLE).read_text(encoding="utf-8"))


# --- config_version 2 and portfolio_json (#12) ----------------------------------------

VERSION_1_REFUSAL = ("config_version 1 is older than config_version 2, the version this Gantry reads; set "
                     'config_version = 2 and add portfolio_json = "<path>" (devagent\'s portfolio JSON); '
                     "docs/config.md lists what changed")


def version_1_file(tmp_path):
    """A config as version 1 wrote it: no portfolio_json."""
    return write_config(tmp_path, config_version="1", portfolio_json=None)


def test_version_1_is_refused_naming_both_numbers_and_the_key(tmp_path):
    path = version_1_file(tmp_path)
    with pytest.raises(cfg.ConfigError) as refused:
        cfg.load_config(path)
    assert str(refused.value) == f"{path}: {VERSION_1_REFUSAL}"


def test_version_1_remedy_recovers(tmp_path):
    """Applying both printed edits to the refused file makes it load."""
    path = version_1_file(tmp_path)
    with pytest.raises(cfg.ConfigError):
        cfg.load_config(path)
    text = path.read_bytes().decode("utf-8")
    assert "config_version = 1\n" in text and "portfolio_json" not in text
    path.write_bytes(text.replace("config_version = 1\n",
                                  'config_version = 2\nportfolio_json = "portfolio.json"\n').encode("utf-8"))
    config = cfg.load_config(path)
    assert config.config_version == 2
    assert config.portfolio_json == PurePath(os.path.abspath(tmp_path / "portfolio.json"))


def test_version_2_without_portfolio_json_is_refused(tmp_path):
    path = write_config(tmp_path, portfolio_json=None)
    with pytest.raises(cfg.ConfigError) as refused:
        cfg.load_config(path)
    assert str(refused.value) == f"{path}: missing required key 'portfolio_json'"


def test_sample_config_loads_at_version_2():
    config = cfg.load_config(GANTRY_SAMPLE)
    assert cfg.CONFIG_VERSION == config.config_version == 2
    assert config.portfolio_json == PurePath(os.path.normpath(SAMPLES / "devagent" / "out" / "portfolio"
                                                              / "portfolio.json"))


def test_portfolio_json_is_a_file_root(tmp_path):
    from gantry.sites import config_roots

    key = next(key for key in cfg.KEYS if key.name == "portfolio_json")
    assert (key.kind, key.required, key.root, key.owner) == ("path", True, "file", "#12")
    names = [key.name for key in cfg.KEYS]
    assert names.index("portfolio_json") == names.index("devagent_config") + 1
    config = cfg.load_config(write_config(tmp_path))
    found = [r for r in config_roots(config).roots if r.key == "portfolio_json"]
    assert len(found) == 1 and found[0].kind == "file" and not found[0].writable

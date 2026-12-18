# Copyright 2026 Gijs Bos
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Runs `hermitcrm` the way launchd does, in a fresh process, for the wire-level
tests (tests/test_send_wire.py):

    python tests/wire_launch.py --data <dir> send due

It changes three things before `hermitcrm` is imported, and nothing else:

- WIRE_NOW (an ISO minute, required): the clock. `datetime.datetime` and
  `datetime.date` in the `datetime` module are replaced by subclasses whose
  `now()` / `today()` / `utcnow()` give that moment, so every `from datetime import
  datetime` in the package sees it. Their metaclass makes `isinstance` defer to the
  real classes and makes calling them build real objects, so nothing the app
  writes is of a strange type (checked below with the app's own YAML writer).
- WIRE_IMAP_PORT (required): `hermitcrm.mailtls.imap_ssl` is wrapped so port 993
  goes to the test server's port. The host must be localhost or 127.0.0.1; the
  connection itself is the app's own (`ssl.create_default_context()`, which
  verifies the test certificate through SSL_CERT_FILE).
- Guards, each loud: reading or writing the OS secret store (macOS Keychain,
  Secret Service), running the `security` or `secret-tool` programs, or any
  network connection or name lookup that is not loopback writes the reason to
  WIRE_MARKER and ends the process at once with exit code 97. The test asserts
  exit 0 and no marker, so a guard that fires fails the test.

Standard library only."""

from __future__ import annotations

import ipaddress
import os
import sys
import traceback

GUARD_EXIT = 97
LOOPBACK_NAMES = {"localhost", "::1"}


def is_loopback(host) -> bool:
    """`localhost`, `::1`, or an IP literal in a loopback range (127.0.0.0/8, ::1).
    A name that merely starts with "127." is not: it would go to real DNS."""
    host = _host(host)
    if host in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _trip(reason: str) -> None:
    """A guard fired: say why in the marker file and stop now (no cleanup, no
    `finally`, no chance for the caller to catch it)."""
    marker = os.environ.get("WIRE_MARKER") or "wire-guard-tripped.txt"
    try:
        with open(marker, "a", encoding="utf-8") as fh:
            fh.write(f"{reason}\n{''.join(traceback.format_stack())}\n")
    finally:
        os._exit(GUARD_EXIT)


def _host(value) -> str:
    if isinstance(value, bytes):
        value = value.decode("ascii", "replace")
    return str(value or "").strip().lower()


# ------------------------------------------------------------ network guard

def install_network_guard() -> None:
    import socket

    real_getaddrinfo = socket.getaddrinfo
    real_create_connection = socket.create_connection
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex

    loopback = is_loopback

    def getaddrinfo(host, *args, **kwargs):
        if not loopback(host):
            _trip(f"name lookup of a host that is not loopback: {host!r}")
        return real_getaddrinfo(host, *args, **kwargs)

    def create_connection(address, *args, **kwargs):
        if not loopback(address[0]):
            _trip(f"connection to a host that is not loopback: {address!r}")
        return real_create_connection(address, *args, **kwargs)

    def check(sock, address) -> None:
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            if not loopback(address[0]):
                _trip(f"socket connect to an address that is not loopback: {address!r}")
        else:
            _trip(f"socket connect of family {sock.family!r}: {address!r}")

    def connect(self, address):
        check(self, address)
        return real_connect(self, address)

    def connect_ex(self, address):
        check(self, address)
        return real_connect_ex(self, address)

    def lookup(name, real):
        def guarded(host="", *args, **kwargs):
            if not loopback(host):
                _trip(f"socket.{name} of a host that is not loopback: {host!r}")
            return real(host, *args, **kwargs)
        return guarded

    socket.getaddrinfo = getaddrinfo
    socket.create_connection = create_connection
    socket.socket.connect = connect
    socket.socket.connect_ex = connect_ex
    # Direct DNS calls (getfqdn is the one smtplib makes when not told a name).
    for name in ("gethostbyname", "gethostbyname_ex", "gethostbyaddr", "getfqdn"):
        setattr(socket, name, lookup(name, getattr(socket, name)))


# ----------------------------------------------------- secret-store programs

def install_program_guard() -> None:
    """No `security` (macOS Keychain) or `secret-tool` (Secret Service) process, by
    whatever path it is reached."""
    import subprocess

    real = subprocess.Popen
    refused = {"security", "secret-tool"}

    class GuardedPopen(real):
        def __init__(self, args, *rest, **kwargs):
            first = args if isinstance(args, (str, bytes)) else (list(args) or [""])[0]
            name = os.path.basename(os.fsdecode(first).split()[0] if first else "")
            if name in refused:
                _trip(f"the program {name!r} was started: {args!r}")
            super().__init__(args, *rest, **kwargs)

    subprocess.Popen = GuardedPopen


# --------------------------------------------------------------------- clock

def install_clock(stamp: str) -> None:
    import datetime as dt

    real_datetime, real_date = dt.datetime, dt.date
    frozen = real_datetime.strptime(stamp, "%Y-%m-%dT%H:%M")

    class _Meta(type):
        def __instancecheck__(cls, obj):
            return isinstance(obj, cls._real)

        def __subclasscheck__(cls, sub):
            return issubclass(sub, cls._real)

        def __call__(cls, *args, **kwargs):           # build real objects
            return cls._real(*args, **kwargs)

    class FakeDatetime(real_datetime, metaclass=_Meta):
        _real = real_datetime

        @classmethod
        def now(cls, tz=None):
            return frozen if tz is None else frozen.astimezone(tz)

        @classmethod
        def today(cls):
            return frozen

        @classmethod
        def utcnow(cls):
            return frozen.astimezone(dt.timezone.utc).replace(tzinfo=None)

    class FakeDate(real_date, metaclass=_Meta):
        _real = real_date

        @classmethod
        def today(cls):
            return frozen.date()

    dt.datetime = FakeDatetime
    dt.date = FakeDate


def check_clock(stamp: str) -> None:
    """The clock patch works with what the app does with dates: real objects out,
    isinstance both ways, and the app's own front-matter writer (PyYAML) can write a
    date and a moment taken from the faked clock."""
    import datetime as dt

    from hermitcrm import models

    now = dt.datetime.now()
    problems = []
    if f"{now:%Y-%m-%dT%H:%M}" != stamp:
        problems.append(f"now() is {now}, not {stamp}")
    if type(now).__name__ != "datetime" or type(dt.date.today()).__name__ != "date":
        problems.append("now() or today() is not a real datetime/date")
    if not (isinstance(now, dt.datetime) and isinstance(now, dt.date)
            and isinstance(now.date(), dt.date) and not isinstance(now.date(), dt.datetime)):
        problems.append("isinstance does not see through the clock patch")
    if type(dt.datetime(2026, 1, 2, 3, 4)).__name__ != "datetime":
        problems.append("datetime(...) does not build a real datetime")
    if type(dt.datetime.strptime("2026-01-02", "%Y-%m-%d")).__name__ != "datetime":
        problems.append("strptime does not build a real datetime")
    try:
        text = models.dump_frontmatter({"sent": now, "day": dt.date.today(),
                                        "made": dt.datetime(2026, 1, 2, 3, 4)})
    except Exception as exc:                      # noqa: BLE001 - reported below
        problems.append(f"the front-matter writer failed on a faked date: {exc!r}")
    else:
        if stamp[:10] not in text:
            problems.append(f"the front-matter writer lost the date: {text!r}")
    if problems:
        _trip("clock self-test: " + "; ".join(problems))


# ----------------------------------------------- the app's secret store and IMAP

def install_app_guards(imap_port: int) -> None:
    from hermitcrm import mailtls, secrets

    def no_store(name):
        def refuse(*args, **kwargs):
            _trip(f"secrets.{name} was called: {args!r}")
        return refuse

    for name in ("keychain_lookup", "secret_service_lookup", "os_store_save"):
        setattr(secrets, name, no_store(name))

    real_imap = mailtls.imap_ssl

    def imap_ssl(host, port=993, timeout=None):
        if _host(host) not in ("localhost", "127.0.0.1"):
            _trip(f"IMAP connection to {host!r}")
        return real_imap(host, imap_port if port == 993 else port, timeout=timeout)

    mailtls.imap_ssl = imap_ssl


def main() -> int:
    stamp = os.environ.get("WIRE_NOW", "")
    port = os.environ.get("WIRE_IMAP_PORT", "")
    if not stamp or not port.isdigit():
        _trip("WIRE_NOW and WIRE_IMAP_PORT must be set")
    # Run as a script, this file's folder (tests/) is first on sys.path; the app must
    # not import a test module by accident.
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path[:] = [p for p in sys.path if os.path.abspath(p or ".") != here]
    install_network_guard()
    install_program_guard()
    # PyYAML keys its writers by class when it is imported: import it before the
    # clock patch, so it keys them by the real classes the app's objects are.
    import yaml  # noqa: F401
    install_clock(stamp)
    install_app_guards(int(port))
    check_clock(stamp)
    from hermitcrm import cli
    return cli.main(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())

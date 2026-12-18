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

"""Open tracking (sequences spec 6.14): off by default, twice.

A sequence's email is tracked only when all of these hold: `tracking_enabled` and
`tracking_understood` in config.toml (the Settings tick), `track_opens = true` on
its sequence, the company's country is known and not in `tracking_block_countries`,
and its sending domain has a relay in `tracking_hosts`. Anything else: no token,
no HTML part, no request. With tracking off, nothing in this module reads a
secret or opens a connection.

The relay is the user's own (relay/PROTOCOL.md): the mail carries a 1x1 image
`<relay>/o/<token>.gif`, and `pull` asks the relay for the events every 15 minutes
from the send job. Opens are shown and never acted on.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

from .models import normalise_country

# The keys in config.toml. None of them is in DEFAULT_CONFIG, so a new folder's
# config.toml keeps its bytes; agents never write them (AGENT_SEND_RULES).
ENABLED, UNDERSTOOD, HOSTS, BLOCK = ("tracking_enabled", "tracking_understood",
                                     "tracking_hosts", "tracking_block_countries")
KEYS = (ENABLED, UNDERSTOOD, HOSTS, BLOCK)
SECRET = "tracking_secret"              # secrets.NAMES: .secrets.toml or the OS store
KEYCHAIN_SERVICE = "hermitcrm-tracking"
KEYCHAIN_ACCOUNT = "relay"
# Every EU and EEA country plus Switzerland and the UK: a pixel needs consent there
# (ePrivacy Directive art. 5(3) and its national laws), so by default only contacts
# elsewhere are tracked. Wider than the spec's first list, on purpose.
DEFAULT_BLOCK = ("AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "ES", "FI", "FR", "GR",
                 "HR", "HU", "IE", "IS", "IT", "LI", "LT", "LU", "LV", "MT", "NL", "NO",
                 "PL", "PT", "RO", "SE", "SI", "SK", "CH", "GB")
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
_DOMAIN = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


@dataclass(frozen=True)
class Tracking:
    """The tracking settings of config.toml, read once. `on` is what counts."""
    enabled: bool = False
    understood: bool = False
    hosts: dict = field(default_factory=dict)       # sending domain -> relay base URL
    block: frozenset = frozenset(DEFAULT_BLOCK)
    problems: tuple = ()

    @property
    def on(self) -> bool:
        """Switched on, the risk understood, and at least one relay."""
        return self.enabled and self.understood and bool(self.hosts)

    def relay_for(self, domain: str) -> str:
        return self.hosts.get((domain or "").strip().lower(), "") if self.on else ""


def relay_problem(url: str) -> str:
    """'' when `url` can be a relay's base address, else why not: https only (http
    only on this computer), a host, no query, no user name or password."""
    try:
        parsed = urlparse(url)
        host = parsed.hostname or ""
        parsed.port                       # noqa: B018  (raises on a bad port)
    except ValueError:
        return f"{url!r} is not a web address"
    if parsed.scheme == "http" and host in LOCAL_HOSTS:
        pass
    elif parsed.scheme != "https":
        return f"{url!r}: a relay is reached over https (http only on localhost)"
    if not host:
        return f"{url!r} has no host name"
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        return f"{url!r}: give only the address, without a user, a query or a #"
    return ""


def clean_domain(value) -> str:
    domain = str(value or "").strip().lower().rstrip(".")
    return domain if _DOMAIN.match(domain) else ""


def block_list(raw) -> frozenset:
    """`tracking_block_countries` as codes (`UK` is `GB`, like company files)."""
    values = raw if isinstance(raw, (list, tuple)) else []
    return frozenset(c for c in (normalise_country(v) for v in values) if c)


def from_config(config: dict | None) -> Tracking:
    """The settings; a value that cannot be used is left out and named in `problems`
    (a host that is not https, a domain that is not one)."""
    c = config or {}
    problems: list[str] = []
    hosts: dict[str, str] = {}
    raw = c.get(HOSTS)
    if raw is not None and not isinstance(raw, dict):
        problems.append(f"{HOSTS} is a table: sending domain = relay address")
    for key, value in (raw.items() if isinstance(raw, dict) else []):
        domain = clean_domain(key)
        url = str(value or "").strip().rstrip("/")
        why = relay_problem(url) if domain else f"{key!r} is not a domain name"
        if why:
            problems.append(f"{HOSTS}: {why}")
            continue
        hosts[domain] = url
    block = block_list(c[BLOCK]) if BLOCK in c else frozenset(DEFAULT_BLOCK)
    if BLOCK in c and not isinstance(c[BLOCK], (list, tuple)):
        problems.append(f"{BLOCK} is a list of country codes; using the default")
        block = frozenset(DEFAULT_BLOCK)
    return Tracking(enabled=c.get(ENABLED) is True, understood=c.get(UNDERSTOOD) is True,
                    hosts=hosts, block=block, problems=tuple(problems))


def status_line(config: dict | None) -> tuple[str, str]:
    """(level, text) for doctor's one line: "ok" or "warn". Reads config only: no
    request and no secret lookup (the secret is checked by `doctor_line`)."""
    t = from_config(config)
    if not t.enabled:
        return "ok", "off"
    if not t.understood:
        return "warn", ("switched on, but the risk is not ticked as understood "
                        "(Settings > Sending > Open tracking), so it stays off")
    if not t.hosts:
        return "warn", "switched on, but no relay is set (tracking_hosts), so it stays off"
    return "ok", "on: " + ", ".join(f"{d} via {u}" for d, u in sorted(t.hosts.items()))


def secret(root, *, env=None, runner=None, platform=None) -> str:
    """The relay secret ('' when none): the environment, .secrets.toml, then the OS
    store. Only called while tracking is on."""
    import subprocess

    from . import secrets
    return secrets.get(SECRET, root, {"tracking_keychain_service": KEYCHAIN_SERVICE},
                       account=KEYCHAIN_ACCOUNT, env=env, runner=runner or subprocess.run,
                       platform=platform)

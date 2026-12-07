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

"""The DNS records that decide whether mail from a sending domain lands: SPF, DMARC
and the DKIM key Google Workspace publishes (selector `google`). For `hermitcrm
doctor --online` only (sequences design 6.8).

There is no DNS library among the dependencies, so the records are read with the
`dig` command (`+short +time=2 +tries=1 TXT`), through a runner that tests replace.
No `dig`, or a lookup that fails, gives None: doctor then says it could not look.
A Gmail address (gmail.com, googlemail.com) is Google's own domain, set up by
Google; it is not looked up.
"""

from __future__ import annotations

import re
import subprocess

SKIP = ("gmail.com", "googlemail.com")
# (key, the name looked up for `domain`, what the record starts with)
LOOKUPS = (("spf", "{}", "v=spf1"),
           ("dmarc", "_dmarc.{}", "v=dmarc1"),
           ("dkim_google", "google._domainkey.{}", "v=dkim1"))
_QUOTED = re.compile(r'"((?:[^"\\]|\\.)*)"')


def skipped(domain: str) -> bool:
    """Is this a domain doctor does not look up (Google's own)?"""
    return str(domain or "").strip().lower() in SKIP


def _txt(line: str) -> str:
    """One answer line of `dig +short TXT` as its text: a long record comes as
    several quoted strings, which are one value."""
    parts = _QUOTED.findall(line)
    return "".join(parts) if parts else line.strip()


def lookup(name: str, runner=subprocess.run, timeout: float = 3) -> list[str] | None:
    """The TXT records of `name`; None when dig is missing or the lookup fails."""
    try:
        proc = runner(["dig", "+short", "+time=2", "+tries=1", "TXT", name],
                      capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return [_txt(line) for line in (proc.stdout or "").splitlines()
            if line.strip() and not line.startswith(";")]


def records(domain: str, runner=subprocess.run, timeout: float = 3) -> dict | None:
    """{"spf", "dmarc", "dkim_google"}: each record's text, "" when there is none.
    None when dig is missing or a lookup fails."""
    domain = str(domain or "").strip().lower().rstrip(".")
    found: dict[str, str] = {}
    for key, pattern, start in LOOKUPS:
        answers = lookup(pattern.format(domain), runner, timeout)
        if answers is None:
            return None
        found[key] = next((a for a in answers if a.lower().startswith(start)), "")
    return found


def summary(found: dict | None) -> tuple[str, str]:
    """(ok | warn, one line) for doctor."""
    if found is None:
        return "warn", "could not look up SPF, DKIM and DMARC (is dig installed?)"
    missing = []
    if not found.get("spf"):
        missing.append("no SPF record")
    if not found.get("dkim_google"):
        missing.append("no DKIM record at google._domainkey (Google Workspace signs with it)")
    if not found.get("dmarc"):
        missing.append("no DMARC record")
    if missing:
        return "warn", "; ".join(missing) + ": mail from it is more likely to land in spam"
    return "ok", "SPF, DKIM (google) and DMARC found"

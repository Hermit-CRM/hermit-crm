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

"""dnscheck.py: SPF, DMARC and Google's DKIM record of a sending domain, read with
`dig`. The runner is a fake: no test asks real DNS."""

from __future__ import annotations

import subprocess

from hermitcrm import dnscheck

ANSWERS = {
    "example.com": '"google-site-verification=abc"\n"v=spf1 include:_spf.google.com ~all"\n',
    "_dmarc.example.com": '"v=DMARC1; p=quarantine; rua=mailto:dmarc@example.com"\n',
    "google._domainkey.example.com": '"v=DKIM1; k=rsa; " "p=MIIBIjANBgkq"\n',
}


class FakeDig:
    def __init__(self, answers=None, code=0, error=None):
        self.answers, self.code, self.error = answers or {}, code, error
        self.calls = []

    def __call__(self, args, **kw):
        self.calls.append((list(args), kw))
        if self.error is not None:
            raise self.error
        return subprocess.CompletedProcess(args, self.code, self.answers.get(args[-1], ""), "")


def test_the_three_records_are_read_and_joined():
    dig = FakeDig(ANSWERS)
    found = dnscheck.records("example.com", dig)
    assert found == {"spf": "v=spf1 include:_spf.google.com ~all",
                     "dmarc": "v=DMARC1; p=quarantine; rua=mailto:dmarc@example.com",
                     "dkim_google": "v=DKIM1; k=rsa; p=MIIBIjANBgkq"}
    args, kw = dig.calls[0]
    assert args == ["dig", "+short", "+time=2", "+tries=1", "TXT", "example.com"]
    assert kw["timeout"] == 3 and kw["capture_output"] and kw["text"]
    assert [c[0][-1] for c in dig.calls] == ["example.com", "_dmarc.example.com",
                                             "google._domainkey.example.com"]


def test_a_missing_record_is_empty():
    found = dnscheck.records("example.org", FakeDig({"example.org": '"v=spf1 -all"\n'}))
    assert found == {"spf": "v=spf1 -all", "dmarc": "", "dkim_google": ""}


def test_no_dig_or_a_failed_lookup_is_none():
    assert dnscheck.records("example.com", FakeDig(error=FileNotFoundError("dig"))) is None
    assert dnscheck.records("example.com", FakeDig(code=9)) is None
    timeout = subprocess.TimeoutExpired(["dig"], 3)
    assert dnscheck.records("example.com", FakeDig(error=timeout)) is None


def test_gmail_is_skipped():
    assert dnscheck.skipped("gmail.com") and dnscheck.skipped("GoogleMail.com")
    assert not dnscheck.skipped("example.com")


def test_the_summary_names_what_is_missing():
    status, detail = dnscheck.summary({"spf": "v=spf1 -all", "dmarc": "", "dkim_google": ""})
    assert status == "warn" and "no DMARC record" in detail and "no DKIM record" in detail
    status, detail = dnscheck.summary({"spf": "x", "dmarc": "y", "dkim_google": "z"})
    assert status == "ok" and "SPF, DKIM (google) and DMARC found" == detail
    status, detail = dnscheck.summary(None)
    assert status == "warn" and "dig" in detail

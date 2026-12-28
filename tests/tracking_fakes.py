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

"""What the open-tracking tests share: the tracked trial sequence, a folder with a
sequence mail queued, and guards that record (and refuse) any connection, urlopen
or OS-store lookup. Everything is fictional (example.com)."""

from __future__ import annotations

import socket
import urllib.request

from hermitcrm import enrolments, outreach, secrets, sendqueue, seqrun
from send_fakes import GOOD_PASSWORD, MARA, NOW, make_folder
from sequence_fakes import TRIAL, prepare, write_trial

WHO = "/".join(MARA)
RELAY = "https://t.example.com"
ON = {"tracking_enabled": True, "tracking_understood": True,
      "tracking_hosts": {"mail.example.com": RELAY}}
TRACKED = TRIAL.replace('name = "Trial: email, call, email, task"\n',
                        'name = "Trial: email, call, email, task"\ntrack_opens = true\n', 1)
assert TRACKED != TRIAL


class Guard:
    """Records every network connection, urlopen and OS-store lookup tried (and
    refuses it), so a test can say: none at all."""

    def __init__(self, monkeypatch):
        self.calls: list = []

        def refuse(what):
            def call(*args, **kwargs):
                self.calls.append((what, args[:2]))
                raise OSError(f"a test reached for the network ({what})")
            return call

        monkeypatch.setattr(socket, "create_connection", refuse("create_connection"))
        monkeypatch.setattr(socket.socket, "connect", refuse("socket.connect"))
        monkeypatch.setattr(socket.socket, "connect_ex", refuse("socket.connect_ex"))
        monkeypatch.setattr(urllib.request, "urlopen", refuse("urlopen"))
        monkeypatch.setattr(urllib.request.OpenerDirector, "open", refuse("opener.open"))

        def lookup(service, account, *args, **kwargs):
            self.calls.append(("os-store", (service, account)))
            return ""

        monkeypatch.setattr(secrets, "keychain_lookup", lookup)
        monkeypatch.setattr(secrets, "secret_service_lookup", lookup)


def started(tmp_path, config=None, *, text=TRACKED, country="US", run=True):
    """A folder with the trial sequence enrolled and approved for the demo contact;
    with `run`, step 1 is released and queued. `country` is the company's."""
    root, store, settings = make_folder(tmp_path, config)
    prepare(root, store)
    if country is not None:
        store.update_company(MARA[0], country=country)
    write_trial(root, text)
    [e] = seqrun.enrol(store, seqrun.preview(store, "trial", [WHO], now=NOW), now=NOW)
    e = seqrun.approve(store, e.id, now=NOW)
    if run:
        seqrun.run(root, now=NOW, store=store)
    return root, store, enrolments.get(root, e.id)


def first(root, e):
    return outreach.get_item(root, e.steps[0].item)


def tick(root, store, when, smtp, imap, **kw):
    return sendqueue.due(root, now=when, store=store, smtp_factory=smtp.factory,
                         imap_factory=imap.factory, password=GOOD_PASSWORD, **kw)

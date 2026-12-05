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


"""Format 27 and 28: outreach items may belong to a sequence; interactions may
come from the reply import. Nothing in an existing file changes."""

from datetime import datetime

from hermitcrm import learning, migrations, outreach, sendqueue
from hermitcrm.models import InteractionSource

from send_fakes import MARA, NOW, make_folder, ready_item
from test_send_web import env  # noqa: F401  (the fixture)


def test_27_and_28_exist_and_change_no_file():
    assert migrations.LATEST >= 28              # 29: agents learn the sequence rules
    by = {m.version: m for m in migrations.MIGRATIONS}
    m27, m28 = by[27], by[28]
    assert (m27.version, m27.glob) == (27, "outreach/*.md")
    assert (m28.version, m28.glob) == (28, "companies/*/interactions/*.md")
    meta = {"state": "ready", "kind": "first-touch"}
    assert m27.apply(meta) is meta and m28.apply(meta) is meta


def test_item_without_sequence_keys_keeps_its_bytes():
    item = outreach.Item(id="2026-10-19T0800-email-acme-kim", state="ready", company="acme",
                         contact="kim", created=NOW, body="Hi\n")
    text = outreach.item_text(item)
    for key in ("enrolment:", "step:", "mailbox:"):
        assert key not in text
    assert outreach.item_text(outreach.item_from_text(item.id, text)) == text


def test_sequence_keys_round_trip_after_follows():
    item = outreach.Item(id="x", state="planned", company="acme", contact="kim",
                         enrolment="2026-10-19T0800-trial-acme-kim", step=2, mailbox="a",
                         created=NOW, body="Hi\n")
    text = outreach.item_text(item)
    back = outreach.item_from_text("x", text)
    assert (back.state, back.enrolment, back.step, back.mailbox) == (
        "planned", "2026-10-19T0800-trial-acme-kim", 2, "a")
    assert back.is_open
    assert text.index("follows:") < text.index("enrolment:") < text.index("step:") \
        < text.index("mailbox:") < text.index("approach:")


def test_sequence_stopped_is_the_systems_reason():
    assert outreach.SEQUENCE_STOPPED == "sequence-stopped"
    assert outreach.SEQUENCE_STOPPED in outreach.SKIP_REASONS
    assert outreach.SEQUENCE_STOPPED not in outreach.MANUAL_SKIP_REASONS


def test_reply_import_is_a_source():
    assert InteractionSource("reply-import") is InteractionSource.REPLY_IMPORT


def test_generic_actions_leave_a_planned_item_alone(tmp_path):
    root, store, settings = make_folder(tmp_path)
    ready_item(root, store, state="planned", enrolment="e1", step=2)
    assert sendqueue.schedule_all_ready(store, settings, NOW, dry_run=True).scheduled == []
    store.create_interaction(MARA[0], "email", "out", contact=MARA[1], body="Hello\n",
                             date=datetime(2026, 10, 20, 9, 0))
    assert outreach.items(root)[0].state == "planned"


def reasons(store):
    sel = outreach.select(store, contacts=["/".join(MARA)], today=NOW.date())
    return [(c.who, c.reason) for c in [*sel.picked, *sel.excluded, *sel.stage_left_out]]


def test_a_sequence_stopped_skip_is_no_cooldown(tmp_path):
    root, store, _ = make_folder(tmp_path)
    before = reasons(store)
    ready_item(root, store, state="skipped", skip_reason="sequence-stopped", skipped=NOW,
               enrolment="e1", step=2)
    assert reasons(store) == before                 # the system's skip changes nothing
    ready_item(root, store, item_id="2026-10-15T0800-email-lindenhof-data-mara-keller",
               state="skipped", skip_reason="bad-timing", skipped=NOW)
    assert reasons(store) != before                 # a person's skip starts the cooldown


def test_learning_ignores_a_sequence_stopped_item():
    item = outreach.Item(id="x", state="skipped", skip_reason="sequence-stopped",
                         company="acme", contact="kim", enrolment="e1", step=2)
    assert not learning.reviewed(item)


def test_a_planned_item_shows_on_the_scheduled_tab_and_the_contact_page(env):
    root, store, client, smtp, imap = env
    ready_item(root, store, state="planned", enrolment="e1", step=2)
    page = client.get("/outreach?tab=scheduled")
    assert page.status_code == 200 and "Sequence step 2" in page.text
    assert client.get(f"/companies/{MARA[0]}/contacts/{MARA[1]}").status_code == 200

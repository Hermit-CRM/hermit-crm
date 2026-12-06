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

"""Task 1 of sequences phase 5 (spec 6.8): the mailboxes list in config.toml, one
SendSettings and one app password per mailbox. Nothing here sends mail."""

from __future__ import annotations

import pytest
from send_fakes import FakeImap, FakeSmtp, auth_error, imap_error, make_folder, seed_password

from hermitcrm import adjust, mailboxes, secrets, send, setup
from hermitcrm.send import SendError, settings_from_config
from hermitcrm.store import load_config

BASE = {
    "send_enabled": True, "send_from": "sam@mail.example.com", "owner_name": "Sam Example",
    "owner_email": "sam@example.com",
    "my_addresses": ["sam@example.com", "sam@mail.example.com", "kim@example.com",
                     "lee@example.com", "kim@mail.example.com"],
}


def box(id, frm, **kw):
    return {"id": id, "from": frm, **kw}


def roster(*entries, **cfg):
    config = {**BASE, **cfg, "mailboxes": list(entries)}
    return mailboxes.load(config)


def two():
    return (box("a", "kim@example.com", heir=True), box("b", "lee@example.com"))


def test_no_key_is_one_implicit_default_box():
    base = settings_from_config(BASE)
    r = mailboxes.load(BASE, base)
    assert r.implicit and r.problems == () and r.ids == ("default",)
    only = r.resolve("")
    assert only is r.resolve("default") and only.heir
    assert mailboxes.settings_for(base, only) == base


def test_a_list_parses_with_defaults():
    r = roster(box("a", "Kim@Example.com", heir=True),
               box("b", "lee@example.com", name="Lee", smtp_host="smtp.example.org",
                   pool="warm", daily_cap=5, ramp=[1, 2], paused=True))
    assert r.problems == () and not r.implicit
    a, b = r.get("a"), r.get("b")
    assert a.from_addr == "kim@example.com" and a.smtp_user == "kim@example.com"
    assert a.name == "Sam Example" and a.smtp_host == "smtp.gmail.com"
    assert a.imap_host == "imap.gmail.com" and a.pool == "main" and a.heir
    assert a.daily_cap == 50 and a.ramp == (10, 20, 30, 40) and not a.paused
    assert (b.name, b.smtp_host, b.pool, b.daily_cap, b.ramp, b.paused, b.heir) == \
        ("Lee", "smtp.example.org", "warm", 5, (1, 2), True, False)
    assert [x.id for x in r.pool("main")] == ["a"] and r.ids == ("a", "b")
    s = mailboxes.settings_for(settings_from_config(BASE), b)
    assert (s.from_addr, s.owner_name, s.smtp_host, s.smtp_user, s.daily_cap, s.ramp) == \
        ("lee@example.com", "Lee", "smtp.example.org", "lee@example.com", 5, (1, 2))
    assert (s.mailbox, s.secret, s.fallback_secret) == ("b", "send_password_b", "")
    assert s.domain == "example.com"


@pytest.mark.parametrize("entries, needle", [
    ((box("a", "kim@example.com", heir=True), box("a", "lee@example.com")), "'a'"),
    ((box("a", "kim@example.com", heir=True), box("b", "kim@example.com")), "kim@example.com"),
    ((box("a", "kim@example.com", heir=True),
      box("b", "lee@example.com", smtp_user="kim@example.com")), "smtp_user"),
    ((box("a", "kim@example.com", heir=True), box("Bad-Id", "lee@example.com")), "Bad-Id"),
    ((box("a", "kim@example.com", heir=True), box("default", "lee@example.com")), "default"),
    ((box("a", "kim@example.com", heir=True), box("c", "zed@example.com")), "zed@example.com"),
    ((box("a", "kim@example.com", heir=True), "lee@example.com"), "entry 2"),
    ((box("a", "kim@example.com"), box("b", "lee@example.com")), "heir"),
    ((box("a", "kim@example.com", heir=True), box("b", "lee@example.com", heir=True)), "heir"),
])
def test_duplicates_and_bad_ids_are_problems(entries, needle):
    r = roster(*entries)
    assert len(r.problems) == 1 and needle in r.problems[0], r.problems


def test_the_heir_is_the_marked_box():
    r = roster(box("a", "kim@example.com"), box("b", "lee@example.com", heir=True))
    assert r.heir == "b" and r.resolve("").id == "b" and r.resolve("default").id == "b"
    moved = mailboxes.load({**BASE, "send_from": "kim@example.com",
                            "mailboxes": [box("a", "kim@example.com"),
                                          box("b", "lee@example.com", heir=True)]})
    assert moved.resolve("").id == "b"
    assert r.resolve("a").id == "a" and r.resolve("zz") is None


class _NoStore:
    """A subprocess.run stand-in: the OS store holds nothing."""
    returncode, stdout, stderr = 1, "", ""

    def __call__(self, *args, **kwargs):
        return self


NOSTORE = {"runner": _NoStore(), "platform": "darwin"}


def settings_of(root, id):
    config = load_config(root)
    return mailboxes.settings_for(settings_from_config(config), mailboxes.load(config).get(id))


def test_two_boxes_on_one_domain_get_their_own_password(tmp_path):
    root, _, _ = make_folder(tmp_path, {"mailboxes": list(two()), "my_addresses": BASE["my_addresses"]})
    a, b = settings_of(root, "a"), settings_of(root, "b")
    assert a.smtp_user != b.smtp_user
    asked = []

    def runner(args, **kw):
        asked.append(args)

        class P:
            returncode = 0
            stdout = "kc-" + args[args.index("-a") + 1] + "\n"
        return P()
    got = lambda s, env=None: send.get_password(s, root, env=env or {}, runner=runner,  # noqa: E731
                                                platform="darwin")
    assert got(a) == "kc-kim@example.com" and got(b) == "kc-lee@example.com"
    assert got(b, {"HERMITCRM_SEND_PASSWORD_B": "envb"}) == "envb"
    assert got(a, {"HERMITCRM_SEND_PASSWORD_B": "envb"}) == "kc-kim@example.com"
    secrets.set("send_password_a", "file a", root)
    assert got(a) == "filea" and got(b) == "kc-lee@example.com"


def test_the_heir_reads_send_password_only_on_the_same_account(tmp_path):
    env = {"HERMITCRM_SEND_PASSWORD": "old pw"}
    same = {**BASE, "send_smtp_user": "Kim@Example.com", "send_smtp_host": "SMTP.gmail.com",
            "mailboxes": [box("a", "kim@example.com", heir=True),
                          box("b", "lee@example.com")]}
    base = settings_from_config(same)
    r = mailboxes.load(same, base)
    a = mailboxes.settings_for(base, r.get("a"))
    assert a.fallback_secret == "send_password"
    assert send.get_password(a, None, env=env, **NOSTORE) == "oldpw"
    b = mailboxes.settings_for(base, r.get("b"))
    assert b.fallback_secret == ""
    with pytest.raises(SendError):
        send.get_password(b, None, env=env, **NOSTORE)
    other = {**same, "mailboxes": [box("a", "kim@example.com", heir=True,
                                       smtp_user="shared@example.com"),
                                   box("b", "lee@example.com")]}
    base2 = settings_from_config(other)
    heir = mailboxes.settings_for(base2, mailboxes.load(other, base2).get("a"))
    assert heir.fallback_secret == ""
    with pytest.raises(SendError, match="HERMITCRM_SEND_PASSWORD_A"):
        send.get_password(heir, None, env=env, **NOSTORE)


def test_secret_names_per_box(tmp_path):
    assert mailboxes.secret_name("a") == "send_password_a"
    assert secrets.is_name("send_password_a") and secrets.is_name("send_password")
    assert not secrets.is_name("send_password_A") and not secrets.is_name("send_password_1x")
    assert not secrets.is_name("send_password_" + "a" * 25)
    assert secrets.prefix("send_password_a") == "send" and secrets.prefix("bcc_password") == "bcc"
    secrets.set("send_password_a", "x", tmp_path)
    assert secrets.unset("send_password_a", tmp_path)
    with pytest.raises(ValueError):
        secrets.set("send_password_A", "x", tmp_path)
    (tmp_path / "config.toml").write_text('send_password_a = "x"\n', encoding="utf-8")
    assert setup.config_holds_secret(tmp_path)


def test_a_mailbox_problem_does_not_block_the_config(tmp_path):
    root, _, _ = make_folder(tmp_path)
    setup.set_config_values(root / "config.toml", {"mailboxes": [
        box("a", "kim@example.com"), box("b", "lee@example.com")]})
    problems = adjust.validate_config(root)
    assert any(p.startswith("config.toml: mailboxes: ") and "heir" in p for p in problems)
    assert not [p for p in problems if adjust.UNKNOWN_KEY in p]
    assert not adjust.blocking(problems)
    assert adjust.blocking(["config.toml: outcomes: must be a list"])
    assert "mailboxes" in adjust.HINT_KEYS and "mailboxes" not in adjust.AGENT_CONFIG_KEYS


def test_the_password_override_is_refused_with_a_roster(tmp_path):
    root, store, settings = make_folder(tmp_path, {"mailboxes": list(two()), "my_addresses": BASE["my_addresses"]})
    with pytest.raises(SendError, match="mailboxes"):
        send.send_test(root, load_config(root), password="x", smtp_factory=FakeSmtp().factory)
    with pytest.raises(SendError, match="mailboxes"):
        send.login_check(root, load_config(root), password="x")
    with pytest.raises(SendError, match="mailboxes"):
        send.send_now(store, "nope", settings=settings, password="x")
    # without the key the override still works
    root2, _, _ = make_folder(tmp_path, name="plain")
    smtp, imap = FakeSmtp(), FakeImap()
    rows = send.login_check(root2, load_config(root2), smtp_factory=smtp.factory,
                            imap_factory=imap.factory, password="pw")
    assert rows[0][1] == "ok" and smtp.logins[0][3] == "pw"


def test_fakes_fail_one_user_only():
    smtp, imap = FakeSmtp(login_errors={"lee@example.com": auth_error()}), \
        FakeImap(login_errors={"lee@example.com": imap_error()})
    ok = smtp.factory("h", 587)
    ok.login("kim@example.com", "pw")
    with pytest.raises(Exception):
        smtp.factory("h", 587).login("lee@example.com", "pw")
    imap.factory("h").login("kim@example.com", "pw")
    with pytest.raises(Exception):
        imap.factory("h").login("lee@example.com", "pw")


def test_a_malformed_list_is_a_problem_not_a_crash(tmp_path):
    root, _, _ = make_folder(tmp_path)
    for bad in ('my_addresses = 5\n', 'my_addresses = [5]\n'):
        (root / "config.toml").write_text(bad + 'mailboxes = [{id = "a", from = "kim@example.com", heir = true}]\n',
                                          encoding="utf-8")
        problems = adjust.validate_config(root)
        assert any(p.startswith(adjust.MAILBOX_PROBLEM) for p in problems), problems
        assert not adjust.blocking(problems)


def test_an_unknown_key_in_an_entry_is_a_problem():
    r = roster(box("a", "kim@example.com", heir=True, smtp_usr="x@example.com"))
    assert len(r.problems) == 1 and "smtp_usr" in r.problems[0] and "'a'" in r.problems[0]


def test_doctor_online_with_a_list_does_not_pass_a_password(tmp_path):
    from hermitcrm import doctor
    root, _, _ = make_folder(tmp_path, {"mailboxes": [box("a", "sam@mail.example.com",
                                                          heir=True)]})
    seed_password(root, "a")
    secrets.set("send_password", "pw", root)
    rows = []
    doctor.sending_checks(lambda *a: rows.append(a), root, load_config(root), {}, online=True,
                          env={}, runner=_NoStore(), platform="darwin",
                          send_smtp=FakeSmtp().factory, send_imap=FakeImap().factory)
    assert any(r[0] == "smtp login a" and "ok" in str(r[1]).lower() for r in rows), rows


def test_needs_pin_is_false_for_mail_that_pinning_would_leave(tmp_path):
    """An unpinned mail whose box is gone stays unpinned (it is held): needs_pin must
    not say yes for it, or every tick takes the send lock and opens the store for
    nothing. It mirrors pin_unpinned, the reply to their reply included."""
    from datetime import datetime

    from send_fakes import ready_item

    from hermitcrm import outreach
    when = datetime(2026, 10, 15, 9, 0)
    root, store, _ = make_folder(tmp_path, {"my_addresses": BASE["my_addresses"],
                                            "mailboxes": list(two())})
    roster_ = mailboxes.load(load_config(root))
    assert not mailboxes.needs_pin(root, roster_)
    it = store.create_interaction("lindenhof-data", "email", "out", "Hello",
                                  contact="mara-keller", date=when, source="outreach",
                                  body="Hi\n")
    outreach.write_item(root, outreach.Item(
        id="s-1", state="sent", channel="email", company="lindenhof-data",
        contact="mara-keller", subject="Hello", body="Hi\n", mailbox="gone", sent=when,
        sent_with=it.id, created=when))
    ready_item(root, store, item_id="f-1", follows=it.id)          # follows a gone box
    ready_item(root, store, item_id="r-1", kind="reply-to-interest", reply_to="x-1")
    store.load()
    assert mailboxes.pin_unpinned(store, roster_, mailboxes.sent_map(store), when) == []
    assert not mailboxes.needs_pin(root, roster_)
    ready_item(root, store, item_id="n-1", company="bluefin-analytics",
               contact="joris-veldkamp")                            # the heir's: pinned
    assert mailboxes.needs_pin(root, roster_)
    assert mailboxes.needs_pin(root)                                # the roster read here
    store.load()
    assert mailboxes.pin_unpinned(store, roster_, mailboxes.sent_map(store), when) == ["n-1"]
    assert not mailboxes.needs_pin(root, roster_)

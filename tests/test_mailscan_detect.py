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


"""The one auto-reply detector, shared by the mailbox scan and the send-time
guard, and what an out-of-office mail says about the return date (sequences
phase 2, task 1)."""
from datetime import date
from email import message_from_bytes, policy

import pytest

from hermitcrm import mailscan

TODAY = date(2026, 12, 7)


def mail(subject="Intro", **headers):
    lines = ["From: Mara Keller <mara@lindenhof-data.example.com>", f"Subject: {subject}"]
    lines += [f"{k.replace('_', '-')}: {v}" for k, v in headers.items()]
    return message_from_bytes(("\r\n".join(lines) + "\r\n\r\nHello\r\n").encode("utf-8"),
                              policy=policy.default)


def test_x_headers_and_precedence_auto_reply_count():
    assert mailscan.is_auto_reply(mail(X_Autoreply="yes"))
    assert mailscan.is_auto_reply(mail(X_Autorespond="vacation"))
    assert mailscan.is_auto_reply(mail(Precedence="auto_reply"))
    assert not mailscan.is_auto_reply(mail(Precedence="bulk"))
    assert not mailscan.is_auto_reply(mail())


def test_auto_replied_counts_but_auto_generated_alone_does_not():
    assert mailscan.is_auto_reply(mail(Auto_Submitted="auto-replied"))
    assert mailscan.is_auto_reply(mail(Auto_Submitted="auto-replied (vacation)"))
    assert not mailscan.is_auto_reply(mail("Ticket 4411 updated", Auto_Submitted="auto-generated"))
    assert mailscan.is_auto_reply(mail("Automatic reply: Intro", Auto_Submitted="auto-generated"))
    assert not mailscan.is_auto_reply(mail(Auto_Submitted="no"))


@pytest.mark.parametrize("subject", [
    "Out of Office: Intro", "Out of the office", "Automatic reply: Intro", "Auto-Reply: x",
    "Autoreply: x", "Abwesenheitsnotiz: x", "Abwesend", "Automatische Antwort: x",
    "Afwezigheidsbericht: x", "Afwezig: x", "Automatisch antwoord: x",
    "Réponse automatique : x", "Reponse automatique: x", "Absence du bureau", "Absent: x",
    # what Exchange writes in other EU languages (review of PR 310)
    "Respuesta automática: A question", "Risposta automatica: A question",
    "Automatiskt svar: A question", "Automatisk svar: A question",
    "Resposta automática: A question", "Odpowiedź automatyczna: A question",
    "Automaattinen vastaus: A question", "Automatická odpověď: A question"])
def test_out_of_office_subjects_in_four_languages(subject):
    assert mailscan.is_auto_reply(mail(subject))


@pytest.mark.parametrize("subject", [
    "RE: Automatic reply: Intro", "Re: Out of Office: Intro",
    "AW: Automatische Antwort: Intro", "Antw: Automatisch antwoord: x",
    "TR: Réponse automatique : x", "Re[2]: Out of office: x", "SV: Autoreply: x",
    "Re: out of office tomorrow? Let's talk", "Out of office tomorrow? Let's talk",
    "Absentee figures for Q3", "Re: Intro"])
def test_a_reply_in_an_out_of_office_thread_is_a_person(subject):
    assert not mailscan.is_auto_reply(mail(subject))


def test_a_reply_prefix_overrules_only_the_subject_phrases():
    # A real auto-reply header is an auto-reply whatever the subject says (call 31):
    # an auto-responder may answer "Re: <our subject>".
    assert mailscan.is_auto_reply(mail("Re: Intro", X_Autoreply="yes"))
    assert mailscan.is_auto_reply(mail("Re: A question", Auto_Submitted="auto-replied"))
    assert not mailscan.is_auto_reply(mail("Re: Out of office"))
    assert not mailscan.is_auto_reply(mail("Re: A question", Auto_Submitted="auto-generated"))


def test_a_calendar_acceptance_is_never_an_auto_reply():
    raw = ("From: mara@lindenhof-data.example.com\r\nSubject: Accepted: Call with Sam\r\n"
           "Auto-Submitted: auto-generated\r\nMIME-Version: 1.0\r\n"
           'Content-Type: multipart/alternative; boundary="b"\r\n\r\n'
           "--b\r\nContent-Type: text/plain\r\n\r\nAccepted\r\n"
           "--b\r\nContent-Type: text/calendar; method=REPLY; charset=utf-8\r\n\r\n"
           "BEGIN:VCALENDAR\r\nMETHOD:REPLY\r\nEND:VCALENDAR\r\n--b--\r\n").encode()
    assert not mailscan.is_auto_reply(message_from_bytes(raw, policy=policy.default))
    headers_only = mail("Accepted: Call with Sam", Auto_Submitted="auto-replied",
                        Content_Type="text/calendar; method=REPLY")
    assert not mailscan.is_auto_reply(headers_only)


def test_a_read_receipt_is_not_a_delivery_report():
    receipt = mail("Read: A question",
                   Content_Type='multipart/report; report-type=disposition-notification; boundary=x')
    assert not mailscan.is_delivery_report(receipt)
    assert mailscan.is_report(receipt)


def test_a_delivery_report():
    assert mailscan.is_delivery_report(
        mail(Content_Type="multipart/report; report-type=delivery-status; boundary=x"))
    bounce = message_from_bytes(b"From: Mail Delivery Subsystem <mailer-daemon@example.org>\r\n"
                                b"Subject: Undelivered\r\n\r\nx\r\n", policy=policy.default)
    assert mailscan.is_delivery_report(bounce)
    post = message_from_bytes(b"From: postmaster@example.org\r\nSubject: x\r\n\r\nx\r\n",
                              policy=policy.default)
    assert mailscan.is_delivery_report(post)
    assert not mailscan.is_delivery_report(mail("Re: Intro"))


def test_referenced_ids_reads_folded_references():
    raw = (b"From: a@example.org\r\nSubject: Re: x\r\n"
           b"References: <a@x.example>\r\n <B@x.example>\r\n\t<c@x.example>\r\n"
           b"In-Reply-To: <d@x.example>\r\n\r\nx\r\n")
    msg = message_from_bytes(raw, policy=policy.default)
    assert mailscan.referenced_ids(msg) == {"<a@x.example>", "<b@x.example>",
                                            "<c@x.example>", "<d@x.example>"}
    assert mailscan.referenced_ids(mail()) == set()


@pytest.mark.parametrize("text, expected", [
    ("I am out of the office until 14 December.", date(2026, 12, 14)),
    ("Ich bin bis zum 14.12.2026 nicht im Büro.", date(2026, 12, 14)),
    ("Ik ben terug op maandag 14 december.", date(2026, 12, 14)),
    ("Je serai de retour le 4 janvier.", date(2027, 1, 4)),
    ("Back 2026-12-21, best regards", date(2026, 12, 21)),
    ("Out from 1 December to 18 December", date(2026, 12, 18)),
    ("Away until December 15, 2026.", date(2026, 12, 15)),
    ("Bis 16.12. erreichbar ab dann", date(2026, 12, 16)),
    ("Back on 15/12/2026", date(2026, 12, 15)),
    ("Ich bin ab dem 3. März wieder da", None),          # more than 60 days ahead
    ("I am away", None),
    ("I was out on 1 December", None),                   # only a past date
    ("Retour le 15 février 2027", None),                 # beyond 60 days
])
def test_return_date_reads_the_latest_date_ahead(text, expected):
    assert mailscan.return_date(text, TODAY) == expected


@pytest.mark.parametrize("text, left", [
    ("I am no longer with Lindenhof Data.", True),
    ("Mara has left the company.", True),
    ("Frau Keller ist nicht mehr bei uns tätig.", True),
    ("Mara is niet meer werkzaam bij Lindenhof.", True),
    ("Mara ne fait plus partie de l'entreprise.", True),
    ("I am on leave until Monday.", False),
    ("Je ne travaille plus le vendredi.", False),
    ("I am no longer at the office this week.", False),
    ("I'm no longer working on Project X; ask Jonas.", False),
    ("Mara no longer works for Lindenhof Data.", True),
    ("Mara ne travaille plus chez Lindenhof Data.", True),
])
def test_has_left(text, left):
    assert mailscan.has_left(text) is left

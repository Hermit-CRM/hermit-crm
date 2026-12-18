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

"""A Gmail-shaped SMTP server and IMAP server on 127.0.0.1, for the wire-level run of
`hermitcrm send due` (tests/test_send_wire.py). Real sockets and real TLS, so the app's
own smtplib and imaplib calls are what is tested; loopback only, nothing leaves the
machine. Both servers share one `MailWorld`: what the SMTP server accepts from a login
lands in that login's Sent Mail and All Mail, as Gmail does with mail sent over SMTP.

Only what the app sends is implemented (read `send.Mailbox`, `mailscan` and
`send.connect`); anything else is answered BAD (IMAP) or 502 (SMTP) and recorded in
`world.unknown`, which the tests assert is empty, so a gap here is never silent."""

from __future__ import annotations

import base64
import re
import socket
import ssl
import subprocess
import threading
from dataclasses import dataclass
from datetime import date, datetime
from email import message_from_bytes, policy
from email.utils import parsedate_to_datetime
from pathlib import Path

INBOX = "INBOX"
SENT = "[Gmail]/Sent Mail"
ALL = "[Gmail]/All Mail"
FOLDERS = ((INBOX, ""), (SENT, "\\Sent"), (ALL, "\\All"))
HEADER_MODES = ("find", "nothing", "refuse")
THREAD_HEADERS = ("in-reply-to", "references")
BAD_LOGIN_SMTP = ("535 5.7.8 Username and Password not accepted. For more information, "
                  "go to https://support.example.com/mail/BadCredentials")
BAD_LOGIN_IMAP = "NO [AUTHENTICATIONFAILED] Invalid credentials (Failure)"
REFUSED_SEARCH = "NO [CANNOT] Unsupported search criterion"


def make_cert(directory: Path | str) -> tuple[Path, Path]:
    """A self-signed certificate for localhost and 127.0.0.1, valid for a day.
    Returns (cert, key). The client trusts it through SSL_CERT_FILE, so the app's
    own verifying context (`ssl.create_default_context()`) checks it for real."""
    directory = Path(directory)
    cert, key = directory / "wire-cert.pem", directory / "wire-key.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                    "-keyout", str(key), "-out", str(cert), "-days", "1",
                    "-subj", "/CN=localhost",
                    "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1"],
                   check=True, capture_output=True)
    return cert, key


@dataclass
class Msg:
    uid: int
    raw: bytes
    date: date

    @property
    def headers(self):
        return message_from_bytes(self.head, policy=policy.default)

    @property
    def head(self) -> bytes:
        top, sep, _ = self.raw.partition(b"\r\n\r\n")
        return top + sep if sep else self.raw


def _day_of(raw: bytes) -> date:
    """The day a message is filed under (IMAP SINCE uses it): its Date header, which
    the app writes from its own (faked) clock."""
    value = message_from_bytes(raw, policy=policy.compat32).get("Date")
    try:
        return parsedate_to_datetime(str(value)).date()
    except (TypeError, ValueError):
        raise ValueError(f"a stored message needs a Date header: {raw[:200]!r}") from None


class MailWorld:
    """The state both servers share; one lock. Logins have separate SMTP and IMAP
    password tables (Google checks the same app password on both; a test can break
    one side only)."""

    def __init__(self, header_mode: str = "find"):
        if header_mode not in HEADER_MODES:
            raise ValueError(header_mode)
        self.lock = threading.Lock()
        self.header_mode = header_mode
        self.smtp_users: dict[str, str] = {}
        self.imap_users: dict[str, str] = {}
        self.boxes: dict[str, dict[str, list[Msg]]] = {}
        self.uidvalidity = 1
        self._next_uid: dict[tuple[str, str], int] = {}
        # Logs, for the asserts.
        self.smtp_logins: list[tuple[str, bool]] = []
        self.sent: list[tuple[str, str, list[str], bytes]] = []   # login, MAIL FROM, RCPTs, raw
        self.imap_logins: list[tuple[str, bool]] = []
        self.searches: list[str] = []          # "<login> <folder>: <SEARCH line>"
        self.commands: list[tuple[str, str]] = []  # (login, IMAP command line without tag)
        self.unknown: list[str] = []           # commands neither server implements
        self.errors: list[str] = []            # exceptions inside a server thread

    # -- users and mail

    def add_user(self, login: str, password: str) -> None:
        with self.lock:
            self.smtp_users[login] = password
            self.imap_users[login] = password
            self.boxes.setdefault(login, {name: [] for name, _ in FOLDERS})

    def _put(self, login: str, folder: str, raw: bytes, day: date) -> None:
        key = (login, folder)
        uid = self._next_uid.get(key, 1)
        self._next_uid[key] = uid + 1
        self.boxes[login][folder].append(Msg(uid, raw, day))

    def deliver_to(self, login: str, raw: bytes, day: date | None = None) -> None:
        """Incoming mail: into the login's INBOX and All Mail."""
        day = day or _day_of(raw)
        with self.lock:
            self._put(login, INBOX, raw, day)
            self._put(login, ALL, raw, day)

    def record_sent(self, login: str, mail_from: str, rcpts: list[str], raw: bytes) -> None:
        """Mail accepted over SMTP from `login`: its Sent Mail and All Mail."""
        day = _day_of(raw)
        with self.lock:
            self.sent.append((login, mail_from, list(rcpts), raw))
            self._put(login, SENT, raw, day)
            self._put(login, ALL, raw, day)

    def folder(self, login: str, name: str) -> list[Msg]:
        with self.lock:
            return list(self.boxes.get(login, {}).get(name, []))

    def sent_by(self, login: str) -> list:
        """The parsed mails `login` sent over SMTP, in order."""
        with self.lock:
            return [message_from_bytes(raw, policy=policy.default)
                    for who, _, _, raw in self.sent if who == login]


# ------------------------------------------------------------------ servers


class _Server:
    """A threaded TCP server on 127.0.0.1, port 0: one thread per connection."""

    implicit_tls = False

    def __init__(self, world: MailWorld, cert: Path | str, key: Path | str):
        self.world = world
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(str(cert), str(key))
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(16)
        self.port = self.listener.getsockname()[1]
        self.connections = 0
        self._thread = threading.Thread(target=self._accept, daemon=True)
        self._thread.start()

    def _accept(self) -> None:
        while True:
            try:
                conn, _ = self.listener.accept()
            except OSError:
                return
            self.connections += 1
            threading.Thread(target=self._run, args=(conn,), daemon=True).start()

    def _run(self, conn: socket.socket) -> None:
        conn.settimeout(30)
        try:
            if self.implicit_tls:
                conn = self.context.wrap_socket(conn, server_side=True)
            self.serve(conn)
        except (ConnectionError, ssl.SSLEOFError, socket.timeout, BrokenPipeError):
            pass                                  # the client went away
        except Exception as exc:                  # a bug here must fail the test, not hide
            with self.world.lock:
                self.world.errors.append(f"{type(self).__name__}: {type(exc).__name__}: {exc}")
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def serve(self, conn) -> None:            # pragma: no cover - overridden
        raise NotImplementedError

    def close(self) -> None:
        # On Linux close() alone does not wake a thread blocked in accept(); shutdown
        # does, so the accept thread ends and the socket is let go now, not at exit.
        try:
            self.listener.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.listener.close()
        except OSError:
            pass


class SmtpServer(_Server):
    """ESMTP as Gmail's port 587 shows it: STARTTLS first, then AUTH PLAIN (the
    payload inline or on the next line); MAIL, RCPT, DATA, RSET, NOOP, QUIT."""

    def serve(self, conn) -> None:
        world = self.world
        f = conn.makefile("rwb")
        tls, user = False, ""
        mail_from, rcpts = "", []

        def say(*lines: str) -> None:
            f.write(b"".join(line.encode() + b"\r\n" for line in lines))
            f.flush()

        say("220 localhost ESMTP wire-test ready")
        while True:
            raw = f.readline()
            if not raw:
                return
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            verb, _, rest = line.partition(" ")
            verb = verb.upper()
            if verb in ("EHLO", "HELO"):
                if verb == "HELO":
                    say("250 localhost")
                elif tls:
                    say("250-localhost at your service", "250-8BITMIME", "250 AUTH PLAIN LOGIN")
                else:
                    say("250-localhost at your service", "250-8BITMIME", "250 STARTTLS")
            elif verb == "STARTTLS" and not tls:
                say("220 2.0.0 Ready to start TLS")
                conn = self.context.wrap_socket(conn, server_side=True)
                f, tls, user = conn.makefile("rwb"), True, ""
            elif verb == "AUTH":
                mech, _, payload = rest.partition(" ")
                if not tls:
                    say("530 5.7.0 Must issue a STARTTLS command first")
                    continue
                if mech.upper() != "PLAIN":
                    with world.lock:
                        world.unknown.append(f"SMTP {line.split(' ')[0]} {mech}")
                    say("504 5.7.4 Unrecognized authentication type")
                    continue
                if not payload.strip():
                    say("334 ")
                    payload = f.readline().decode("ascii", "replace").strip()
                try:
                    _, login, password = base64.b64decode(payload).decode("utf-8").split("\0")
                except ValueError:
                    say("501 5.5.2 Cannot decode response")
                    continue
                with world.lock:
                    ok = world.smtp_users.get(login) == password
                    world.smtp_logins.append((login, ok))
                if ok:
                    user = login
                    say("235 2.7.0 Accepted")
                else:
                    say(BAD_LOGIN_SMTP)
            elif verb == "MAIL":
                if not user:
                    say("530 5.7.0 Authentication Required")
                    continue
                found = re.search(r"<([^>]*)>", rest)
                mail_from, rcpts = (found.group(1) if found else ""), []
                say("250 2.1.0 OK")
            elif verb == "RCPT":
                if not user or not mail_from:
                    say("503 5.5.1 MAIL first")
                    continue
                found = re.search(r"<([^>]*)>", rest)
                rcpts.append(found.group(1) if found else "")
                say("250 2.1.5 OK")
            elif verb == "DATA":
                if not rcpts:
                    say("503 5.5.1 RCPT first")
                    continue
                say("354 Go ahead")
                body = []
                while True:
                    chunk = f.readline()
                    if not chunk:
                        return
                    if chunk in (b".\r\n", b".\n"):
                        break
                    body.append(chunk[1:] if chunk.startswith(b".") else chunk)
                world.record_sent(user, mail_from, rcpts, b"".join(body))
                mail_from, rcpts = "", []
                say("250 2.0.0 OK queued")
            elif verb == "RSET":
                mail_from, rcpts = "", []
                say("250 2.0.0 OK")
            elif verb == "NOOP":
                say("250 2.0.0 OK")
            elif verb == "QUIT":
                say("221 2.0.0 closing connection")
                return
            else:
                with world.lock:
                    world.unknown.append(f"SMTP {line}")
                say("502 5.5.1 Unrecognized command")


_TOKEN = re.compile(rb'"((?:[^"\\]|\\.)*)"|(\([^)]*\))|(\S+)')
_MONTHS = {m: n for n, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def _tokens(text: bytes) -> list[str]:
    out = []
    for quoted, paren, atom in _TOKEN.findall(text):
        if paren:
            out.append(paren.decode("utf-8", "replace"))
        elif atom:
            out.append(atom.decode("utf-8", "replace"))
        else:                                   # a quoted string, maybe empty ("")
            out.append(re.sub(rb"\\(.)", rb"\1", quoted).decode("utf-8", "replace"))
    return out


def _imap_day(text: str) -> date:
    d, m, y = text.split("-")
    return date(int(y), _MONTHS[m.lower()], int(d))


def _numbers(spec: str, highest: int) -> set[int]:
    """An IMAP set ("3", "1,4", "2:5", "7:*") against the highest number. "n:*" past
    the end still names the highest (RFC 3501: a range is the same both ways)."""
    out: set[int] = set()
    if highest == 0:
        return out
    for part in spec.split(","):
        low, sep, high = part.partition(":")
        a = highest if low == "*" else int(low)
        b = (highest if high == "*" else int(high)) if sep else a
        out.update(range(min(a, b), max(a, b) + 1))
    return out


class _Refused(Exception):
    """The server will not do this search (header_mode "refuse")."""


class _Unknown(Exception):
    """A command or criterion the server does not implement."""


class ImapServer(_Server):
    """IMAP4rev1 with implicit TLS, as on port 993. LOGIN, LIST, SELECT/EXAMINE,
    SEARCH and UID SEARCH (ALL, UID set, SINCE, FROM, HEADER), FETCH and UID FETCH of
    BODY.PEEK[HEADER] and BODY.PEEK[], NOOP, CLOSE, LOGOUT."""

    implicit_tls = True

    def serve(self, conn) -> None:
        world = self.world
        f = conn.makefile("rwb")
        login, folder = "", None

        def say(data: bytes | str) -> None:
            f.write(data if isinstance(data, bytes) else data.encode() + b"\r\n")
            f.flush()

        say("* OK [CAPABILITY IMAP4rev1 AUTH=PLAIN] wire-test IMAP ready")
        while True:
            raw = f.readline()
            if not raw:
                return
            line = raw.rstrip(b"\r\n")
            tag, _, rest = line.partition(b" ")
            tag_s = tag.decode("ascii", "replace")
            words = _tokens(rest)
            if not words:
                say(f"{tag_s} BAD empty command")
                continue
            command = words[0].upper()
            uid = command == "UID" and len(words) > 1
            if uid:
                command, args = "UID " + words[1].upper(), words[2:]
            else:
                args = words[1:]
            shown = rest.decode("utf-8", "replace")
            if command == "LOGIN":
                shown = f"LOGIN {args[0] if args else ''} <password>"
            with world.lock:
                world.commands.append((login, shown))
            try:
                if command == "CAPABILITY":
                    say("* CAPABILITY IMAP4rev1 AUTH=PLAIN")
                    say(f"{tag_s} OK CAPABILITY completed")
                elif command == "NOOP":
                    say(f"{tag_s} OK NOOP completed")
                elif command == "LOGOUT":
                    say("* BYE wire-test IMAP signing off")
                    say(f"{tag_s} OK LOGOUT completed")
                    return
                elif command == "LOGIN":
                    user, password = (args + ["", ""])[:2]
                    with world.lock:
                        ok = world.imap_users.get(user) == password
                        world.imap_logins.append((user, ok))
                    if ok:
                        login = user
                        say(f"{tag_s} OK {user} authenticated (Success)")
                    else:
                        say(f"{tag_s} {BAD_LOGIN_IMAP}")
                elif not login:
                    say(f"{tag_s} BAD not logged in")
                elif command == "LIST":
                    for name, flag in FOLDERS:
                        flags = " ".join(x for x in (flag, "\\HasNoChildren") if x)
                        say(f'* LIST ({flags}) "/" "{name}"')
                    say(f"{tag_s} OK LIST completed (Success)")
                elif command in ("SELECT", "EXAMINE"):
                    name = args[0] if args else ""
                    if name not in world.boxes[login]:
                        say(f"{tag_s} NO [NONEXISTENT] Unknown Mailbox: {name}")
                        continue
                    folder = name
                    msgs = world.folder(login, name)
                    nxt = (msgs[-1].uid + 1) if msgs else 1
                    say("* FLAGS (\\Answered \\Flagged \\Draft \\Deleted \\Seen)")
                    say("* OK [PERMANENTFLAGS ()] Flags permitted.")
                    say(f"* OK [UIDVALIDITY {world.uidvalidity}] UIDs valid.")
                    say(f"* {len(msgs)} EXISTS")
                    say("* 0 RECENT")
                    say(f"* OK [UIDNEXT {nxt}] Predicted next UID.")
                    mode = "READ-ONLY" if command == "EXAMINE" else "READ-WRITE"
                    say(f"{tag_s} OK [{mode}] {name} selected. (Success)")
                elif command == "CLOSE":
                    folder = None
                    say(f"{tag_s} OK CLOSE completed")
                elif folder is None:
                    say(f"{tag_s} BAD no folder selected")
                elif command in ("SEARCH", "UID SEARCH"):
                    with world.lock:
                        world.searches.append(f"{login} {folder}: {shown}")
                    try:
                        found = self._search(login, folder, args, by_uid=uid)
                    except _Refused:
                        say(f"{tag_s} {REFUSED_SEARCH}")
                        continue
                    say("* SEARCH" + "".join(f" {n}" for n in found))
                    say(f"{tag_s} OK SEARCH completed (Success)")
                elif command in ("FETCH", "UID FETCH"):
                    self._fetch(say, login, folder, args, by_uid=uid)
                    say(f"{tag_s} OK Success")
                else:
                    raise _Unknown(shown)
            except _Unknown as exc:
                with world.lock:
                    world.unknown.append(f"IMAP {exc}")
                say(f"{tag_s} BAD Could not parse command")

    def _search(self, login: str, folder: str, args: list[str], *, by_uid: bool) -> list[int]:
        msgs = self.world.folder(login, folder)
        keep = list(enumerate(msgs, 1))           # (sequence number, message)
        i = 0
        while i < len(args):
            key = args[i].upper()
            if key == "ALL":
                i += 1
            elif key == "UID":
                wanted = _numbers(args[i + 1], msgs[-1].uid if msgs else 0)
                keep = [(n, m) for n, m in keep if m.uid in wanted]
                i += 2
            elif key == "SINCE":
                day = _imap_day(args[i + 1])
                keep = [(n, m) for n, m in keep if m.date >= day]
                i += 2
            elif key == "FROM":
                needle = args[i + 1].lower()
                keep = [(n, m) for n, m in keep
                        if needle in str(m.headers.get("From", "")).lower()]
                i += 2
            elif key == "HEADER":
                name, needle = args[i + 1], args[i + 2]
                if name.lower() in THREAD_HEADERS and self.world.header_mode == "refuse":
                    raise _Refused()
                if name.lower() in THREAD_HEADERS and self.world.header_mode == "nothing":
                    keep = []
                else:
                    keep = [(n, m) for n, m in keep
                            if needle in " ".join(str(v) for v in
                                                  m.headers.get_all(name) or [])]
                i += 3
            else:
                raise _Unknown("SEARCH " + " ".join(args))
        return [m.uid if by_uid else n for n, m in keep]

    def _fetch(self, say, login: str, folder: str, args: list[str], *, by_uid: bool) -> None:
        if len(args) != 2:
            raise _Unknown("FETCH " + " ".join(args))
        spec, items = args[0], args[1].upper()
        if items == "(BODY.PEEK[HEADER])":
            part, kind = "head", "BODY[HEADER]"
        elif items == "(BODY.PEEK[])":
            part, kind = "raw", "BODY[]"
        else:
            raise _Unknown("FETCH " + " ".join(args))
        msgs = self.world.folder(login, folder)
        if by_uid:
            wanted = _numbers(spec, msgs[-1].uid if msgs else 0)
            chosen = [(n, m) for n, m in enumerate(msgs, 1) if m.uid in wanted]
        else:
            wanted = _numbers(spec, len(msgs))
            chosen = [(n, m) for n, m in enumerate(msgs, 1) if n in wanted]
        for n, m in chosen:
            data = m.head if part == "head" else m.raw
            say(f"* {n} FETCH (UID {m.uid} {kind} {{{len(data)}}}".encode() + b"\r\n"
                + data + b")\r\n")


def reply_mail(sender: str, to: str, subject: str, in_reply_to: str, when: datetime,
               body: str = "Thanks, let us talk next week.\n",
               message_id: str = "<colleague-reply-1@co.example.org>") -> bytes:
    """A person's reply in a thread (CRLF line ends, as mail on the wire has)."""
    from email.utils import format_datetime
    lines = [f"From: {sender}", f"To: {to}", f"Subject: {subject}",
             f"Message-ID: {message_id}", f"In-Reply-To: {in_reply_to}",
             f"References: {in_reply_to}", f"Date: {format_datetime(when.astimezone())}",
             "MIME-Version: 1.0", "Content-Type: text/plain; charset=utf-8", ""]
    return ("\r\n".join(lines) + "\r\n" + body.replace("\n", "\r\n")).encode()

"""The bills that come by e-mail: Atalaya looks in a mailbox a few times a day and keeps the new ones.

The suppliers' web pages keep robots out (a captcha at Aigües de Barcelona, bot walls at Endesa and
Energía XXI), and Atalaya does not try to pass for a person. They all write when there is a new bill,
though: with the PDF, or with its figures in the message. So the owner keeps those messages in a
mailbox or a folder of it (a filter in Gmail, a forward from the other person of the house), and this
reads them: over IMAP with TLS, opened read-only, so nothing is marked, moved or deleted.

In the inbox only messages from the suppliers (SENDERS) are opened; in a folder made for the bills,
all of them. The assistant's model reads the PDFs and the words (bill_reader.py); no link is ever
followed. A bill whose figures do not agree with each other waits for the owner (Bills.receive); each
one kept says it came by e-mail, as a sender can be forged. State: data/bills/mail.json, how far it read.
"""

from __future__ import annotations

import asyncio
import contextlib
import email
import email.policy
import email.utils
import html
import imaplib
import json
import logging
import os
import re
import time
from collections.abc import Awaitable, Callable
from datetime import date, timedelta
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from .bills import FILE_TYPES, MAX_FILE, Bills

log = logging.getLogger("atalaya")

SENDERS = re.compile(
    r"@(?:[\w-]+\.)*(?:endesa\w*|energiaxxi|enel|aiguesdebarcelona|agbar|iberdrola\w*|curenergia|naturgy\w*|repsol\w*|"
    r"totalenergies|holaluz|octopusenergy|canaldeisabelsegunda)\.(?:com|es|cat|eu)$",
    re.IGNORECASE,
)
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
FIRST_DAYS = 400  # the first look goes back a year: every bill still in the mailbox teaches something
PER_ROUND = 25
MAX_TRIES = 4  # looks at a message the model fails on before it is left behind
MAX_MESSAGE = 20 * 1024 * 1024
TIMEOUT = 60


def words(message: EmailMessage) -> str:
    """The message's text, from its plain part or its HTML without tags."""
    part = message.get_body(preferencelist=("html", "plain"))
    if part is None:
        return ""
    try:
        text = part.get_content()
    except (LookupError, ValueError):
        return ""
    if part.get_content_type() == "text/html":
        text = re.sub(r"(?is)<(script|style|head)\b.*?</\1>", " ", text)
        text = re.sub(r"(?i)<(br|/p|/div|/tr|/h\d|/li)\b[^>]*>", "\n", text)
        text = html.unescape(re.sub(r"(?s)<[^>]+>", " ", text))
    lines = (re.sub(r"[\s\u200b\u200c\u00a0]+", " ", line).strip() for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def documents(message: EmailMessage) -> list[tuple[bytes, str]]:
    """The PDFs attached; a PDF sent as «application/octet-stream» counts by its name and first bytes."""
    found = []
    for part in message.walk():
        if part.is_multipart():
            continue
        kind, name = part.get_content_type(), (part.get_filename() or "").lower()
        if kind != "application/pdf" and not name.endswith(".pdf"):
            continue
        raw = part.get_payload(decode=True) or b""
        if raw.startswith(b"%PDF-") and len(raw) <= MAX_FILE:
            found.append((raw, "application/pdf"))
    return found


def tells_a_bill(text: str) -> bool:
    """Whether the words may give a bill's figures: it names one and says an amount."""
    return bool(re.search(r"factura|bill|invoice", text, re.I) and re.search(r"\d[.,]\d{2}\s*€|€\s*\d", text))


class Mailbox:
    def __init__(
        self,
        host: str,
        user: str,
        password: str,
        folder: str = "INBOX",
        path: Path | None = None,
        connect: Callable[[], Any] | None = None,
    ) -> None:
        self.host, self.user, self._password = host.strip(), user.strip(), password
        self.folder = folder.strip() or "INBOX"
        self.path = path
        self._connect = connect or (lambda: imaplib.IMAP4_SSL(self.host, timeout=TIMEOUT))
        self.uid = 0  # the last message seen, of this validity
        self.validity: str | None = None
        self.checked: float | None = None
        self.error: str | None = None
        self.refused = False
        self.found = 0  # bills it has brought
        self._tries: tuple[int, int] = (0, 0)  # the message that failed, and how many times
        if path is not None and path.exists():
            try:
                data = json.loads(path.read_text())
                if data.get("box") == self._box():
                    self.uid, self.validity = int(data.get("uid") or 0), data.get("validity")
                    self.checked, self.found = data.get("checked"), int(data.get("found") or 0)
            except (OSError, ValueError, AttributeError) as error:
                log.warning("bill mail: could not read %s: %s", path, error)

    def _box(self) -> str:
        return f"{self.user}@{self.host}/{self.folder}"

    @property
    def enabled(self) -> bool:
        return bool(self.host and self.user and self._password)

    def _save(self) -> None:
        if self.path is None:
            return
        data = {
            "box": self._box(),
            "uid": self.uid,
            "validity": self.validity,
            "checked": self.checked,
            "found": self.found,
        }
        temporary = self.path.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps(data))
            os.chmod(temporary, 0o600)
            temporary.replace(self.path)
        except OSError as error:
            log.warning("bill mail: could not write %s: %s", self.path, error)

    def describe(self) -> dict[str, Any]:
        return {"enabled": self.enabled, "checked": self.checked, "error": self.error, "found": self.found}

    def _wanted(self, sender: str) -> bool:
        if self.folder.upper() != "INBOX":
            return True
        address = email.utils.parseaddr(sender)[1]
        return bool(SENDERS.search(address))

    def _fetch(self) -> list[tuple[int, EmailMessage | None]]:
        """The new messages, oldest first; None for one that is not for us. Blocking: run in a thread."""
        box = self._connect()
        try:
            try:
                box.login(self.user, self._password)
            except imaplib.IMAP4.error:
                self.refused = True
                raise PermissionError("refused") from None
            status, _ = box.select('"' + self.folder.replace("\\", "").replace('"', "") + '"', readonly=True)
            if status != "OK":
                raise LookupError("no folder")
            validity = (box.response("UIDVALIDITY")[1] or [b""])[0]
            validity = validity.decode() if isinstance(validity, bytes) else str(validity)
            if validity != self.validity:
                self.uid, self.validity = 0, validity
            since = date.today() - timedelta(days=FIRST_DAYS)
            asked = f"UID {self.uid + 1}:*" if self.uid else f"SINCE {since.day}-{MONTHS[since.month - 1]}-{since.year}"
            _, answer = box.uid("SEARCH", None, asked)
            uids = sorted(int(u) for u in (answer[0] or b"").split() if int(u) > self.uid)
            found: list[tuple[int, EmailMessage | None]] = []
            opened = 0
            for uid in uids:
                _, head = box.uid("FETCH", str(uid), "(RFC822.SIZE BODY.PEEK[HEADER.FIELDS (FROM)])")
                part = next((p for p in head or [] if isinstance(p, tuple)), None)
                size = re.search(rb"RFC822\.SIZE (\d+)", part[0]) if part else None
                sender = email.message_from_bytes(part[1], policy=email.policy.default).get("From", "") if part else ""
                if not self._wanted(str(sender)) or (size and int(size[1]) > MAX_MESSAGE):
                    found.append((uid, None))
                    continue
                if opened >= PER_ROUND:
                    break  # the rest, at the next look
                opened += 1
                _, body = box.uid("FETCH", str(uid), "(BODY.PEEK[])")
                part = next((p for p in body or [] if isinstance(p, tuple)), None)
                message = email.message_from_bytes(part[1], policy=email.policy.default) if part else None
                found.append((uid, message))
            return found
        finally:
            with contextlib.suppress(OSError, imaplib.IMAP4.error):
                box.logout()

    async def check(
        self,
        bills: Bills,
        read: Callable[[bytes | str, str], Awaitable[dict[str, Any]]],
        changed: Callable[[dict[str, Any]], None],
    ) -> int:
        """Look for new messages and keep their bills; how many it brought. `read` asks the model.

        A message the model could not be asked about (no network, the day's limit) is left for the next look.
        """
        if not self.enabled or self.refused:
            return 0
        brought = 0
        try:
            for uid, message in await asyncio.to_thread(self._fetch):
                if message is not None:
                    try:
                        brought += await self._take(message, bills, read, changed)
                    except RuntimeError:  # the assistant's errors: asked again next time, but not for ever
                        self._tries = (uid, self._tries[1] + 1 if self._tries[0] == uid else 1)
                        if self._tries[1] < MAX_TRIES:
                            raise
                        log.warning("bill mail: a message could not be read after %d looks: left out", MAX_TRIES)
                self.uid = uid
            self.error = None
        except PermissionError:
            self.error = "refused"
        except LookupError:
            self.error = "folder"
        except (OSError, imaplib.IMAP4.error, RuntimeError) as error:  # RuntimeError: the assistant's errors
            self.error = str(error)[:200] or type(error).__name__
        if self.error:
            log.warning("bill mail: %s", self.error)
        self.found += brought
        self.checked = round(time.time())
        self._save()
        return brought

    async def _take(self, message: EmailMessage, bills: Bills, read: Any, changed: Any) -> int:
        attached = documents(message)
        text = words(message)
        sources: list[tuple[bytes | str, str]] = list(attached)
        if not sources and tells_a_bill(text):
            sources = [(text, "text/plain")]
        brought = 0
        for document, mime in sources:
            raw = document if isinstance(document, bytes) else None
            if raw is not None and bills.known(raw) is not None:
                continue
            draft = await read(document, mime)
            result = bills.receive(draft, "pdf" if mime in FILE_TYPES else "mail", raw, mime)
            log.info("bill mail: a message was read: %s", result["status"])
            if result["status"] in ("added", "updated"):
                changed(result["bill"])
            brought += result["status"] in ("added", "review")
        return brought

"""Sending a track to the owner's own chat with their own Telegram bot. Off until `inreach-usb telegram on`.

The only module that talks to the network, and api.telegram.org is the only address.
The bot's token lives in the macOS Keychain: never in a file here, in the arguments of a process,
in the log or in an error. (Every address of the Bot API holds the token, so no error of urllib gets out.)
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.error
import urllib.request
import uuid
from http.client import HTTPException

from .config import Config
from .i18n import t

API = "https://api.telegram.org"
PATIENCE = 30  # seconds
TOKEN = re.compile(r"\d+:[A-Za-z0-9_-]{30,}")
ITEM = ("-s", "inreach-usb", "-a", "telegram")
NOT_FOUND = 44  # what `security` exits with when there is no such item


class Offline(Exception):
    """Nothing is wrong here: no internet, Telegram is down or busy. The next run tries again."""


class Refused(Exception):
    """The reason, in words for the owner."""


def chat(cfg: Config) -> int | None:
    """The chat the tracks go to; None while sending is off."""
    try:
        return int(cfg.telegram_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def turn_on(cfg: Config, token: str, chat_id: int) -> str:
    """Checks both with Telegram, keeps them, and returns the bot's name."""
    if not TOKEN.fullmatch(token):
        raise Refused(t("not_a_token"))
    bot = _call(token, "getMe", {})
    if _call(token, "getChat", {"chat_id": str(chat_id)}).get("type") != "private":
        raise Refused(t("not_private"))  # a track shows where the owner lives
    temporary = cfg.state_dir / ".telegram.tmp"
    before = _kept()  # a Keychain that does not say is refused here, with nothing changed
    try:
        temporary.write_text(f"{chat_id}\n", encoding="utf-8")
        _keep(token)
        os.replace(temporary, cfg.telegram_file)
    except (OSError, Refused) as e:
        _put(before) if before else _forget()
        raise e if isinstance(e, Refused) else Refused(t("not_saved")) from None
    return str(bot.get("username", "?"))


def turn_off(cfg: Config) -> bool:
    """False when the Keychain did not let the token go."""
    cfg.telegram_file.unlink(missing_ok=True)
    return _forget()


def _keep(token: str) -> None:
    _put(token)
    if _kept() != token:
        raise Refused(t("token_not_kept"))


def _put(token: str) -> None:
    # `security -i` reads the command from its input: as an argument the token would be seen in `ps`
    _security("-i", typed=f"add-generic-password -U {' '.join(ITEM)} -w {token}\n")


def _kept() -> str:
    """Empty when there is no token."""
    done = _security("find-generic-password", *ITEM, "-w")
    if done.returncode not in (0, NOT_FOUND):
        raise Refused(t("token_not_kept"))
    return done.stdout.strip()


def _forget() -> bool:
    return _security("delete-generic-password", *ITEM).returncode in (0, NOT_FOUND)


def token() -> str:
    done = _security("find-generic-password", *ITEM, "-w")
    kept = done.stdout.strip()
    if done.returncode == NOT_FOUND or (done.returncode == 0 and not TOKEN.fullmatch(kept)):
        raise Refused(t("no_token"))
    if done.returncode:  # the Keychain is locked, for example
        raise Offline
    return kept


def send(token: str, chat_id: int, name: str, data: bytes, caption: str) -> None:
    _call(token, "sendDocument", {"chat_id": str(chat_id), "caption": caption}, (name, data))


def _call(token: str, method: str, fields: dict[str, str], file: tuple[str, bytes] | None = None) -> dict:
    boundary = uuid.uuid4().hex
    parts = [(f'name="{key}"', value.encode()) for key, value in fields.items()]
    if file:
        parts.append((f'name="document"; filename="{file[0]}"\r\nContent-Type: application/gpx+xml', file[1]))
    body = b"".join(
        f"--{boundary}\r\nContent-Disposition: form-data; {head}\r\n\r\n".encode() + value + b"\r\n"
        for head, value in parts
    )
    body += f"--{boundary}--\r\n".encode()
    headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    if not parts:  # a form without fields gets an empty «400» from Telegram
        body, headers = b"", {}
    try:
        request = urllib.request.Request(f"{API}/bot{token}/{method}", body, headers)
        with urllib.request.urlopen(request, timeout=PATIENCE) as response:
            status, answer = response.status, response.read()
    except urllib.error.HTTPError as e:
        status, answer = e.code, _rest(e)
    except (OSError, HTTPException, ValueError):
        raise Offline from None
    try:
        told = json.loads(answer)
        if told["ok"]:
            return told["result"]
        why = str(told["description"])
    except (ValueError, KeyError, TypeError):
        raise Offline from None  # not Telegram's answer: a hotel's login page, a proxy
    if status == 429 or status >= 500:
        raise Offline
    raise Refused(why[:200])


def _rest(error: urllib.error.HTTPError) -> bytes:
    try:
        with error:
            return error.read()
    except (OSError, HTTPException):
        return b""


def _security(*args: str, typed: str = "") -> subprocess.CompletedProcess:
    return subprocess.run(["/usr/bin/security", *args], input=typed, capture_output=True, text=True)

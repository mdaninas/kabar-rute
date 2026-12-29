"""Tahap 10, bagian 1: menghubungi Telegram. Semuanya mati kalau TELEGRAM_TOKEN tidak diisi."""

import hashlib
import json
import os
import re
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app.db import set_setting

COMMANDS = {
    "halte": "Lihat atau hapus halte pilihanmu",
    "berhenti": "Hapus semuanya dan berhenti dikabari",
    "help": "Cara memakai bot ini",
}
SHORT = "Kabar kalau rute Transjakarta di haltemu berubah. Bukan bot resmi Transjakarta."
LONG = ("Pilih haltemu, lalu kamu dikabari di sini kalau ada rute Transjakarta yang hilang atau baru "
        "di situ.\n\nBot ini bukan milik Transjakarta.")


class TelegramError(Exception):
    """Perintahnya tidak berhasil. Isinya aman dicetak, karena tidak memuat token."""

    def __init__(self, reason: str, status: int | None = None):
        super().__init__(f"{status} {reason}" if status else reason)
        self.status = status  # kosong kalau Telegram tidak bisa dihubungi


def token() -> str | None:
    """Kunci bot dari @BotFather. Yang bentuknya salah dianggap tidak ada."""
    found = os.environ.get("TELEGRAM_TOKEN", "").strip()
    return found if re.fullmatch(r"\d+:[A-Za-z0-9_-]+", found) else None


def secret() -> str:
    """Kata sandi yang ikut di tiap kiriman Telegram, supaya kiriman palsu bisa ditolak."""
    return hashlib.sha256(f"kata sandi {token()}".encode()).hexdigest()


def site() -> str:
    return "https://" + os.environ["VERCEL_PROJECT_PRODUCTION_URL"]


def call(method: str, **params):
    """Jalankan satu perintah. Daftarnya di https://core.telegram.org/bots/api"""
    request = Request(f"https://api.telegram.org/bot{token()}/{method}",
                      json.dumps(params).encode(), {"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=20) as answer:
            return json.load(answer)["result"]
    except HTTPError as error:
        try:
            reason = json.load(error)["description"]
        except (OSError, HTTPException, ValueError, KeyError):
            reason = error.reason
        raise TelegramError(reason, error.code) from None  # error aslinya menyimpan alamat yang memuat token
    except (OSError, HTTPException, ValueError) as error:
        raise TelegramError(f"Telegram tidak bisa dihubungi ({type(error).__name__}).") from None


def message(chat_id: int, text: str, buttons: list[list[dict]] | None = None) -> dict:
    """Satu pesan, siap dikirim dengan call()."""
    return {
        "method": "sendMessage", "chat_id": chat_id, "text": text, "parse_mode": "HTML",
        "link_preview_options": {"is_disabled": True},
    } | ({"reply_markup": {"inline_keyboard": buttons}} if buttons else {})


def set_up(conn) -> None:
    """Sambungkan botnya ke situs ini. Dijalankan tiap kali versi online dipasang."""
    if not token():
        if "TELEGRAM_TOKEN" in os.environ:
            print("Peringatan: isi TELEGRAM_TOKEN bukan token bot, jadi botnya mati.")
        set_setting(conn, "telegram_bot", None)
        return
    try:
        bot = call("getMe")["username"]
        call("setWebhook", url=f"{site()}/telegram", secret_token=secret(), max_connections=10,
             allowed_updates=["message", "callback_query", "my_chat_member"])
        set_setting(conn, "telegram_bot", bot)
        print(f"Bot Telegram: @{bot}")
        call("setMyCommands", commands=[{"command": command, "description": description}
                                        for command, description in COMMANDS.items()])
        call("setMyShortDescription", short_description=SHORT)
        call("setMyDescription", description=LONG)
    except Exception as error:  # noqa: BLE001 (apa pun masalahnya, situsnya tetap harus bisa dipasang)
        print(f"Peringatan: bot Telegram belum tersambung sepenuhnya. {error!r}")

"""Menampilkan template HTML."""

import hashlib
import os
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from fastapi import Request
from fastapi.templating import Jinja2Templates

from app.text import say_date, say_list, say_time

HERE = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=HERE / "templates")
# Ditempel di alamat style.css, supaya browser tidak memakai gaya lama setelah aplikasi diperbarui
templates.env.globals["style_version"] = hashlib.md5(
    (HERE / "static" / "style.css").read_bytes()).hexdigest()[:8]
templates.env.filters |= {"say_list": say_list, "say_time": say_time,
                          "site": lambda url: urlsplit(url).netloc.removeprefix("www.")}


def journey_url(dari: str, ke: str, dari_id: str | None = None, ke_id: str | None = None) -> str:
    """Alamat halaman cek perjalanan. ID haltenya hanya perlu kalau namanya bisa berarti lain."""
    params = {"dari": dari, "ke": ke, "dari_id": dari_id, "ke_id": ke_id}
    return "/perjalanan?" + urlencode({key: value for key, value in params.items() if value})


templates.env.globals["journey_url"] = journey_url


def render_error(request: Request, status_code: int):
    """Halaman maaf. Tidak memakai database atau isi memori, karena mungkin itu yang bermasalah."""
    return templates.TemplateResponse(request, "error.html", status_code=status_code,
                                      headers={"Cache-Control": "no-store"})


def render(request: Request, template: str, status_code: int = 200, **context):
    state = request.app.state
    context |= {"old_date": say_date(state.old.feed_date), "new_date": say_date(state.new.feed_date),
                "versions": state.versions, "editor": bool(os.environ.get("OPENAI_API_KEY")),
                "waiting": getattr(state, "waiting", 0),
                "telegram": state.bot and f"https://t.me/{state.bot}"}
    return templates.TemplateResponse(request, template, context, status_code=status_code)

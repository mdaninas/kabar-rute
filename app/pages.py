"""Menampilkan template HTML."""

import hashlib
import os
from pathlib import Path

from fastapi import Request
from fastapi.templating import Jinja2Templates

from app.text import say_date

HERE = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=HERE / "templates")
# Ditempel di alamat style.css, supaya browser tidak memakai gaya lama setelah aplikasi diperbarui
templates.env.globals["style_version"] = hashlib.md5(
    (HERE / "static" / "style.css").read_bytes()).hexdigest()[:8]


def render(request: Request, template: str, status_code: int = 200, **context):
    context |= {"old_date": say_date(request.app.state.old.feed_date),
                "new_date": say_date(request.app.state.new.feed_date),
                "editor": bool(os.environ.get("OPENAI_API_KEY"))}
    return templates.TemplateResponse(request, template, context, status_code=status_code)

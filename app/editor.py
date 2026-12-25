"""Tahap 5, bagian 3: halaman untuk menambah kabar dari berita.

Halaman ini untuk pemilik aplikasi, bukan penumpang. Tanpa OPENAI_API_KEY, isinya hanya petunjuk.
"""

import os
import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse

from app.checker import Result, check_note
from app.evidence import add_evidence, link_evidence, read_evidence
from app.news import summaries
from app.pages import render
from app.places import load_places
from app.reader import ReadError, ask_ai, fetch_article

router = APIRouter(prefix="/berita", default_response_class=HTMLResponse)

# Hasil baca terakhir yang lolos. Yang disimpan selalu dari sini, bukan dari isian di browser.
waiting: dict[str, Result] = {}


def from_own_page(request: Request) -> None:
    """Tolak kiriman dari situs lain, karena halaman ini memakai API key dan mengubah bukti.csv."""
    if request.headers.get("sec-fetch-site") != "same-origin":
        raise HTTPException(403)


def show(request: Request, **context):
    defaults = {"has_key": bool(os.environ.get("OPENAI_API_KEY")),
                "url": "", "article": "", "error": None, "results": None, "saved": None}
    return render(request, "editor.html", **(defaults | context))


@router.get("")
def form(request: Request):
    return show(request)


@router.post("", dependencies=[Depends(from_own_page)])
def read(request: Request, url: Annotated[str, Form()], article: Annotated[str, Form()] = ""):
    state = request.app.state
    try:
        text = article.strip() or fetch_article(url)
        notes = ask_ai(text)
    except ReadError as error:
        return show(request, url=url, article=article, error=error)

    evidence = read_evidence()
    with state.pool.connection() as conn:
        results = [check_note(conn, state, text, url, note, evidence) for note in notes]
    waiting.clear()
    waiting.update(
        (secrets.token_hex(8), result) for result in results if result.row and not result.known
    )
    tokens = {id(result): token for token, result in waiting.items()}
    return show(request, url=url, results=[(tokens.get(id(result)), result) for result in results])


@router.post("/simpan", dependencies=[Depends(from_own_page)])
def save(request: Request, token: Annotated[str, Form()]):
    result = waiting.pop(token, None)
    if result is None:
        return show(request, error="Kabar ini sudah disimpan, atau hasil bacanya sudah diganti "
                                   "yang lebih baru. Baca beritanya sekali lagi.")
    state = request.app.state
    add_evidence(result.row)
    with state.pool.connection() as conn:
        link_evidence(conn, read_evidence())
        state.places = load_places(conn, [state.old.version_id, state.new.version_id])
        stops = summaries(conn, state, [stop["place_id"] for stop in result.stops])
    return show(request, saved=(result.row["judul"], stops))

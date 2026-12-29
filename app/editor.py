"""Tahap 5 dan 8: halaman untuk menyetujui kabar yang dibaca AI dari berita.

Halaman ini untuk pemilik aplikasi, bukan penumpang. Tanpa OPENAI_API_KEY, isinya hanya petunjuk.
"""

import os
from contextlib import asynccontextmanager
from datetime import datetime
from threading import Thread
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.article import Article, ReadError, clean_url, fetch_article
from app.db import get_setting, set_setting
from app.evidence import EvidenceError, add_evidence, link_evidence, read_evidence
from app.finder import CENTS, PER_RUN, Finder, targets
from app.inbox import close, failed, read_news, shown_to_riders, waiting
from app.pages import render
from app.places import load_places


@asynccontextmanager
async def lifespan(app):
    """Dijalankan setelah halaman web lainnya siap."""
    state = app.state
    state.finder = Finder(state)
    with state.pool.connection() as conn:
        waiting(conn, state)
    if os.environ.get("OPENAI_API_KEY"):
        Thread(target=state.finder.every_day, daemon=True).start()
    print(f"Siap. Buka {os.environ.get('APP_URL', 'http://localhost:8000')}")
    yield
    state.finder.stopping.set()


router = APIRouter(prefix="/berita", default_response_class=HTMLResponse, lifespan=lifespan)


def from_own_page(request: Request) -> None:
    """Tolak kiriman dari situs lain, karena halaman ini memakai API key dan mengubah bukti.csv."""
    if request.headers.get("sec-fetch-site") != "same-origin":
        raise HTTPException(403)


def show(request: Request, **context):
    if not os.environ.get("OPENAI_API_KEY"):
        return render(request, "editor_no_key.html")
    state = request.app.state
    with state.pool.connection() as conn:
        last = get_setting(conn, "last_search")
        context |= {
            "candidates": waiting(conn, state), "failed": failed(conn),
            "finder": state.finder, "left": len(targets(conn)), "per_run": PER_RUN, "cents": CENTS,
            "daily": get_setting(conn, "search_daily"),
            "last_search": last and datetime.fromisoformat(last),
        }
    return render(request, "editor.html", **context)


def back_to_page() -> RedirectResponse:
    return RedirectResponse("/berita", 303)


@router.get("")
def page(request: Request, url: str = ""):
    return show(request, url=url)


@router.post("", dependencies=[Depends(from_own_page)])
def read(request: Request, url: Annotated[str, Form()], article: Annotated[str, Form()] = ""):
    """Baca satu berita yang tautannya ditempel sendiri."""
    try:
        url = clean_url(url)
        results = read_news(request.app.state, url,
                            Article(article) if article.strip() else fetch_article(url))
    except ReadError as error:
        return show(request, url=url, article=article, error=error)
    return show(request, results=results)


@router.post("/cari", dependencies=[Depends(from_own_page)])
def search(request: Request):
    request.app.state.finder.start()
    return back_to_page()


@router.post("/harian", dependencies=[Depends(from_own_page)])
def daily(request: Request, nyala: Annotated[bool, Form()]):
    with request.app.state.pool.connection() as conn:
        set_setting(conn, "search_daily", "ya" if nyala else None)
    return back_to_page()


@router.post("/buang", dependencies=[Depends(from_own_page)])
def dismiss(request: Request, note_id: Annotated[int, Form()]):
    with request.app.state.pool.connection() as conn:
        close(conn, note_id, "dismissed")
    return back_to_page()


@router.post("/simpan", dependencies=[Depends(from_own_page)])
def save(request: Request, note_id: Annotated[int, Form()]):
    """Yang disimpan selalu dari database, bukan dari isian di browser."""
    state = request.app.state
    with state.pool.connection() as conn:
        result = close(conn, note_id, "saved")
        if result is None:
            return back_to_page()
        link_evidence(conn, [*read_evidence(), result.row])
        add_evidence(result.row)  # kalau gagal, yang di database ikut batal dan kabarnya tetap di antrean
        state.places = load_places(conn, [state.old.version_id, state.new.version_id])
        shown = shown_to_riders(conn, state, result.row)
    return show(request, saved=(result.row["judul"], shown))


def explain(request: Request, error: EvidenceError):
    """Yang tampil di semua alamat /berita selama bukti.csv belum beres."""
    return render(request, "editor_evidence.html", status_code=500, error=error)

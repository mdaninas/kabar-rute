"""Tahap 4: halaman web. Penumpang mencari halte, lalu membaca kabarnya."""

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from psycopg.rows import namedtuple_row
from psycopg_pool import ConnectionPool

from app import editor
from app.db import database_url
from app.news import news_at, routes_at, summaries
from app.pages import render
from app.text import normalize

HERE = Path(__file__).resolve().parent
EXAMPLES = ["B05774P", "H00126P", "B03295P", "H00277P"]  # Tosari 2, Manggarai, Rusun Tambora, Harmoni
MAX_RESULTS = 30


@asynccontextmanager
async def lifespan(app: FastAPI):
    with ConnectionPool(database_url(), kwargs={"row_factory": namedtuple_row}) as pool:
        with pool.connection() as conn:
            feeds = conn.execute(
                "SELECT version_id, feed_date FROM feed_versions ORDER BY feed_date"
            ).fetchall()
            app.state.old, app.state.new = feeds[0], feeds[-1]
            # Halte yang sudah tidak dilayani tetap bisa dicari, memakai nama terakhirnya
            names = conn.execute(
                """SELECT DISTINCT ON (rp.place_id) rp.place_id, s.stop_name AS name
                   FROM route_places rp
                   JOIN stops s ON s.version_id = rp.version_id AND s.stop_id = rp.place_id
                   WHERE rp.version_id IN (%(old)s, %(new)s)
                   ORDER BY rp.place_id, rp.version_id = %(new)s DESC""",
                {"old": feeds[0].version_id, "new": feeds[-1].version_id},
            ).fetchall()
        app.state.names = {row.place_id: row.name for row in names}
        app.state.search_index = [(normalize(row.name), row.place_id) for row in names]
        app.state.pool = pool
        print(f"Siap. Buka {os.environ.get('APP_URL', 'http://localhost:8000')}")
        yield


app = FastAPI(title="Kabar Rute", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
app.include_router(editor.router)


@app.get("/", response_class=HTMLResponse)
def home(request: Request, q: str = ""):
    q = q.strip()[:100]
    state = request.app.state
    found = search(state.search_index, q) if q else EXAMPLES
    with state.pool.connection() as conn:
        results = summaries(conn, state, found[:MAX_RESULTS])
    return render(request, "home.html", q=q, total=len(found), results=results)


@app.get("/halte/{place_id}", response_class=HTMLResponse)
def stop(request: Request, place_id: str):
    state = request.app.state
    if place_id not in state.names:
        return render(request, "not_found.html", status_code=404)
    with state.pool.connection() as conn:
        routes = routes_at(conn, state, [place_id])[place_id]
        news = news_at(conn, state, {place_id: routes})[place_id]
    return render(request, "stop.html", name=state.names[place_id], routes=routes, news=news)


def search(index: list[tuple[str, str]], query: str) -> list[str]:
    """Cari place_id yang namanya memuat semua kata di query. Yang paling mirip di urutan pertama."""
    query = normalize(query)
    found = [
        (name != query, not name.startswith(query), query not in name, name, place_id)
        for name, place_id in index
        if query and all(contains(name, word) for word in query.split())
    ]
    return [place_id for *_, place_id in sorted(found)]


def contains(name: str, word: str) -> bool:
    """Kata pendek harus di awal kata, supaya "blok m" tidak menemukan "simpang blok a"."""
    return word in name if len(word) > 2 else f" {word}" in f" {name}"

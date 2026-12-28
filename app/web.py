"""Tahap 4, 6, dan 7: halaman web. Penumpang mengisi asal dan tujuan, atau mencari satu halte."""

import os
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Thread
from urllib.parse import urlencode

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from psycopg.rows import namedtuple_row
from psycopg_pool import ConnectionPool

from app import editor
from app.db import database_url
from app.finder import Finder
from app.history import full_history, stop_history
from app.inbox import waiting
from app.journey import check_journey, pick_areas, summary
from app.network import Network
from app.news import routes_at, summaries
from app.pages import journey_url, render
from app.places import CONTAINS, Area, load_places

HERE = Path(__file__).resolve().parent
JOURNEYS = [("Blok M", "Tanah Abang"), ("Rusun Tambora", "Penjaringan"), ("Manggarai", "Dukuh Atas")]
STOPS = ["B05774P", "H00126P", "B03295P", "H00277P"]  # Tosari 2, Manggarai, Rusun Tambora, Harmoni
MAX_RESULTS = 30


@asynccontextmanager
async def lifespan(app: FastAPI):
    with ConnectionPool(database_url(), kwargs={"row_factory": namedtuple_row}) as pool:
        with pool.connection() as conn:
            feeds = conn.execute(
                "SELECT version_id, feed_date FROM feed_versions ORDER BY feed_date"
            ).fetchall()
            app.state.old, app.state.new, app.state.versions = feeds[0], feeds[-1], len(feeds)
            app.state.places = load_places(conn, [feeds[0].version_id, feeds[-1].version_id])
            app.state.before = Network(conn, feeds[0].version_id)
            app.state.now = Network(conn, feeds[-1].version_id)
            app.state.examples = list(example_journeys(conn, app.state))
            waiting(conn, app.state)
        app.state.pool = pool
        app.state.finder = Finder(app.state)
        if os.environ.get("OPENAI_API_KEY"):
            Thread(target=app.state.finder.every_day, daemon=True).start()
        print(f"Siap. Buka {os.environ.get('APP_URL', 'http://localhost:8000')}")
        yield
        app.state.finder.stopping.set()


def example_journeys(conn, state):
    """Contoh di halaman depan: perjalanannya, lalu cara ke sana sekarang."""
    for names in JOURNEYS:
        starts, ends = map(state.places.areas, names)
        if starts and ends:
            journey = check_journey(conn, state, starts[0], ends[0])
            if journey.news and journey.plan:
                yield journey, summary(state.places, journey.plan)


app = FastAPI(title="Kabar Rute", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
app.include_router(editor.router)


@app.get("/", response_class=HTMLResponse)
def home(request: Request, q: str = ""):
    q = q.strip()[:100]
    state = request.app.state
    found = state.places.search(q) if q else STOPS
    similar = not found
    if similar:
        found = [place_id for _, place_id in state.places.similar(q)]
    with state.pool.connection() as conn:
        results = summaries(conn, state, found[:MAX_RESULTS])
    return render(request, "home.html", q=q, dari=q, similar=similar, total=len(found),
                  results=results, examples=state.examples)


@app.get("/perjalanan", response_class=HTMLResponse)
def journey(request: Request, dari: str = "", ke: str = "", dari_id: str = "", ke_id: str = ""):
    dari, ke = dari.strip()[:100], ke.strip()[:100]
    if not dari or not ke:  # cuma satu tempat, jadi yang dicari haltenya
        return RedirectResponse("/?" + urlencode({"q": dari or ke}), 303)

    state = request.app.state
    form = {"dari": dari, "ke": ke, "dari_id": dari_id, "ke_id": ke_id}
    starts, ends = state.places.areas(dari, dari_id), state.places.areas(ke, ke_id)
    if not starts or not ends:
        unknown = [
            (text, [(name, journey_url(**form | {side: name, f"{side}_id": place_id}))
                    for name, place_id in state.places.similar(text)])
            for side, text, areas in (("dari", dari, starts), ("ke", ke, ends)) if not areas
        ]
        return render(request, "journey_unknown.html", unknown=unknown, **form)

    start, end = pick_areas(state, starts, ends)
    with state.pool.connection() as conn:
        result = check_journey(conn, state, start, end)
    return render(request, "journey.html", journey=result, names=state.places.names,
                  other_starts=others(starts, start), other_ends=others(ends, end), **form)


def others(areas: list[Area], picked: Area) -> list[Area]:
    """Tempat lain yang namanya juga cocok, kalau yang dipilih bukan yang dimaksud."""
    return [area for area in areas
            if area.place_id != picked.place_id and area.match <= CONTAINS][:4]


@app.get("/halte/{place_id}", response_class=HTMLResponse)
def stop(request: Request, place_id: str):
    state = request.app.state
    if place_id not in state.places.names:
        return render(request, "not_found.html", status_code=404)
    name = state.places.names[place_id]
    with state.pool.connection() as conn:
        routes = routes_at(conn, state, [place_id])[place_id]
        history = stop_history(conn, place_id, routes)
    return render(request, "stop.html", name=name, routes=routes, history=history,
                  dari=name, dari_id=place_id)


@app.get("/riwayat", response_class=HTMLResponse)
def history(request: Request):
    state = request.app.state
    with state.pool.connection() as conn:
        moments = full_history(conn, state.places.names)
    return render(request, "history.html", history=moments)

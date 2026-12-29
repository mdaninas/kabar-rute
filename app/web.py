"""Tahap 4, 6, dan 7: halaman web. Penumpang mengisi asal dan tujuan, atau mencari satu halte.

Versi online memakai file ini langsung. Versi laptop memakai app/laptop.py.
"""

from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app import bot
from app.alerts import send_news
from app.db import claim, connect, get_setting, open_pool
from app.history import full_history, stop_history
from app.journey import check_journey, pick_areas, summary
from app.network import Network
from app.news import routes_at, summaries
from app.pages import journey_url, render, render_error
from app.places import CONTAINS, Area, load_places
from app.prepare import update

HERE = Path(__file__).resolve().parent
JOURNEYS = [("Blok M", "Tanah Abang"), ("Rusun Tambora", "Penjaringan"), ("Manggarai", "Dukuh Atas")]
STOPS = ["B05774P", "H00126P", "B03295P", "H00277P"]  # Tosari 2, Manggarai, Rusun Tambora, Harmoni
MAX_RESULTS = 30


@asynccontextmanager
async def lifespan(app: FastAPI):
    with open_pool() as pool:
        app.state.pool, app.state.new = pool, None
        try:
            with pool.connection() as conn:
                remember(conn, app.state)
        except psycopg.OperationalError as error:
            # Tetap dinyalakan, supaya pengunjung mendapat penjelasan. keep_current akan mencoba lagi.
            print(f"Peringatan: database belum bisa dihubungi. {error}")
        yield


def remember(conn, state) -> None:
    """Simpan yang sering dibaca di memori. Semuanya disiapkan dulu, baru menggantikan yang lama."""
    feeds = conn.execute("SELECT version_id, feed_date FROM feed_versions ORDER BY feed_date").fetchall()
    fresh = SimpleNamespace(old=feeds[0], new=feeds[-1], versions=len(feeds))
    fresh.places = load_places(conn, [fresh.old.version_id, fresh.new.version_id])
    fresh.before = Network(conn, fresh.old.version_id)
    fresh.now = Network(conn, fresh.new.version_id)
    fresh.examples = list(example_journeys(conn, fresh))
    fresh.bot = get_setting(conn, "telegram_bot")
    for name, value in vars(fresh).items():
        setattr(state, name, value)


def keep_current(request: Request) -> None:
    """Data rute bisa bertambah selagi aplikasinya menyala, jadi isi memorinya ikut diperbarui."""
    state = request.app.state
    with state.pool.connection() as conn:
        newest = conn.execute(
            "SELECT version_id FROM feed_versions ORDER BY feed_date DESC LIMIT 1").fetchone()
        if not state.new or newest.version_id != state.new.version_id:
            remember(conn, state)


def example_journeys(conn, state):
    """Contoh di halaman depan: perjalanannya, lalu cara ke sana sekarang."""
    for names in JOURNEYS:
        starts, ends = map(state.places.areas, names)
        if starts and ends:
            journey = check_journey(conn, state, starts[0], ends[0])
            if journey.news and journey.plan:
                yield journey, summary(state.places, journey.plan)


app = FastAPI(title="Kabar Rute", lifespan=lifespan, dependencies=[Depends(keep_current)],
              docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
app.include_router(bot.router)


@app.exception_handler(404)
def not_found(request: Request, error: Exception):
    return render(request, "not_found.html", status_code=404)


@app.exception_handler(Exception)
def broken(request: Request, error: Exception):
    """Masalah yang tidak terduga. Rinciannya tetap tercatat di log, tidak ditampilkan ke pengunjung."""
    return render_error(request, 503 if isinstance(error, psycopg.OperationalError) else 500)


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
        raise HTTPException(404)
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


@app.get("/cek-data")
def check_data(request: Request):
    """Dipanggil Vercel sekali sehari, lihat vercel.json. Siapa saja bisa membukanya, jadi dibatasi."""
    with connect() as conn:
        due = claim(conn, "last_data_check", timedelta(hours=1))
        found = due and update(conn)
    if due:
        keep_current(request)
        send_news(request.app.state)
    return JSONResponse({"data_baru": found}, headers={"Cache-Control": "no-store"})

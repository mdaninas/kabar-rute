"""Versi laptop: semua halaman web, ditambah halaman /berita untuk pemilik aplikasi.

Versi online memakai app/web.py langsung, jadi halaman /berita tidak ada di sana.
"""

from app import editor
from app.evidence import EvidenceError
from app.web import app

app.include_router(editor.router)
app.add_exception_handler(EvidenceError, editor.explain)

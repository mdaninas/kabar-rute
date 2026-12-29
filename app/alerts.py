"""Tahap 10, bagian 3: mengabari orang di Telegram kalau ada yang berubah di halte pilihannya."""

from collections import defaultdict
from datetime import timedelta
from html import escape
from itertools import groupby

from app.bot import forget
from app.news import News, news_from, news_rows, routes_at
from app.telegram import TelegramError, call, message, site, token
from app.text import say_list

MAX_LENGTH = 4096  # huruf dalam satu pesan
# Buktinya bisa baru ketemu lama setelah kejadiannya. Orang yang baru memilih halte tidak perlu
# dikabari tentang perubahan yang lebih lama dari ini.
LATE = timedelta(days=30)


def send_news(state) -> None:
    """Kirim kabar yang belum pernah dikirim. Dipanggil sekali sehari, setelah data barunya dicek."""
    if not token():
        return
    with state.pool.connection() as conn:
        letters = list(write_letters(conn, state))
    told = 0
    for chat_id, texts, newest in letters:
        try:
            for text in texts:
                call(**message(chat_id, text))
        except TelegramError as error:
            if error.status != 403:
                print(f"Peringatan: ada kabar yang belum terkirim, besok dicoba lagi. {error}")
                continue
            with state.pool.connection() as conn:  # botnya diblokir
                forget(conn, chat_id)
        else:
            with state.pool.connection() as conn:
                conn.execute("UPDATE follows SET told_at = %s WHERE chat_id = %s AND told_at < %s",
                             [newest, chat_id, newest])
            told += 1
    print(f"Orang yang dikabari lewat Telegram: {told}")


def write_letters(conn, state):
    """Untuk tiap orang yang punya kabar baru: nomor chat, isi pesannya, dan sampai kapan kabarnya."""
    follows = conn.execute("SELECT * FROM follows ORDER BY chat_id, followed_at, place_id").fetchall()
    places = list({follow.place_id for follow in follows})
    routes = routes_at(conn, state, places)
    changes = defaultdict(list)
    for row in news_rows(conn, places):
        changes[row.place_id].append(row)

    for chat_id, stops in groupby(follows, key=lambda follow: follow.chat_id):
        stops_by_text, found = defaultdict(list), []
        for follow in stops:
            fresh = [row for row in changes[follow.place_id] if is_new(row, follow)]
            news = news_from(fresh, routes[follow.place_id], history=True)
            if news:
                found += fresh
                name = state.places.names[follow.place_id]
                # Satu kejadian sering mengenai beberapa halte, jadi yang isinya sama digabung
                stops_by_text["\n\n".join(map(say_news, news))].append(
                    f'<a href="{site()}/halte/{follow.place_id}">{escape(name)}</a>')
        if found:
            yield (chat_id,
                   pack([f"<b>{say_list(names)}</b>\n{text}" for text, names in stops_by_text.items()]),
                   max(row.found_at for row in found))


def is_new(row, follow) -> bool:
    happened = row.effective_date or row.seen_by
    return (row.found_at is not None and row.found_at > follow.told_at
            and happened >= follow.followed_at.date() - LATE)


def say_news(item: News) -> str:
    """Isinya sama seperti di halaman halte."""
    lines = [f"{item.headline}."]
    if item.reason:
        lines.append(f"{item.reason}.")
    if item.replacement:
        lines.append(f"Pengganti: {item.replacement}."
                     + ("" if item.replacement_stops_here else " Penggantinya tidak lewat halte ini."))
    return (escape("\n".join(lines), quote=False)
            + f'\nSumber: <a href="{escape(item.source_url)}">{escape(item.source_name)}</a>')


def pack(sections: list[str]) -> list[str]:
    """Gabungkan menjadi sesedikit mungkin pesan."""
    texts = sections[:1]
    for section in sections[1:]:
        if len(texts[-1]) + len(section) + 2 <= MAX_LENGTH:
            texts[-1] += "\n\n" + section
        else:
            texts.append(section)
    return texts

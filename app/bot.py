"""Tahap 10, bagian 2: percakapan di Telegram. Di sini orang memilih haltenya."""

from hmac import compare_digest
from html import escape
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Request

from app.news import routes_at
from app.telegram import TelegramError, call, message, secret, token

MAX_STOPS = 20
MAX_BUTTONS = 10
MARK = "✅ "  # di depan nama halte yang sudah dipilih

HELP = """Ketik nama haltemu, misalnya “tosari”, lalu pilih dari daftarnya. \
Kalau rutenya berubah, kamu dikabari di sini.

Contoh kabarnya: “1N tidak lewat sini lagi. Rute 1N ditutup sejak 1 Juli 2026.”

/halte untuk melihat atau menghapus pilihanmu
/berhenti untuk menghapus semuanya

Bot ini bukan milik Transjakarta. Yang disimpan cuma nomor chat ini dan halte pilihanmu."""
FULL = f"Paling banyak {MAX_STOPS} halte. Hapus salah satu dulu lewat /halte."

router = APIRouter()


@router.post("/telegram", status_code=204)
def receive(request: Request, update: dict,
            password: Annotated[str, Header(alias="X-Telegram-Bot-Api-Secret-Token")] = ""):
    """Telegram mengirim pesan orang dan tombol yang ditekannya ke sini."""
    if not token() or not compare_digest(password.encode(), secret().encode()):
        raise HTTPException(404)
    state = request.app.state
    with state.pool.connection() as conn:
        answers = answer(conn, state, update)
    for params in answers:  # setelah pilihannya tersimpan
        try:
            call(**params)
        except TelegramError as error:
            print(f"Peringatan: jawaban di Telegram tidak terkirim. {error}")
            if not error.status:
                raise HTTPException(503) from None  # nanti Telegram mengirim pesan orangnya sekali lagi


def answer(conn, state, update: dict) -> list[dict]:
    """Yang harus dikirim balik. Grup tidak dilayani, karena pilihannya milik satu orang."""
    match update:
        case {"message": {"chat": {"id": chat_id, "type": "private"}} as sent}:
            return [reply(conn, state, chat_id, sent.get("text", "").strip())]
        case {"callback_query": {"message": {"chat": {"id": chat_id, "type": "private"}}} as pressed}:
            return press(conn, state, chat_id, pressed)
        case {"my_chat_member": {"chat": {"id": chat_id}, "new_chat_member": {"status": "kicked"}}}:
            forget(conn, chat_id)  # botnya diblokir
    return []


def reply(conn, state, chat_id: int, text: str) -> dict:
    """Jawaban untuk satu pesan."""
    command, _, place_id = text.partition(" ")
    if command == "/start" and place_id in state.places.names:  # dari tautan di halaman halte
        if not follow(conn, chat_id, place_id):
            return message(chat_id, FULL)
        return message(chat_id, f"Siap. Kalau rute di <b>{escape(state.places.names[place_id])}</b> "
                                "berubah, kamu dikabari di sini.\n\nUntuk menambah halte lain, ketik "
                                "namanya. Untuk menghapus, buka /halte.")
    if command == "/halte":
        if chosen := followed(conn, chat_id):
            return message(chat_id, "Ini halte pilihanmu. Tekan haltenya kalau mau dihapus.",
                           stop_buttons(conn, state, chosen, chosen))
        return message(chat_id, "Kamu belum memilih halte. Ketik namanya, misalnya “tosari”.")
    if command == "/berhenti":
        forget(conn, chat_id)
        return message(chat_id, "Semua pilihanmu sudah dihapus, jadi kamu tidak akan dikabari lagi. "
                                "Kalau berubah pikiran, ketik saja nama haltemu.")
    if not text or text.startswith("/"):
        return message(chat_id, HELP)
    return search(conn, state, chat_id, text[:100])


def search(conn, state, chat_id: int, text: str) -> dict:
    """Halte yang namanya cocok, masing-masing dengan tombolnya."""
    found = state.places.search(text)
    if found:
        intro = "Pilih haltemu. Kalau rute di halte yang bertanda ✅ berubah, kamu dikabari di sini."
        if len(found) > MAX_BUTTONS:
            intro += (f"\n\nAda {len(found)} halte yang cocok, ini {MAX_BUTTONS} yang pertama. "
                      "Ketik nama yang lebih lengkap untuk mempersempit.")
    else:
        found = [place_id for _, place_id in state.places.similar(text)]
        intro = f"Tidak ada halte bernama “{escape(text)}”. " + (
            "Mungkin maksudmu salah satu dari ini:" if found else
            "Coba ketik sebagian namanya saja, misalnya “tosari”.")
    return message(chat_id, intro, stop_buttons(conn, state, found[:MAX_BUTTONS],
                                                followed(conn, chat_id)))


def press(conn, state, chat_id: int, pressed: dict) -> list[dict]:
    """Tombol halte ditekan: tambahkan atau hapus haltenya, lalu ganti tanda di tombolnya."""
    data = pressed.get("data", "")
    add, place_id = data[:1] == "+", data[1:]
    name = state.places.names.get(place_id)
    note = {"method": "answerCallbackQuery", "callback_query_id": pressed["id"]}
    if add and not name:
        return [note]
    if add and not follow(conn, chat_id, place_id):
        return [note | {"text": FULL, "show_alert": True}]
    if not add:
        conn.execute("DELETE FROM follows WHERE chat_id = %s AND place_id = %s", [chat_id, place_id])

    note["text"] = (f"Kalau rute di {name} berubah, kamu dikabari di sini." if add else
                    f"{name or 'Halte itu'} sudah dihapus dari pilihanmu.")
    sent = pressed["message"]
    buttons = sent.get("reply_markup", {}).get("inline_keyboard")
    if not buttons:  # pesannya sudah lama, jadi isinya tidak ikut dikirim
        return [note]
    for [button] in buttons:
        if button["callback_data"][1:] == place_id:
            button |= stop_button(button["text"].removeprefix(MARK), place_id, chosen=add)
    return [note, {"method": "editMessageReplyMarkup", "chat_id": chat_id,
                   "message_id": sent["message_id"], "reply_markup": {"inline_keyboard": buttons}}]


def stop_buttons(conn, state, place_ids: list[str], chosen: list[str]) -> list[list[dict]]:
    """Satu tombol untuk tiap halte. Kalau ada nama yang kembar, rutenya ikut ditulis."""
    names = [state.places.names.get(place_id, place_id) for place_id in place_ids]
    routes = routes_at(conn, state, place_ids)
    return [
        [stop_button(
            name if names.count(name) == 1 else
            f"{name} ({', '.join(route.route_id for route in routes[place_id])})",
            place_id, place_id in chosen)]
        for name, place_id in zip(names, place_ids, strict=True)
    ]


def stop_button(label: str, place_id: str, chosen: bool) -> dict:
    """Tanda di depan ID-nya adalah yang terjadi kalau ditekan: + ditambahkan, - dihapus."""
    return {"text": MARK + label if chosen else label,
            "callback_data": ("-" if chosen else "+") + place_id}


def followed(conn, chat_id: int) -> list[str]:
    """Halte pilihan satu orang, mulai dari yang pertama dipilih."""
    return [row.place_id for row in conn.execute(
        "SELECT place_id FROM follows WHERE chat_id = %s ORDER BY followed_at, place_id", [chat_id])]


def follow(conn, chat_id: int, place_id: str) -> bool:
    """Tambahkan satu halte. False kalau pilihannya sudah penuh."""
    chosen = followed(conn, chat_id)
    if place_id not in chosen and len(chosen) >= MAX_STOPS:
        return False
    conn.execute("INSERT INTO follows (chat_id, place_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                 [chat_id, place_id])
    return True


def forget(conn, chat_id: int) -> None:
    conn.execute("DELETE FROM follows WHERE chat_id = %s", [chat_id])

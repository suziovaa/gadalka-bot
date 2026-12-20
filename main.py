"""Бэкенд мини-аппа «Кто ты в 2027»: бот + небольшой API для шеринга и оплаты звёздами.

Переменные окружения (задаются на Railway):
  BOT_TOKEN     токен из @BotFather
  BOT_USERNAME  username бота без @, например predskazanie2027_bot
  APP_NAME      короткое имя мини-аппа из /newapp, например app
  WEBAPP_URL    адрес сайта с index.html, например https://anna.github.io/tg2027/
  GIFT_PRICE    цена подарка в звёздах (по умолчанию 50)
  DB_PATH       путь к файлу базы (по умолчанию gifts.db)
"""
import asyncio
import json
import logging
import os
import random
import sqlite3
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQueryResultPhoto,
    LabeledPrice,
    MenuButtonWebApp,
    Message,
    PreCheckoutQuery,
    WebAppInfo,
)
from aiogram.utils.web_app import safe_parse_webapp_init_data
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("tg2027")

BOT_TOKEN = os.environ["BOT_TOKEN"]
BOT_USERNAME = os.environ["BOT_USERNAME"].lstrip("@")
APP_NAME = os.environ.get("APP_NAME", "app")
WEBAPP_URL = os.environ["WEBAPP_URL"].rstrip("/") + "/"
GIFT_PRICE = int(os.environ.get("GIFT_PRICE", "50"))
DB_PATH = os.environ.get("DB_PATH", "gifts.db")
# Кто может смотреть /stats: Telegram id через запятую (узнать свой — командой /myid)
ADMIN_IDS = {int(x) for x in os.environ.get("ADMIN_IDS", "").replace(" ", "").split(",") if x.isdigit()}
# Промокоды: PROMO_CODES="MANDARIN=0:0:10,FRIENDS=25" → код=цена[:лимит на всех (0 — без лимита)[:раз на одного человека (по умолчанию 1)]]
PROMO = {}
_raw = os.environ.get("PROMO_CODES", "").strip()
if _raw.upper().startswith("PROMO_CODES="):
    _raw = _raw.split("=", 1)[1]
for _item in _raw.replace(";", ",").split(","):
    try:
        _code, _rest = _item.split("=", 1)
        _parts = [p.strip() for p in _rest.split(":")]
        _price = int(_parts[0])
        _total = int(_parts[1]) if len(_parts) > 1 and _parts[1] else 0
        _per_user = int(_parts[2]) if len(_parts) > 2 and _parts[2] else 1
        PROMO[_code.strip().upper()] = (_price, _total, _per_user)
    except ValueError:
        if _item.strip():
            logging.warning("skip bad promo entry: %r", _item)
logging.info("promo codes loaded: %s", list(PROMO))

CHARS = json.loads((Path(__file__).parent / "characters.json").read_text(encoding="utf-8"))

bot = Bot(BOT_TOKEN)
dp = Dispatcher()


# ---------- база подарков ----------
def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with db() as con:
        con.execute(
            """create table if not exists gifts(
                id text primary key, sender integer, name text, char integer,
                wish text, pred integer, paid integer default 0,
                charge_id text, created text)"""
        )
        cols = [r[1] for r in con.execute("pragma table_info(gifts)")]
        if "promo" not in cols:
            con.execute("alter table gifts add column promo text")
        con.execute("create table if not exists promo_uses(code text, user integer, gift text)")
        con.execute("create table if not exists events(ts text, user integer, event text, data text)")


def log_event(user, event, data=""):
    with db() as con:
        con.execute("insert into events values(?,?,?,?)",
                    (datetime.now(timezone.utc).isoformat(), user, event, str(data)[:200]))


def get_gift(gid):
    with db() as con:
        return con.execute("select * from gifts where id=?", (gid,)).fetchone()


# ---------- помощники ----------
def app_link(param: str) -> str:
    return f"https://t.me/{BOT_USERNAME}/{APP_NAME}?startapp={param}"


def card_url(char: int) -> str:
    return f"{WEBAPP_URL}cards/c{char}.jpg"


def button(text: str, url: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=text, url=url)]])


def check_init_data(init_data: str):
    try:
        return safe_parse_webapp_init_data(BOT_TOKEN, init_data)
    except ValueError:
        raise HTTPException(401, "bad init data")


def check_char(char: int):
    if not 0 <= char < len(CHARS):
        raise HTTPException(400, "bad character")


async def prepare(user_id: int, char: int, caption: str, btn_text: str, btn_url: str) -> str:
    result = InlineQueryResultPhoto(
        id=uuid.uuid4().hex,
        photo_url=card_url(char),
        thumbnail_url=card_url(char),
        caption=caption,
        reply_markup=button(btn_text, btn_url),
    )
    prepared = await bot.save_prepared_inline_message(
        user_id=user_id,
        result=result,
        allow_user_chats=True,
        allow_group_chats=True,
        allow_channel_chats=True,
    )
    return prepared.id


# ---------- бот ----------
@dp.message(CommandStart())
async def start(m: Message):
    await m.answer(
        "Я Гадалка Мандаринка 🍊 Выбери 3 слова про свой 2026 — и я нагадаю, каким новогодним персонажем ты будешь в 2027.",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="Узнать, кто я в 2027", web_app=WebAppInfo(url=WEBAPP_URL))]]
        ),
    )


@dp.message(Command("paysupport"))
async def paysupport(m: Message):
    # Telegram требует от ботов с оплатой звёздами команду поддержки
    await m.answer("Если с оплатой что-то пошло не так, напиши сюда, что случилось, — разберёмся и вернём звёзды.")


@dp.message(Command("myid"))
async def myid(m: Message):
    await m.answer(f"Твой Telegram id: {m.from_user.id}")


FUNNEL = [("open", "Открыли мини-апп"), ("words", "Выбрали 3 слова"), ("share", "Нажали «Поделиться»"),
          ("story", "Нажали «В сторис»"), ("gift_open", "Открыли «Назначить другу»"),
          ("gift_pay", "Нажали «Отправить» в подарке"), ("paid", "Оплатили звёздами")]
DOORS = [("wallpaper", "Обои-талисман"), ("stickers", "Стикерпак"), ("company", "Гадание для компании")]


def stats_text(since=None):
    where, args = ("where ts >= ?", (since,)) if since else ("", ())
    with db() as con:
        def users(ev, extra=""):
            return con.execute(f"select count(distinct user) from events {where + (' and ' if where else 'where ')}event=? {extra}",
                               args + (ev,)).fetchone()[0]
        lines = [f"{label}: {users(ev)}" for ev, label in FUNNEL]
        stars = con.execute(f"select coalesce(sum(cast(data as integer)),0) from events {where + (' and ' if where else 'where ')}event='paid'", args).fetchone()[0]
        lines.append(f"Звёзд получено: {stars}")
        lines.append("")
        lines.append("Фейковые двери (нажали / просят сообщить):")
        for key, label in DOORS:
            clicks = users("door", f"and data='{key}'")
            notify = users("door_notify", f"and data='{key}'")
            lines.append(f"  {label}: {clicks} / {notify}")
        top = con.execute(f"select data, count(*) c from events {where + (' and ' if where else 'where ')}event='result' group by data order by c desc limit 5", args).fetchall()
        src = con.execute(f"select case when data like 'r\\_%' escape '\\' or data like 'g\\_%' escape '\\' then 'от друзей (поделились)' when data='' then 'напрямую / из бота' else data end s, count(distinct user) c from events {where + (' and ' if where else 'where ')}event='open' group by s order by c desc limit 12", args).fetchall()
    if src:
        lines.append("")
        lines.append("Откуда пришли (по меткам ссылки):")
        lines += [f"  {r['s']}: {r['c']}" for r in src]
    if top:
        lines.append("")
        lines.append("Чаще всего выпадает:")
        lines += [f"  {CHARS[int(r['data'])]['name'] if r['data'].isdigit() and int(r['data']) < len(CHARS) else r['data']}: {r['c']}" for r in top]
    return "\n".join(lines)


@dp.message(Command("stats"))
async def stats(m: Message):
    if m.from_user.id not in ADMIN_IDS:
        return
    day = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    await m.answer("📊 За последние 24 часа (уникальные люди)\n\n" + stats_text(day)
                   + "\n\n— — —\n\n📈 За всё время\n\n" + stats_text())


@dp.pre_checkout_query()
async def pre_checkout(q: PreCheckoutQuery):
    gid = q.invoice_payload.removeprefix("gift:")
    g = get_gift(gid)
    ok = bool(g) and not g["paid"]
    await q.answer(ok=ok, error_message=None if ok else "Этот подарок уже оплачен или не найден.")


@dp.message(F.successful_payment)
async def paid(m: Message):
    sp = m.successful_payment
    gid = sp.invoice_payload.removeprefix("gift:")
    with db() as con:
        con.execute(
            "update gifts set paid=1, charge_id=? where id=?",
            (sp.telegram_payment_charge_id, gid),
        )
        g = con.execute("select sender, promo from gifts where id=?", (gid,)).fetchone()
        if g and g["promo"]:
            con.execute("insert into promo_uses values(?,?,?)", (g["promo"], g["sender"], gid))
    log_event(m.from_user.id, "paid", sp.total_amount)
    await m.answer("Оплачено! Вернись в мини-апп и выбери, кому отправить сюрприз.")


@dp.message(F.refunded_payment)
async def refunded(m: Message):
    gid = m.refunded_payment.invoice_payload.removeprefix("gift:")
    with db() as con:
        con.execute("update gifts set paid=0 where id=?", (gid,))


# ---------- API для мини-аппа ----------
class ShareIn(BaseModel):
    init_data: str
    char: int
    pred: int = Field(ge=0, le=2)


class InvoiceIn(BaseModel):
    init_data: str
    char: int
    name: str = Field(default="", max_length=40)
    wish: str = Field(default="", max_length=300)
    promo: str = Field(default="", max_length=40)


class EventIn(BaseModel):
    init_data: str
    event: str = Field(max_length=30)
    data: str = Field(default="", max_length=100)


ALLOWED_EVENTS = {"open", "words", "result", "share", "story", "again", "gift_open", "gift_pay", "door", "door_notify"}


class GiftShareIn(BaseModel):
    init_data: str
    gift_id: str


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    try:
        # Кнопка слева от поля ввода: сразу открывает мини-апп
        await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(text="🔮 Погадать", web_app=WebAppInfo(url=WEBAPP_URL)))
    except Exception as e:
        log.warning("menu button not set: %s", e)
    task = asyncio.create_task(dp.start_polling(bot, handle_signals=False))
    yield
    task.cancel()
    await bot.session.close()


app = FastAPI(lifespan=lifespan)
_origin = urlparse(WEBAPP_URL)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[f"{_origin.scheme}://{_origin.netloc}"],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


@app.get("/")
async def health():
    return {"ok": True}


@app.post("/api/event")
async def api_event(body: EventIn):
    if body.event not in ALLOWED_EVENTS:
        raise HTTPException(400, "unknown event")
    data = check_init_data(body.init_data)
    log_event(data.user.id, body.event, body.data)
    return {"ok": True}


@app.post("/api/share")
async def api_share(body: ShareIn):
    data = check_init_data(body.init_data)
    check_char(body.char)
    c = CHARS[body.char]
    caption = f"Гадалка Мандаринка нагадала: в 2027 я — {c['name']}!\n\n{c['predictions'][body.pred]}\n\nА кто ты?"
    pid = await prepare(data.user.id, body.char, caption, "Узнать, кто я в 2027", app_link(f"r_{data.user.id}"))
    return {"id": pid}


@app.post("/api/invoice")
async def api_invoice(body: InvoiceIn):
    data = check_init_data(body.init_data)
    check_char(body.char)
    price, code = GIFT_PRICE, body.promo.strip().upper()
    if code:
        if code not in PROMO:
            raise HTTPException(400, "Такого промокода нет")
        price, total, per_user = PROMO[code]
        with db() as con:
            mine = con.execute("select count(*) from promo_uses where code=? and user=?", (code, data.user.id)).fetchone()[0]
            if mine >= per_user:
                raise HTTPException(400, "Ты уже использовал(а) этот промокод" if per_user == 1 else f"По этому промокоду у тебя уже {per_user} отправок — это максимум")
            if total and con.execute("select count(*) from promo_uses where code=?", (code,)).fetchone()[0] >= total:
                raise HTTPException(400, "Промокод закончился")
    gid = uuid.uuid4().hex[:12]
    free = price <= 0
    with db() as con:
        con.execute(
            "insert into gifts(id, sender, name, char, wish, pred, created, promo, paid) values(?,?,?,?,?,?,?,?,?)",
            (gid, data.user.id, body.name.strip(), body.char, body.wish.strip(),
             random.randrange(3), datetime.now(timezone.utc).isoformat(), code or None, int(free)),
        )
        if free:
            con.execute("insert into promo_uses values(?,?,?)", (code, data.user.id, gid))
    if free:
        return {"free": True, "gift_id": gid}
    link = await bot.create_invoice_link(
        title="Гадалка Мандаринка: персонаж для друга",
        description=f"Назначить другу персонажа «{CHARS[body.char]['name']}» с твоим пожеланием",
        payload=f"gift:{gid}",
        currency="XTR",
        prices=[LabeledPrice(label="Сюрприз-предсказание", amount=price)],
    )
    return {"link": link, "gift_id": gid}


@app.post("/api/gift_share")
async def api_gift_share(body: GiftShareIn):
    data = check_init_data(body.init_data)
    g = get_gift(body.gift_id)
    if not g or g["sender"] != data.user.id:
        raise HTTPException(404, "gift not found")
    # Сообщение об оплате может прийти боту на пару секунд позже, чем мини-апп узнает о ней
    for _ in range(20):
        if g["paid"]:
            break
        await asyncio.sleep(0.5)
        g = get_gift(body.gift_id)
    if not g["paid"]:
        raise HTTPException(402, "not paid yet")
    c = CHARS[g["char"]]
    lead = f"{g['name']}, Гадалка Мандаринка нагадала:" if g["name"] else "Гадалка Мандаринка нагадала:"
    caption = f"{lead} в 2027 ты — {c['name']}!\n\n{c['predictions'][g['pred']]}"
    if g["wish"]:
        caption += f"\n\nПожелание: {g['wish']}"
    pid = await prepare(data.user.id, g["char"], caption, "А кто я на самом деле?", app_link(f"g_{g['id']}"))
    return {"id": pid, "char": g["char"], "pred": g["pred"], "name": g["name"], "wish": g["wish"]}


@app.get("/api/gift/{gid}")
async def api_gift(gid: str):
    g = get_gift(gid)
    if not g or not g["paid"]:
        raise HTTPException(404, "gift not found")
    return {"char": g["char"], "pred": g["pred"], "name": g["name"], "wish": g["wish"]}

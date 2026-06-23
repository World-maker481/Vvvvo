import asyncio
import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Optional

from aiogram import Bot, Dispatcher, Router, F
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    Message, ReplyKeyboardMarkup, KeyboardButton,
    ReplyKeyboardRemove
)

# ─── конфигурация ───────────────────────────────────────────────────────────

TOKEN = "8909081671:AAHdd1631_w1OWfgArqWplmVi0zj1lMdG4U"
CREATOR_ID = 8792502279  # Telegram ID создателя

IMAGE_SERVER_START = "assets/server_start.jpg"
IMAGE_ARREST       = "assets/arrest.jpg"
IMAGE_PROFILE      = "assets/profile.jpg"

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

# ─── база данных ────────────────────────────────────────────────────────────

DB = "rp_database.db"

@contextmanager
def db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()

def init_db():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS players (
            tg_id       INTEGER PRIMARY KEY,
            username    TEXT,
            game_nick   TEXT,
            role        TEXT DEFAULT 'player',
            balance     INTEGER DEFAULT 0,
            banned      INTEGER DEFAULT 0,
            rp_suspended INTEGER DEFAULT 0,
            registered_at TEXT
        );

        CREATE TABLE IF NOT EXISTS sessions (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            name        TEXT,
            password    TEXT,
            region      TEXT,
            active      INTEGER DEFAULT 1,
            started_at  TEXT
        );

        CREATE TABLE IF NOT EXISTS session_members (
            session_id  INTEGER,
            tg_id       INTEGER,
            joined_at   TEXT,
            PRIMARY KEY (session_id, tg_id)
        );

        CREATE TABLE IF NOT EXISTS businesses (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id    INTEGER,
            name        TEXT,
            income      INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS property (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id    INTEGER,
            type        TEXT,
            name        TEXT,
            price       INTEGER,
            tax         INTEGER DEFAULT 0,
            seized      INTEGER DEFAULT 0,
            spawnable   INTEGER DEFAULT 1
        );

        CREATE TABLE IF NOT EXISTS bank_deposits (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id    INTEGER,
            amount      INTEGER,
            rate        REAL DEFAULT 0.05,
            created_at  TEXT,
            matures_at  TEXT
        );

        CREATE TABLE IF NOT EXISTS loans (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            borrower_id INTEGER,
            amount      INTEGER,
            due_date    TEXT,
            repaid      INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS taxes (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            player_id   INTEGER,
            amount      INTEGER,
            due_date    TEXT,
            paid        INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS reports (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            sender_id   INTEGER,
            text        TEXT,
            status      TEXT DEFAULT 'open',
            created_at  TEXT
        );

        CREATE TABLE IF NOT EXISTS criminal_cases (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            player_id   INTEGER,
            reason      TEXT,
            opened_at   TEXT,
            closed      INTEGER DEFAULT 0
        );
        """)

# ─── утилиты ────────────────────────────────────────────────────────────────

def get_player(tg_id: int) -> Optional[sqlite3.Row]:
    with db() as c:
        return c.execute("SELECT * FROM players WHERE tg_id=?", (tg_id,)).fetchone()

def get_role(tg_id: int) -> str:
    if tg_id == CREATOR_ID:
        return "creator"
    p = get_player(tg_id)
    return p["role"] if p else "none"

def active_session() -> Optional[sqlite3.Row]:
    with db() as c:
        return c.execute("SELECT * FROM sessions WHERE active=1 ORDER BY id DESC LIMIT 1").fetchone()

def admins_by_role(role: str) -> list:
    with db() as c:
        return c.execute("SELECT tg_id FROM players WHERE role=?", (role,)).fetchall()

async def broadcast(bot: Bot, text: str, exclude_banned=True, reply_markup=None):
    with db() as c:
        q = "SELECT tg_id FROM players WHERE 1=1"
        if exclude_banned:
            q += " AND banned=0 AND rp_suspended=0"
        rows = c.execute(q).fetchall()
    for row in rows:
        try:
            await bot.send_message(row["tg_id"], text, reply_markup=reply_markup)
        except Exception:
            pass

# ─── клавиатуры ─────────────────────────────────────────────────────────────

def kb_player() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[
        [KeyboardButton(text="👤 Профиль"), KeyboardButton(text="🏦 Банк")],
        [KeyboardButton(text="🏠 Имущество"), KeyboardButton(text="💼 Бизнес")],
        [KeyboardButton(text="📢 Репорт/Жалоба"), KeyboardButton(text="📋 Правила")],
    ])

def kb_jr_admin() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[
        [KeyboardButton(text="👤 Профиль"), KeyboardButton(text="🛡 Модерация")],
        [KeyboardButton(text="📩 Входящие репорты"), KeyboardButton(text="📋 Правила")],
    ])

def kb_sr_admin() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[
        [KeyboardButton(text="👤 Профиль"), KeyboardButton(text="💰 Выдать деньги")],
        [KeyboardButton(text="🎭 Назначить роль"), KeyboardButton(text="👮 Назначить Мл.Админа")],
        [KeyboardButton(text="📩 Входящие репорты"), KeyboardButton(text="📋 Правила")],
    ])

def kb_creator() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[
        [KeyboardButton(text="🚀 Запустить сервер"), KeyboardButton(text="🔴 Завершить сессию")],
        [KeyboardButton(text="👥 Проверить игроков"), KeyboardButton(text="💵 Выдать за бизнес")],
        [KeyboardButton(text="👤 Профиль"), KeyboardButton(text="🏦 Банк")],
        [KeyboardButton(text="🔧 Управление"), KeyboardButton(text="📢 Рассылка")],
    ])

def kb_connect() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[
        [KeyboardButton(text="🔌 Подключиться")],
        [KeyboardButton(text="👤 Профиль"), KeyboardButton(text="🏦 Банк")],
    ])

def kb_business_eval() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[
        [KeyboardButton(text="✅ Хорошо"), KeyboardButton(text="⚠️ Плохо"), KeyboardButton(text="❌ Не работал")],
        [KeyboardButton(text="↩️ Отмена")],
    ])

def kb_cancel() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[
        [KeyboardButton(text="↩️ Отмена")]
    ])

def role_kb(role: str, tg_id: int) -> ReplyKeyboardMarkup:
    if tg_id == CREATOR_ID:
        return kb_creator()
    if role == "sr_admin":
        return kb_sr_admin()
    if role == "jr_admin":
        return kb_jr_admin()
    return kb_player()

# ─── FSM ────────────────────────────────────────────────────────────────────

class Reg(StatesGroup):
    nick = State()

class LaunchServer(StatesGroup):
    name   = State()
    passwd = State()
    region = State()

class SendMoney(StatesGroup):
    target   = State()
    amount   = State()

class AssignRole(StatesGroup):
    target = State()
    role   = State()

class ReportFSM(StatesGroup):
    text = State()

class ReportReply(StatesGroup):
    report_id = State()
    text      = State()

class Broadcast(StatesGroup):
    text = State()

class Deposit(StatesGroup):
    amount = State()

class LoanFSM(StatesGroup):
    amount = State()

class BusinessEval(StatesGroup):
    waiting = State()

class AddProperty(StatesGroup):
    ptype  = State()
    name   = State()
    price  = State()
    tax    = State()
    owner  = State()

class SuspendFSM(StatesGroup):
    target = State()
    reason = State()

# ─── роутеры ────────────────────────────────────────────────────────────────

router = Router()

# ─── старт / регистрация ────────────────────────────────────────────────────

@router.message(Command("start"))
async def cmd_start(msg: Message, state: FSMContext):
    await state.clear()
    p = get_player(msg.from_user.id)
    if p:
        role = get_role(msg.from_user.id)
        await msg.answer("С возвращением!", reply_markup=role_kb(role, msg.from_user.id))
        return

    if msg.from_user.id == CREATOR_ID:
        with db() as c:
            c.execute("""
                INSERT OR IGNORE INTO players (tg_id, username, game_nick, role, registered_at)
                VALUES (?,?,?,?,?)
            """, (CREATOR_ID, msg.from_user.username or "", "Создатель", "creator", datetime.now().isoformat()))
        await msg.answer("Создатель зарегистрирован.", reply_markup=kb_creator())
        return

    await msg.answer(
        "Добро пожаловать в SSB2 RP!\n\nВведи свой игровой ник в Simple Sandbox 2:",
        reply_markup=ReplyKeyboardRemove()
    )
    await state.set_state(Reg.nick)

@router.message(StateFilter(Reg.nick))
async def reg_nick(msg: Message, state: FSMContext):
    nick = msg.text.strip()
    uname = msg.from_user.username or f"id{msg.from_user.id}"
    with db() as c:
        c.execute("""
            INSERT OR IGNORE INTO players (tg_id, username, game_nick, registered_at)
            VALUES (?,?,?,?)
        """, (msg.from_user.id, uname, nick, datetime.now().isoformat()))
    await state.clear()
    await msg.answer(
        f"✅ Зарегистрирован как @{uname} → {nick}",
        reply_markup=kb_player()
    )

# ─── профиль ────────────────────────────────────────────────────────────────

@router.message(F.text == "👤 Профиль")
async def profile(msg: Message):
    p = get_player(msg.from_user.id)
    if not p:
        await msg.answer("Ты не зарегистрирован. /start")
        return

    with db() as c:
        props = c.execute("SELECT * FROM property WHERE owner_id=? AND seized=0", (p["tg_id"],)).fetchall()
        biz   = c.execute("SELECT * FROM businesses WHERE owner_id=?", (p["tg_id"],)).fetchall()
        loans = c.execute("SELECT SUM(amount) as s FROM loans WHERE borrower_id=? AND repaid=0", (p["tg_id"],)).fetchone()
        taxes = c.execute("SELECT SUM(amount) as s FROM taxes WHERE player_id=? AND paid=0", (p["tg_id"],)).fetchone()

    role_labels = {
        "creator": "👑 Создатель", "sr_admin": "🔑 Гл. Администратор",
        "jr_admin": "🛡 Мл. Администратор", "player": "🎮 Игрок"
    }
    text = (
        f"👤 @{p['username']} — {p['game_nick']}\n"
        f"Роль: {role_labels.get(p['role'], p['role'])}\n"
        f"💰 Баланс: ${p['balance']}\n"
        f"📦 Долги: ${loans['s'] or 0}\n"
        f"🏛 Налоги: ${taxes['s'] or 0}\n"
        f"{'🔴 ЗАБАНЕН' if p['banned'] else ''}"
        f"{'⏸ Отстранён от РП' if p['rp_suspended'] else ''}\n\n"
    )
    if props:
        text += "🏠 Имущество:\n" + "\n".join(f"  • {r['name']} ({r['type']})" for r in props) + "\n"
    if biz:
        text += "💼 Бизнес:\n" + "\n".join(f"  • {b['name']} (доход ${b['income']})" for b in biz) + "\n"

    try:
        await msg.answer_photo(photo=open(IMAGE_PROFILE, "rb"), caption=text)
    except Exception:
        await msg.answer(text)

# ─── сервер — запуск (Создатель) ────────────────────────────────────────────

@router.message(F.text == "🚀 Запустить сервер")
async def launch_start(msg: Message, state: FSMContext):
    if get_role(msg.from_user.id) != "creator":
        return
    sess = active_session()
    if sess:
        await msg.answer("Уже есть активная сессия. Сначала заверши её.")
        return
    await msg.answer("Название сервера:", reply_markup=kb_cancel())
    await state.set_state(LaunchServer.name)

@router.message(StateFilter(LaunchServer.name))
async def launch_name(msg: Message, state: FSMContext):
    if msg.text == "↩️ Отмена":
        await state.clear()
        await msg.answer("Отменено.", reply_markup=kb_creator())
        return
    await state.update_data(name=msg.text.strip())
    await msg.answer("Пароль сервера:")
    await state.set_state(LaunchServer.passwd)

@router.message(StateFilter(LaunchServer.passwd))
async def launch_passwd(msg: Message, state: FSMContext):
    await state.update_data(passwd=msg.text.strip())
    await msg.answer("Регион:")
    await state.set_state(LaunchServer.region)

@router.message(StateFilter(LaunchServer.region))
async def launch_region(msg: Message, state: FSMContext):
    data = await state.get_data()
    await state.clear()
    with db() as c:
        c.execute(
            "INSERT INTO sessions (name, password, region, started_at) VALUES (?,?,?,?)",
            (data["name"], data["passwd"], msg.text.strip(), datetime.now().isoformat())
        )
    bot: Bot = msg.bot
    note = f"🚀 Сервер запущен!\n🌐 {data['name']} | Регион: {msg.text.strip()}\n\nНажми «Подключиться», чтобы получить пароль."
    try:
        await msg.answer_photo(photo=open(IMAGE_SERVER_START, "rb"), caption=note, reply_markup=kb_creator())
    except Exception:
        await msg.answer(note, reply_markup=kb_creator())
    await broadcast(bot, note, reply_markup=kb_connect())

# ─── подключение игрока к сессии ────────────────────────────────────────────

@router.message(F.text == "🔌 Подключиться")
async def connect_session(msg: Message):
    p = get_player(msg.from_user.id)
    if not p:
        await msg.answer("Сначала зарегистрируйся. /start")
        return
    sess = active_session()
    if not sess:
        await msg.answer("Нет активной сессии.")
        return
    with db() as c:
        c.execute(
            "INSERT OR IGNORE INTO session_members (session_id, tg_id, joined_at) VALUES (?,?,?)",
            (sess["id"], msg.from_user.id, datetime.now().isoformat())
        )
    await msg.answer(
        f"🔑 Пароль: {sess['password']}\n🌐 Регион: {sess['region']}\n\nУдачной игры!"
    )
    log_text = f"📍 @{p['username']} ({p['game_nick']}) подключился к сессии."
    try:
        await msg.bot.send_message(CREATOR_ID, log_text)
    except Exception:
        pass

# ─── завершение сессии ──────────────────────────────────────────────────────

@router.message(F.text == "🔴 Завершить сессию")
async def end_session(msg: Message):
    if get_role(msg.from_user.id) != "creator":
        return
    sess = active_session()
    if not sess:
        await msg.answer("Нет активной сессии.")
        return
    with db() as c:
        c.execute("UPDATE sessions SET active=0 WHERE id=?", (sess["id"],))
    await msg.answer("Сессия завершена. Не забудь выдать деньги за бизнес.", reply_markup=kb_creator())

# ─── проверить игроков ──────────────────────────────────────────────────────

@router.message(F.text == "👥 Проверить игроков")
async def check_players(msg: Message):
    if get_role(msg.from_user.id) != "creator":
        return
    sess = active_session()
    with db() as c:
        players = c.execute("SELECT * FROM players").fetchall()
        online = set()
        if sess:
            rows = c.execute(
                "SELECT tg_id FROM session_members WHERE session_id=?", (sess["id"],)
            ).fetchall()
            online = {r["tg_id"] for r in rows}

    lines = []
    for p in players:
        status = "🟢" if p["tg_id"] in online else "⚫"
        banned = "🔴БАН" if p["banned"] else ("⏸" if p["rp_suspended"] else "")
        lines.append(f"{status} @{p['username']} → {p['game_nick']} {banned}")

    text = "👥 Игроки:\n" + "\n".join(lines) if lines else "Нет зарегистрированных игроков."
    await msg.answer(text)

# ─── оценка бизнеса ─────────────────────────────────────────────────────────

@router.message(F.text == "💵 Выдать за бизнес")
async def biz_eval_start(msg: Message, state: FSMContext):
    if get_role(msg.from_user.id) != "creator":
        return
    await msg.answer("Оцени работу бизнеса за сессию:", reply_markup=kb_business_eval())
    await state.set_state(BusinessEval.waiting)

@router.message(StateFilter(BusinessEval.waiting))
async def biz_eval_apply(msg: Message, state: FSMContext):
    choice = msg.text
    if choice == "↩️ Отмена":
        await state.clear()
        await msg.answer("Отменено.", reply_markup=kb_creator())
        return

    multiplier = {"✅ Хорошо": 1.0, "⚠️ Плохо": 0.5, "❌ Не работал": 0.0}.get(choice)
    if multiplier is None:
        return

    with db() as c:
        businesses = c.execute("SELECT * FROM businesses").fetchall()
        for biz in businesses:
            payout = int(biz["income"] * multiplier)
            if multiplier == 0:
                tax = int(biz["income"] * 0.1)
                c.execute("UPDATE players SET balance = balance - ? WHERE tg_id=?", (tax, biz["owner_id"]))
            else:
                c.execute("UPDATE players SET balance = balance + ? WHERE tg_id=?", (payout, biz["owner_id"]))

    labels = {"✅ Хорошо": "Полная выплата", "⚠️ Плохо": "50%", "❌ Не работал": "0% + налог за простой"}
    await state.clear()
    await msg.answer(f"✅ Бизнес оценён: {labels[choice]}. Начисления выполнены.", reply_markup=kb_creator())

# ─── банк ───────────────────────────────────────────────────────────────────

@router.message(F.text == "🏦 Банк")
async def bank_menu(msg: Message):
    p = get_player(msg.from_user.id)
    if not p:
        await msg.answer("Ты не зарегистрирован.")
        return
    with db() as c:
        deps = c.execute("SELECT SUM(amount) as s FROM bank_deposits WHERE owner_id=?", (p["tg_id"],)).fetchone()
        loans = c.execute("SELECT * FROM loans WHERE borrower_id=? AND repaid=0", (p["tg_id"],)).fetchall()
        taxes = c.execute("SELECT * FROM taxes WHERE player_id=? AND paid=0", (p["tg_id"],)).fetchall()

    text = (
        f"🏦 Банк @{p['username']}\n"
        f"💰 Наличные: ${p['balance']}\n"
        f"📈 Вклады: ${deps['s'] or 0}\n\n"
    )
    if loans:
        text += "📋 Кредиты:\n" + "\n".join(
            f"  • ${l['amount']} до {l['due_date']}" for l in loans
        ) + "\n"
    if taxes:
        text += "🏛 Налоги к оплате:\n" + "\n".join(
            f"  • ${t['amount']} (до {t['due_date']})" for t in taxes
        ) + "\n"

    kb = ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[
        [KeyboardButton(text="📈 Открыть вклад"), KeyboardButton(text="💳 Взять кредит")],
        [KeyboardButton(text="🏛 Оплатить налог"), KeyboardButton(text="💸 Погасить кредит")],
        [KeyboardButton(text="↩️ Назад")],
    ])
    await msg.answer(text, reply_markup=kb)

@router.message(F.text == "📈 Открыть вклад")
async def deposit_start(msg: Message, state: FSMContext):
    p = get_player(msg.from_user.id)
    if not p:
        return
    await msg.answer(f"Твой баланс: ${p['balance']}\nСколько положить во вклад (5% в месяц)?", reply_markup=kb_cancel())
    await state.set_state(Deposit.amount)

@router.message(StateFilter(Deposit.amount))
async def deposit_confirm(msg: Message, state: FSMContext):
    if msg.text == "↩️ Отмена":
        await state.clear()
        await msg.answer("Отменено.", reply_markup=role_kb(get_role(msg.from_user.id), msg.from_user.id))
        return
    try:
        amount = int(msg.text.strip())
    except ValueError:
        await msg.answer("Введи число.")
        return
    p = get_player(msg.from_user.id)
    if amount <= 0 or amount > p["balance"]:
        await msg.answer("Недостаточно средств.")
        return
    matures = (datetime.now() + timedelta(days=30)).date().isoformat()
    with db() as c:
        c.execute("UPDATE players SET balance=balance-? WHERE tg_id=?", (amount, msg.from_user.id))
        c.execute(
            "INSERT INTO bank_deposits (owner_id, amount, created_at, matures_at) VALUES (?,?,?,?)",
            (msg.from_user.id, amount, datetime.now().isoformat(), matures)
        )
    await state.clear()
    await msg.answer(f"✅ Вклад ${amount} открыт до {matures}.", reply_markup=role_kb(get_role(msg.from_user.id), msg.from_user.id))

@router.message(F.text == "💳 Взять кредит")
async def loan_start(msg: Message, state: FSMContext):
    await msg.answer("Сумму кредита (срок 7 дней, возврат +20%):", reply_markup=kb_cancel())
    await state.set_state(LoanFSM.amount)

@router.message(StateFilter(LoanFSM.amount))
async def loan_confirm(msg: Message, state: FSMContext):
    if msg.text == "↩️ Отмена":
        await state.clear()
        await msg.answer("Отменено.", reply_markup=role_kb(get_role(msg.from_user.id), msg.from_user.id))
        return
    try:
        amount = int(msg.text.strip())
    except ValueError:
        await msg.answer("Введи число.")
        return
    due = (datetime.now() + timedelta(days=7)).date().isoformat()
    repay = int(amount * 1.2)
    with db() as c:
        c.execute("UPDATE players SET balance=balance+? WHERE tg_id=?", (amount, msg.from_user.id))
        c.execute(
            "INSERT INTO loans (borrower_id, amount, due_date) VALUES (?,?,?)",
            (msg.from_user.id, repay, due)
        )
    await state.clear()
    await msg.answer(
        f"✅ Кредит ${amount} выдан.\nВернуть ${repay} до {due}.",
        reply_markup=role_kb(get_role(msg.from_user.id), msg.from_user.id)
    )

@router.message(F.text == "💸 Погасить кредит")
async def repay_loan(msg: Message):
    p = get_player(msg.from_user.id)
    if not p:
        return
    with db() as c:
        loan = c.execute(
            "SELECT * FROM loans WHERE borrower_id=? AND repaid=0 ORDER BY id LIMIT 1",
            (p["tg_id"],)
        ).fetchone()
        if not loan:
            await msg.answer("Нет активных кредитов.")
            return
        if p["balance"] < loan["amount"]:
            await msg.answer(f"Недостаточно средств. Нужно ${loan['amount']}.")
            return
        c.execute("UPDATE players SET balance=balance-? WHERE tg_id=?", (loan["amount"], p["tg_id"]))
        c.execute("UPDATE loans SET repaid=1 WHERE id=?", (loan["id"],))
    await msg.answer(f"✅ Кредит ${loan['amount']} погашен.")

@router.message(F.text == "🏛 Оплатить налог")
async def pay_tax(msg: Message):
    p = get_player(msg.from_user.id)
    if not p:
        return
    with db() as c:
        tax = c.execute(
            "SELECT * FROM taxes WHERE player_id=? AND paid=0 ORDER BY id LIMIT 1",
            (p["tg_id"],)
        ).fetchone()
        if not tax:
            await msg.answer("Нет неоплаченных налогов.")
            return
        if p["balance"] < tax["amount"]:
            await msg.answer(f"Не хватает средств. Налог: ${tax['amount']}.")
            return
        c.execute("UPDATE players SET balance=balance-? WHERE tg_id=?", (tax["amount"], p["tg_id"]))
        c.execute("UPDATE taxes SET paid=1 WHERE id=?", (tax["id"],))
    await msg.answer(f"✅ Налог ${tax['amount']} оплачен.")

@router.message(F.text == "↩️ Назад")
async def go_back(msg: Message):
    role = get_role(msg.from_user.id)
    await msg.answer("Главное меню:", reply_markup=role_kb(role, msg.from_user.id))

# ─── имущество ──────────────────────────────────────────────────────────────

@router.message(F.text == "🏠 Имущество")
async def property_menu(msg: Message):
    p = get_player(msg.from_user.id)
    if not p:
        return
    with db() as c:
        props = c.execute("SELECT * FROM property WHERE owner_id=? AND seized=0", (p["tg_id"],)).fetchall()
    if not props:
        await msg.answer("У тебя нет имущества.")
        return
    kb = ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[
        [KeyboardButton(text=f"🚗 Заспавнить: {pr['name']}")] for pr in props
    ] + [[KeyboardButton(text="↩️ Назад")]])
    text = "🏠 Твоё имущество:\n" + "\n".join(
        f"  • {pr['name']} ({pr['type']}) — налог ${pr['tax']}" for pr in props
    )
    await msg.answer(text, reply_markup=kb)

@router.message(F.text.startswith("🚗 Заспавнить: "))
async def spawn_request(msg: Message):
    p = get_player(msg.from_user.id)
    item_name = msg.text.replace("🚗 Заспавнить: ", "").strip()
    for admin in admins_by_role("sr_admin") + admins_by_role("jr_admin"):
        try:
            await msg.bot.send_message(
                admin["tg_id"],
                f"🚗 @{p['username']} ({p['game_nick']}) запрашивает спавн: {item_name}"
            )
        except Exception:
            pass
    await msg.answer("✅ Запрос на спавн отправлен администраторам.")

# ─── репорты ────────────────────────────────────────────────────────────────

@router.message(F.text == "📢 Репорт/Жалоба")
async def report_start(msg: Message, state: FSMContext):
    p = get_player(msg.from_user.id)
    if not p:
        return
    await msg.answer("Опиши проблему:", reply_markup=kb_cancel())
    await state.set_state(ReportFSM.text)

@router.message(StateFilter(ReportFSM.text))
async def report_send(msg: Message, state: FSMContext):
    if msg.text == "↩️ Отмена":
        await state.clear()
        await msg.answer("Отменено.", reply_markup=role_kb(get_role(msg.from_user.id), msg.from_user.id))
        return
    p = get_player(msg.from_user.id)
    with db() as c:
        cur = c.execute(
            "INSERT INTO reports (sender_id, text, created_at) VALUES (?,?,?)",
            (msg.from_user.id, msg.text.strip(), datetime.now().isoformat())
        )
        report_id = cur.lastrowid

    jr_admins = admins_by_role("jr_admin")
    if not jr_admins:
        jr_admins = admins_by_role("sr_admin")

    reply_kb = ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[
        [KeyboardButton(text=f"✍️ Ответить на репорт #{report_id}")],
        [KeyboardButton(text=f"📨 Переслать Гл.Админу #{report_id}")],
        [KeyboardButton(text="↩️ Назад")],
    ])
    for admin in jr_admins:
        try:
            await msg.bot.send_message(
                admin["tg_id"],
                f"📢 Репорт #{report_id} от @{p['username']} ({p['game_nick']}):\n\n{msg.text.strip()}",
                reply_markup=reply_kb
            )
        except Exception:
            pass

    await state.clear()
    await msg.answer("✅ Репорт отправлен.", reply_markup=role_kb(get_role(msg.from_user.id), msg.from_user.id))

@router.message(F.text.startswith("✍️ Ответить на репорт #"))
async def report_reply_start(msg: Message, state: FSMContext):
    rid = int(msg.text.split("#")[-1])
    await state.update_data(report_id=rid)
    await msg.answer(f"Введи ответ на репорт #{rid}:", reply_markup=kb_cancel())
    await state.set_state(ReportReply.text)

@router.message(StateFilter(ReportReply.text))
async def report_reply_send(msg: Message, state: FSMContext):
    if msg.text == "↩️ Отмена":
        await state.clear()
        await msg.answer("Отменено.", reply_markup=role_kb(get_role(msg.from_user.id), msg.from_user.id))
        return
    data = await state.get_data()
    rid = data["report_id"]
    with db() as c:
        rep = c.execute("SELECT * FROM reports WHERE id=?", (rid,)).fetchone()
        c.execute("UPDATE reports SET status='answered' WHERE id=?", (rid,))
    if rep:
        try:
            await msg.bot.send_message(
                rep["sender_id"],
                f"📩 Ответ по репорту #{rid}:\n\n{msg.text.strip()}"
            )
        except Exception:
            pass
    await state.clear()
    await msg.answer("✅ Ответ отправлен.", reply_markup=role_kb(get_role(msg.from_user.id), msg.from_user.id))

@router.message(F.text.startswith("📨 Переслать Гл.Админу #"))
async def forward_report(msg: Message):
    rid = int(msg.text.split("#")[-1])
    with db() as c:
        rep = c.execute("SELECT * FROM reports WHERE id=?", (rid,)).fetchone()
        sender = c.execute("SELECT * FROM players WHERE tg_id=?", (rep["sender_id"],)).fetchone() if rep else None
    for admin in admins_by_role("sr_admin"):
        try:
            await msg.bot.send_message(
                admin["tg_id"],
                f"📨 Переадресован репорт #{rid} от @{sender['username'] if sender else '?'}:\n\n{rep['text'] if rep else '—'}"
            )
        except Exception:
            pass
    await msg.answer("✅ Репорт переслан Главному администратору.")

# ─── 📩 входящие репорты ────────────────────────────────────────────────────

@router.message(F.text == "📩 Входящие репорты")
async def inbox_reports(msg: Message):
    role = get_role(msg.from_user.id)
    if role not in ("jr_admin", "sr_admin", "creator"):
        return
    with db() as c:
        reps = c.execute("SELECT r.*, p.username, p.game_nick FROM reports r LEFT JOIN players p ON r.sender_id=p.tg_id WHERE r.status='open' ORDER BY r.id DESC LIMIT 10").fetchall()
    if not reps:
        await msg.answer("Нет открытых репортов.")
        return
    text = "📩 Открытые репорты:\n\n"
    buttons = []
    for r in reps:
        text += f"#{r['id']} @{r['username']} ({r['game_nick']}):\n{r['text'][:80]}...\n\n"
        buttons.append([KeyboardButton(text=f"✍️ Ответить на репорт #{r['id']}")])
    buttons.append([KeyboardButton(text="↩️ Назад")])
    await msg.answer(text, reply_markup=ReplyKeyboardMarkup(resize_keyboard=True, keyboard=buttons))

# ─── модерация (Мл.Админ) ───────────────────────────────────────────────────

@router.message(F.text == "🛡 Модерация")
async def moderation_menu(msg: Message):
    role = get_role(msg.from_user.id)
    if role not in ("jr_admin", "sr_admin", "creator"):
        return
    kb = ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[
        [KeyboardButton(text="⏸ Отстранить от РП")],
        [KeyboardButton(text="▶️ Снять отстранение")],
        [KeyboardButton(text="↩️ Назад")],
    ])
    await msg.answer("🛡 Модерация:", reply_markup=kb)

@router.message(F.text == "⏸ Отстранить от РП")
async def suspend_start(msg: Message, state: FSMContext):
    role = get_role(msg.from_user.id)
    if role not in ("jr_admin", "sr_admin", "creator"):
        return
    await msg.answer("Введи @username игрока:", reply_markup=kb_cancel())
    await state.set_state(SuspendFSM.target)

@router.message(StateFilter(SuspendFSM.target))
async def suspend_reason(msg: Message, state: FSMContext):
    if msg.text == "↩️ Отмена":
        await state.clear()
        await msg.answer("Отменено.", reply_markup=role_kb(get_role(msg.from_user.id), msg.from_user.id))
        return
    await state.update_data(target=msg.text.strip().lstrip("@"))
    await msg.answer("Причина отстранения:")
    await state.set_state(SuspendFSM.reason)

@router.message(StateFilter(SuspendFSM.reason))
async def suspend_apply(msg: Message, state: FSMContext):
    data = await state.get_data()
    target_un = data["target"]
    with db() as c:
        target = c.execute("SELECT * FROM players WHERE username=?", (target_un,)).fetchone()
        if not target:
            await msg.answer(f"Игрок @{target_un} не найден.")
            await state.clear()
            return
        c.execute("UPDATE players SET rp_suspended=1 WHERE tg_id=?", (target["tg_id"],))
    await state.clear()
    await msg.answer(f"⏸ @{target_un} отстранён от РП. Причина: {msg.text.strip()}", reply_markup=role_kb(get_role(msg.from_user.id), msg.from_user.id))
    try:
        await msg.bot.send_message(target["tg_id"], f"⏸ Ты отстранён от РП.\nПричина: {msg.text.strip()}")
    except Exception:
        pass

@router.message(F.text == "▶️ Снять отстранение")
async def unsuspend(msg: Message):
    role = get_role(msg.from_user.id)
    if role not in ("jr_admin", "sr_admin", "creator"):
        return
    with db() as c:
        suspended = c.execute("SELECT * FROM players WHERE rp_suspended=1").fetchall()
    if not suspended:
        await msg.answer("Нет отстранённых игроков.")
        return
    kb = ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[
        [KeyboardButton(text=f"✅ Снять: @{p['username']}")] for p in suspended
    ] + [[KeyboardButton(text="↩️ Назад")]])
    await msg.answer("Кого снять с отстранения?", reply_markup=kb)

@router.message(F.text.startswith("✅ Снять: @"))
async def unsuspend_apply(msg: Message):
    uname = msg.text.replace("✅ Снять: @", "").strip()
    with db() as c:
        target = c.execute("SELECT * FROM players WHERE username=?", (uname,)).fetchone()
        if target:
            c.execute("UPDATE players SET rp_suspended=0 WHERE tg_id=?", (target["tg_id"],))
    await msg.answer(f"✅ @{uname} восстановлен в РП.", reply_markup=role_kb(get_role(msg.from_user.id), msg.from_user.id))
    if target:
        try:
            await msg.bot.send_message(target["tg_id"], "✅ Отстранение снято. Добро пожаловать обратно!")
        except Exception:
            pass

# ─── управление (Гл.Админ / Создатель) ─────────────────────────────────────

@router.message(F.text == "💰 Выдать деньги")
async def give_money_start(msg: Message, state: FSMContext):
    if get_role(msg.from_user.id) not in ("sr_admin", "creator"):
        return
    await msg.answer("@username игрока:", reply_markup=kb_cancel())
    await state.set_state(SendMoney.target)

@router.message(StateFilter(SendMoney.target))
async def give_money_amount(msg: Message, state: FSMContext):
    if msg.text == "↩️ Отмена":
        await state.clear()
        await msg.answer("Отменено.", reply_markup=role_kb(get_role(msg.from_user.id), msg.from_user.id))
        return
    await state.update_data(target=msg.text.strip().lstrip("@"))
    await msg.answer("Сумма:")
    await state.set_state(SendMoney.amount)

@router.message(StateFilter(SendMoney.amount))
async def give_money_apply(msg: Message, state: FSMContext):
    data = await state.get_data()
    try:
        amount = int(msg.text.strip())
    except ValueError:
        await msg.answer("Введи число.")
        return
    with db() as c:
        target = c.execute("SELECT * FROM players WHERE username=?", (data["target"],)).fetchone()
        if not target:
            await msg.answer(f"Игрок @{data['target']} не найден.")
            await state.clear()
            return
        c.execute("UPDATE players SET balance=balance+? WHERE tg_id=?", (amount, target["tg_id"]))
    await state.clear()
    await msg.answer(f"✅ @{data['target']} получил ${amount}.", reply_markup=role_kb(get_role(msg.from_user.id), msg.from_user.id))
    try:
        await msg.bot.send_message(target["tg_id"], f"💰 Тебе начислено ${amount}.")
    except Exception:
        pass

@router.message(F.text == "🎭 Назначить роль")
async def assign_role_start(msg: Message, state: FSMContext):
    if get_role(msg.from_user.id) not in ("sr_admin", "creator"):
        return
    await msg.answer("@username игрока:", reply_markup=kb_cancel())
    await state.set_state(AssignRole.target)

@router.message(StateFilter(AssignRole.target))
async def assign_role_pick(msg: Message, state: FSMContext):
    if msg.text == "↩️ Отмена":
        await state.clear()
        await msg.answer("Отменено.", reply_markup=role_kb(get_role(msg.from_user.id), msg.from_user.id))
        return
    await state.update_data(target=msg.text.strip().lstrip("@"))
    kb = ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[
        [KeyboardButton(text="player"), KeyboardButton(text="jr_admin"), KeyboardButton(text="sr_admin")],
        [KeyboardButton(text="↩️ Отмена")],
    ])
    await msg.answer("Выбери роль:", reply_markup=kb)
    await state.set_state(AssignRole.role)

@router.message(StateFilter(AssignRole.role))
async def assign_role_apply(msg: Message, state: FSMContext):
    if msg.text == "↩️ Отмена":
        await state.clear()
        await msg.answer("Отменено.", reply_markup=role_kb(get_role(msg.from_user.id), msg.from_user.id))
        return
    data = await state.get_data()
    new_role = msg.text.strip()
    if new_role not in ("player", "jr_admin", "sr_admin"):
        await msg.answer("Неверная роль.")
        return
    with db() as c:
        target = c.execute("SELECT * FROM players WHERE username=?", (data["target"],)).fetchone()
        if not target:
            await msg.answer(f"Игрок @{data['target']} не найден.")
            await state.clear()
            return
        c.execute("UPDATE players SET role=? WHERE tg_id=?", (new_role, target["tg_id"]))
    await state.clear()
    await msg.answer(f"✅ @{data['target']} → роль {new_role}.", reply_markup=role_kb(get_role(msg.from_user.id), msg.from_user.id))
    try:
        await msg.bot.send_message(target["tg_id"], f"🎭 Твоя роль изменена на {new_role}.")
    except Exception:
        pass

# ─── рассылка (Создатель) ───────────────────────────────────────────────────

@router.message(F.text == "📢 Рассылка")
async def mass_notify_start(msg: Message, state: FSMContext):
    if get_role(msg.from_user.id) != "creator":
        return
    await msg.answer("Текст рассылки:", reply_markup=kb_cancel())
    await state.set_state(Broadcast.text)

@router.message(StateFilter(Broadcast.text))
async def mass_notify_send(msg: Message, state: FSMContext):
    if msg.text == "↩️ Отмена":
        await state.clear()
        await msg.answer("Отменено.", reply_markup=kb_creator())
        return
    await state.clear()
    await broadcast(msg.bot, f"📢 Объявление:\n\n{msg.text.strip()}", exclude_banned=False)
    await msg.answer("✅ Рассылка выполнена.", reply_markup=kb_creator())

# ─── управление — меню создателя ────────────────────────────────────────────

@router.message(F.text == "🔧 Управление")
async def admin_panel(msg: Message):
    if get_role(msg.from_user.id) != "creator":
        return
    kb = ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[
        [KeyboardButton(text="🚗 Добавить авто"), KeyboardButton(text="🏠 Добавить недвижимость")],
        [KeyboardButton(text="💼 Добавить бизнес"), KeyboardButton(text="🔨 Забанить игрока")],
        [KeyboardButton(text="↩️ Назад")],
    ])
    await msg.answer("🔧 Панель управления:", reply_markup=kb)

@router.message(F.text.in_({"🚗 Добавить авто", "🏠 Добавить недвижимость"}))
async def add_property_start(msg: Message, state: FSMContext):
    if get_role(msg.from_user.id) != "creator":
        return
    ptype = "car" if "авто" in msg.text else "realty"
    await state.update_data(ptype=ptype)
    await msg.answer("Название:", reply_markup=kb_cancel())
    await state.set_state(AddProperty.name)

@router.message(StateFilter(AddProperty.name))
async def add_property_price(msg: Message, state: FSMContext):
    if msg.text == "↩️ Отмена":
        await state.clear()
        await msg.answer("Отменено.", reply_markup=kb_creator())
        return
    await state.update_data(name=msg.text.strip())
    await msg.answer("Цена:")
    await state.set_state(AddProperty.price)

@router.message(StateFilter(AddProperty.price))
async def add_property_tax(msg: Message, state: FSMContext):
    try:
        price = int(msg.text.strip())
    except ValueError:
        await msg.answer("Введи число.")
        return
    await state.update_data(price=price)
    await msg.answer("Ежемесячный налог:")
    await state.set_state(AddProperty.tax)

@router.message(StateFilter(AddProperty.tax))
async def add_property_owner(msg: Message, state: FSMContext):
    try:
        tax = int(msg.text.strip())
    except ValueError:
        await msg.answer("Введи число.")
        return
    await state.update_data(tax=tax)
    await msg.answer("@username владельца (или 'нет' для магазина):")
    await state.set_state(AddProperty.owner)

@router.message(StateFilter(AddProperty.owner))
async def add_property_save(msg: Message, state: FSMContext):
    data = await state.get_data()
    owner_id = None
    if msg.text.strip().lower() != "нет":
        uname = msg.text.strip().lstrip("@")
        with db() as c:
            p = c.execute("SELECT tg_id FROM players WHERE username=?", (uname,)).fetchone()
            if p:
                owner_id = p["tg_id"]
    with db() as c:
        c.execute(
            "INSERT INTO property (owner_id, type, name, price, tax) VALUES (?,?,?,?,?)",
            (owner_id, data["ptype"], data["name"], data["price"], data["tax"])
        )
    await state.clear()
    await msg.answer(f"✅ {data['name']} добавлено.", reply_markup=kb_creator())

# ─── авто-проверки долгов и налогов (фоновая задача) ───────────────────────

async def debt_watcher(bot: Bot):
    while True:
        await asyncio.sleep(3600)  # раз в час
        now = datetime.now().date().isoformat()
        with db() as c:
            overdue_loans = c.execute(
                "SELECT * FROM loans WHERE repaid=0 AND due_date < ?", (now,)
            ).fetchall()
            for loan in overdue_loans:
                props = c.execute(
                    "SELECT * FROM property WHERE owner_id=? AND seized=0 LIMIT 1",
                    (loan["borrower_id"],)
                ).fetchone()
                if props:
                    c.execute("UPDATE property SET seized=1 WHERE id=?", (props["id"],))
                    p = c.execute("SELECT * FROM players WHERE tg_id=?", (loan["borrower_id"],)).fetchone()
                    try:
                        await bot.send_photo(
                            loan["borrower_id"],
                            photo=open(IMAGE_ARREST, "rb"),
                            caption=f"⚖️ Просрочен кредит. Имущество «{props['name']}» арестовано."
                        )
                    except Exception:
                        try:
                            await bot.send_message(
                                loan["borrower_id"],
                                f"⚖️ Просрочен кредит. Имущество «{props['name']}» арестовано."
                            )
                        except Exception:
                            pass
                    await bot.send_message(
                        CREATOR_ID,
                        f"⚖️ Арест имущества: @{p['username'] if p else '?'} — «{props['name']}»"
                    )

            overdue_taxes = c.execute(
                "SELECT t.*, p.username, p.tg_id FROM taxes t JOIN players p ON t.player_id=p.tg_id WHERE t.paid=0 AND t.due_date < ?",
                (now,)
            ).fetchall()
            for t in overdue_taxes:
                exists = c.execute(
                    "SELECT id FROM criminal_cases WHERE player_id=? AND closed=0", (t["tg_id"],)
                ).fetchone()
                if not exists:
                    c.execute(
                        "INSERT INTO criminal_cases (player_id, reason, opened_at) VALUES (?,?,?)",
                        (t["tg_id"], f"Неуплата налогов (${t['amount']})", now)
                    )
                    note = f"⚠️ Уголовное дело: @{t['username']} — неуплата налога ${t['amount']}."
                    for admin in admins_by_role("jr_admin") + admins_by_role("sr_admin"):
                        try:
                            await bot.send_message(admin["tg_id"], note)
                        except Exception:
                            pass
                    await bot.send_message(CREATOR_ID, note)

# ─── запуск ─────────────────────────────────────────────────────────────────

async def main():
    init_db()
    bot = Bot(token=TOKEN)
    dp  = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)

    asyncio.create_task(debt_watcher(bot))
    await dp.start_polling(bot, skip_updates=True)

if __name__ == "__main__":
    asyncio.run(main())


# ════════════════════════════════════════════════════════════════════
# ЗАГЛУШКИ ДЛЯ МЕДИА-ФАЙЛОВ
# ════════════════════════════════════════════════════════════════════
#
# В коде используются следующие переменные-пути к изображениям:
#
#   IMAGE_SERVER_START = "assets/server_start.jpg"
#       → Картинка, отправляемая при запуске сервера всем игрокам.
#
#   IMAGE_ARREST       = "assets/arrest.jpg"
#       → Картинка для уведомления об аресте имущества (просрочка кредита).
#
#   IMAGE_PROFILE      = "assets/profile.jpg"
#       → Фоновое изображение для профиля игрока.
#
# Создай папку assets/ рядом с ботом и положи туда нужные файлы,
# или замени пути на file_id Telegram-фото для экономии трафика.
# ════════════════════════════════════════════════════════════════════

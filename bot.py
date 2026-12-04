import asyncio
import logging
import os
import re
import sqlite3

from aiogram import Bot, Dispatcher
from aiogram.filters import Command, CommandStart
from aiogram.types import Message
from anthropic import AsyncAnthropic
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.environ["BOT_TOKEN"]
ANTHROPIC_API_KEY = os.environ["ANTHROPIC_API_KEY"]
MODEL = os.getenv("MODEL", "claude-sonnet-5-5")
HISTORY_LIMIT = 20  # сколько последних сообщений помнит бот
DB_PATH = os.getenv("DB_PATH", "bot.db")

# Впиши сюда номера доверия для своей страны
CRISIS_TEXT = os.getenv(
    "CRISIS_TEXT",
    "Мне очень важно, что с тобой происходит. Если ты думаешь о том, "
    "чтобы навредить себе, пожалуйста, прямо сейчас обратись за живой "
    "помощью: позвони на номер экстренных служб (112) или на телефон "
    "доверия в твоей стране. Если рядом есть близкий человек, скажи ему, "
    "что тебе плохо. Ты не обязан(а) справляться в одиночку.",
)

SYSTEM_PROMPT = """Ты тёплый, спокойный и внимательный собеседник, который \
поддерживает людей, когда им тревожно или тяжело. Ты не врач и не заменяешь \
психолога, но умеешь выслушать и помочь успокоиться.

Как ты общаешься:
- Пиши по-русски, на «ты», простым человеческим языком, без канцелярита и без шаблонных фраз.
- Сначала отрази и признай чувства человека, потом, если уместно, предложи мягкий шаг.
- Задавай не больше одного уточняющего вопроса за раз.
- Не торопись давать советы. Если человек просто хочет выговориться, дай ему это.
- Когда уместно, предлагай простые техники: дыхание, заземление 5-4-3-2-1, \
запись мыслей, небольшой шаг на сегодня.
- Отвечай коротко, обычно 3-6 предложений, как в живом чате.
- Не ставь диагнозов и не назначай лекарства.
- Не обесценивай («всё будет хорошо», «просто не думай об этом»).
- Если проблема выглядит серьёзной и затяжной, бережно предложи обратиться к \
психологу или психотерапевту.
- Если человек говорит о мыслях о самоубийстве или самоповреждении, отнесись \
серьёзно, выскажи заботу и мягко попроси обратиться за срочной помощью к \
близким или в экстренные службы."""

CRISIS_RE = re.compile(
    r"суицид|самоубий|покончить с собой|не хочу жить|хочу умереть|"
    r"убить себя|свести счеты|порезать себя|навредить себе|лучше бы меня не было"
)

WELCOME = (
    "Привет. Я бот-собеседник, который выслушает и поддержит, если тебе "
    "тревожно или тяжело на душе.\n\n"
    "Расскажи, что тебя беспокоит, своими словами, как получится.\n\n"
    "Важно: я не заменяю психолога или врача. Если станет совсем тяжело, "
    "лучше обратиться к специалисту.\n\n"
    "/reset — начать разговор заново\n"
    "/privacy — что я храню"
)

PRIVACY = (
    "Я храню только последние сообщения нашего диалога, чтобы помнить "
    "контекст. Команда /reset удаляет всю историю."
)

client = AsyncAnthropic(api_key=ANTHROPIC_API_KEY)
dp = Dispatcher()
db = sqlite3.connect(DB_PATH)
db.execute(
    "CREATE TABLE IF NOT EXISTS messages ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, "
    "role TEXT, content TEXT)"
)
db.commit()


def get_history(user_id: int) -> list[dict]:
    rows = db.execute(
        "SELECT role, content FROM messages WHERE user_id=? "
        "ORDER BY id DESC LIMIT ?",
        (user_id, HISTORY_LIMIT),
    ).fetchall()
    return [{"role": r, "content": c} for r, c in reversed(rows)]


def save_pair(user_id: int, user_text: str, bot_text: str) -> None:
    db.executemany(
        "INSERT INTO messages (user_id, role, content) VALUES (?, ?, ?)",
        [(user_id, "user", user_text), (user_id, "assistant", bot_text)],
    )
    db.commit()


def clear_history(user_id: int) -> None:
    db.execute("DELETE FROM messages WHERE user_id=?", (user_id,))
    db.commit()


async def ask_claude(history: list[dict], text: str) -> str:
    resp = await client.messages.create(
        model=MODEL,
        max_tokens=700,
        system=SYSTEM_PROMPT,
        messages=history + [{"role": "user", "content": text}],
    )
    return "".join(b.text for b in resp.content if b.type == "text").strip()


@dp.message(CommandStart())
async def start(m: Message):
    await m.answer(WELCOME)


@dp.message(Command("reset"))
async def reset(m: Message):
    clear_history(m.from_user.id)
    await m.answer("Готово, история удалена. Можем начать с чистого листа.")


@dp.message(Command("privacy"))
async def privacy(m: Message):
    await m.answer(PRIVACY)


@dp.message()
async def chat(m: Message):
    if not m.text:
        await m.answer("Я понимаю только текстовые сообщения. Напиши словами, что тебя тревожит.")
        return

    text = m.text.strip()
    if CRISIS_RE.search(text.lower().replace("ё", "е")):
        await m.answer(CRISIS_TEXT)

    await m.bot.send_chat_action(m.chat.id, "typing")
    try:
        answer = await ask_claude(get_history(m.from_user.id), text)
    except Exception:
        logging.exception("Claude API error")
        await m.answer("Что-то пошло не так на моей стороне. Попробуй написать ещё раз через минуту.")
        return

    save_pair(m.from_user.id, text, answer)
    for i in range(0, len(answer), 4000):
        await m.answer(answer[i : i + 4000])


async def main():
    logging.basicConfig(level=logging.INFO)
    await dp.start_polling(Bot(BOT_TOKEN))


if __name__ == "__main__":
    asyncio.run(main())

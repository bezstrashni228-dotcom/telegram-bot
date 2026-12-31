import asyncio
import os
import random
import re
from datetime import datetime
from aiohttp import web
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    BotCommand,
    BotCommandScopeChat,
)
from aiogram.enums import ChatMemberStatus

BOT_TOKEN = os.environ.get("BOT_TOKEN", "9211223835:AAEsNZcti0yOiJSArnbcFnIu4YnBKEypLEk")
ADMIN_IDS = {
    int(x)
    for x in os.environ.get("ADMIN_IDS", "8679581943").replace(" ", "").split(",")
    if x.strip().lstrip("-").isdigit()
}

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

user_channels: dict[int, list[dict]] = {}
giveaways: dict[str, dict] = {}
pending_captchas: dict[tuple[int, str], dict] = {}
all_users: dict[int, dict] = {}
promocodes: dict[str, dict] = {}
tasks: dict[str, dict] = {}
balances: dict[int, int] = {}
withdraw_requests: dict[str, dict] = {}

COLOR_MAP = {
    "green": "Зелёный",
    "blue": "Синий",
    "red": "Красный",
}

CAPTCHA_EMOJIS = ["🍎", "🍌", "🍇", "🍓", "🍒", "🍉", "🍑", "🥝"]


class Form(StatesGroup):
    add_channel = State()
    content = State()
    captcha_choice = State()
    select_channel = State()
    end_type = State()
    participants_count = State()
    winners_count = State()
    datetime_input = State()
    required_subs = State()
    button_color = State()
    confirm = State()
    publish = State()
    enter_promo = State()
    withdraw_amount = State()
    withdraw_details = State()


class AdminForm(StatesGroup):
    broadcast = State()
    promo_code = State()
    promo_limit = State()
    promo_reward = State()
    task_channel = State()
    task_limit = State()
    task_reward = State()


def save_user(user: types.User):
    all_users[user.id] = {
        "username": user.username,
        "first_name": user.first_name,
    }


def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


def admin_panel_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Промокод", callback_data="admin_promo"),
                InlineKeyboardButton(text="Задания", callback_data="admin_tasks"),
            ],
            [
                InlineKeyboardButton(text="Рассылка", callback_data="admin_broadcast")
            ],
        ]
    )


async def parse_channel(text: str):
    text = text.strip()
    try:
        if text.startswith("-100"):
            return await bot.get_chat(int(text))
        if "t.me/" in text:
            username = text.split("t.me/")[-1].split("/")[0].split("?")[0]
            return await bot.get_chat("@" + username)
        if text.startswith("@"):
            return await bot.get_chat(text)
    except Exception:
        return None
    return None


async def is_bot_admin(chat_id: int) -> bool:
    try:
        m = await bot.get_chat_member(chat_id, bot.id)
        return m.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR)
    except Exception:
        return False


async def is_user_admin(chat_id: int, user_id: int) -> bool:
    try:
        m = await bot.get_chat_member(chat_id, user_id)
        return m.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR)
    except Exception:
        return False


async def is_user_subscribed(chat_id: int, user_id: int) -> bool:
    try:
        m = await bot.get_chat_member(chat_id, user_id)
        return m.status in (
            ChatMemberStatus.MEMBER,
            ChatMemberStatus.ADMINISTRATOR,
            ChatMemberStatus.CREATOR,
        )
    except Exception:
        return False


def channels_list_text(channels: list[dict]) -> str:
    if not channels:
        return "Пока нет подключённых каналов."
    lines = []
    for c in channels:
        if c.get("username"):
            lines.append(f"• @{c['username']} — {c['title']}")
        else:
            lines.append(f"• {c['title']} (ID: {c['id']})")
    return "\n".join(lines)


# ========== АДМИН-ПАНЕЛЬ ==========

@dp.message(Command("admin"))
async def admin_panel_enter(message: types.Message, state: FSMContext):
    save_user(message.from_user)
    if not is_admin(message.from_user.id):
        return
    await state.clear()
    await message.answer(
        f"🛠 <b>Админ панель</b>\n\n"
        f"👥 Пользователей нажавших /start: {len(all_users)}\n\n"
        f"Что хотите создать?",
        parse_mode="HTML",
        reply_markup=admin_panel_kb(),
    )


@dp.callback_query(F.data == "admin_promo")
async def admin_promo_cb(callback: types.CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await state.set_state(AdminForm.promo_code)
    await callback.message.answer("Какой добавим промокод?")
    await callback.answer()


@dp.message(AdminForm.promo_code)
async def admin_promo_code_input(message: types.Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        await state.clear()
        return
    code = (message.text or "").strip().upper()
    if not code or " " in code:
        await message.answer("❌ Код не должен содержать пробелы. Введите ещё раз:")
        return
    if code in promocodes:
        await message.answer("❌ Такой промокод уже есть. Введите другой:")
        return
    await state.update_data(promo_code=code)
    await state.set_state(AdminForm.promo_limit)
    await message.answer("Какое будет количество активаций?")


@dp.message(AdminForm.promo_limit)
async def admin_promo_limit_input(message: types.Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        await state.clear()
        return
    try:
        limit = int((message.text or "").strip())
        if limit < 1:
            raise ValueError
    except ValueError:
        await message.answer("❌ Отправьте целое число больше 0:")
        return
    await state.update_data(promo_limit=limit)
    await state.set_state(AdminForm.promo_reward)
    await message.answer("Сколько ⭐ получит пользователь за активацию данного промокода?")


@dp.message(AdminForm.promo_reward)
async def admin_promo_reward_input(message: types.Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        await state.clear()
        return
    try:
        reward = int((message.text or "").strip())
        if reward < 0:
            raise ValueError
    except ValueError:
        await message.answer("❌ Отправьте целое число 0 или больше:")
        return
    data = await state.get_data()
    code = data["promo_code"]
    limit = data["promo_limit"]
    promocodes[code] = {
        "max": limit,
        "used": 0,
        "users": set(),
        "reward": reward,
    }
    await state.clear()
    await message.answer(
        f"✅ Промокод <code>{code}</code> добавлен!\n"
        f"🔢 Количество активаций: {limit}\n"
        f"⭐ Награда: {reward}",
        parse_mode="HTML",
    )


@dp.callback_query(F.data == "admin_tasks")
async def admin_tasks_cb(callback: types.CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await state.set_state(AdminForm.task_channel)
    await callback.message.answer(
        "Какой канал добавим в задания?\n\n"
        "Отправьте @username / ссылку / ID (-100) или перешлите пост из канала."
    )
    await callback.answer()


@dp.message(AdminForm.task_channel, F.forward_from_chat)
async def admin_task_channel_forward(message: types.Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        await state.clear()
        return
    ch = message.forward_from_chat
    if ch.type != "channel":
        await message.answer("❌ Это не канал.")
        return
    await process_admin_task_channel(message, state, ch.id, ch.username or "", ch.title)


@dp.message(AdminForm.task_channel)
async def admin_task_channel_text(message: types.Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        await state.clear()
        return
    if not message.text:
        await message.answer("❌ Отправьте канал в формате @username / ссылки / ID или перешлите пост.")
        return
    chat = await parse_channel(message.text)
    if not chat:
        await message.answer("❌ Не удалось найти канал. Проверьте формат.")
        return
    await process_admin_task_channel(message, state, chat.id, chat.username or "", chat.title)


async def process_admin_task_channel(
    message: types.Message,
    state: FSMContext,
    chat_id: int,
    username: str,
    title: str,
):
    if not await is_bot_admin(chat_id):
        await message.answer("❌ Бот не администратор этого канала. Добавьте бота в админы.")
        return
    await state.update_data(
        task_chat_id=chat_id,
        task_chat_username=username,
        task_chat_title=title,
    )
    await state.set_state(AdminForm.task_limit)
    await message.answer("Сколько пользователей сможет подписаться на этот канал?")


@dp.message(AdminForm.task_limit)
async def admin_task_limit_input(message: types.Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        await state.clear()
        return
    try:
        limit = int((message.text or "").strip())
        if limit < 1:
            raise ValueError
    except ValueError:
        await message.answer("❌ Отправьте целое число больше 0:")
        return
    await state.update_data(task_limit=limit)
    await state.set_state(AdminForm.task_reward)
    await message.answer("Сколько ⭐ получит пользователь за выполнение данного задания?")


@dp.message(AdminForm.task_reward)
async def admin_task_reward_input(message: types.Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        await state.clear()
        return
    try:
        reward = int((message.text or "").strip())
        if reward < 0:
            raise ValueError
    except ValueError:
        await message.answer("❌ Отправьте целое число 0 или больше:")
        return

    data = await state.get_data()
    chat_id = data["task_chat_id"]
    username = data.get("task_chat_username", "")
    title = data.get("task_chat_title", str(chat_id))
    limit = data["task_limit"]

    tid = str(chat_id)
    tasks[tid] = {
        "id": tid,
        "chat_id": chat_id,
        "username": username,
        "title": title,
        "limit": limit,
        "reward": reward,
        "users": set(),
    }
    await state.clear()
    await message.answer(
        f"✅ Задание добавлено!\n\n"
        f"📢 Канал: {title}\n"
        f"👥 Количество мест: {limit}\n"
        f"⭐ Награда: {reward}"
    )


@dp.callback_query(F.data == "admin_broadcast")
async def admin_broadcast_cb(callback: types.CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await state.set_state(AdminForm.broadcast)
    await callback.message.answer("Какой текст отправить?")
    await callback.answer()


@dp.message(AdminForm.broadcast)
async def admin_broadcast_send(message: types.Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        await state.clear()
        return
    await state.clear()
    total = len(all_users)
    ok = 0
    fail = 0
    status = await message.answer(f"⏳ Отправляю рассылку ({total} чел.)...")
    for uid in list(all_users.keys()):
        try:
            await bot.copy_message(
                chat_id=uid,
                from_chat_id=message.chat.id,
                message_id=message.message_id,
            )
            ok += 1
        except Exception:
            fail += 1
        await asyncio.sleep(0.05)
    await status.edit_text(
        f"✅ Рассылка завершена!\n📬 Доставлено: {ok}\n❌ Ошибок: {fail}"
    )
# ========== ПОЛЬЗОВАТЕЛЬСКИЕ КОМАНДЫ ==========

@dp.message(CommandStart())
@dp.message(CommandStart(deep_link=True))
async def start(message: types.Message, state: FSMContext):
    save_user(message.from_user)
    parts = (message.text or "").split(maxsplit=1)
    payload = parts[1].strip() if len(parts) > 1 else ""

    if payload.startswith("join_"):
        gid = payload.replace("join_", "")
        await state.clear()
        await handle_bot_join(message, gid)
        return

    await state.clear()
    await message.answer(
        "🤟 Добро пожаловать!\n"
        "вот доступные вам команды⬇️\n\n"
        "<blockquote>/create</blockquote>\n"
        "<blockquote>/mychannel</blockquote>\n"
        "<blockquote>/promo</blockquote>\n"
        "<blockquote>/earn</blockquote>\n"
        "<blockquote>/balance</blockquote>\n"
        "<blockquote>/withdraw</blockquote>",
        parse_mode="HTML",
    )


@dp.message(Command("promo"))
async def promo_cmd(message: types.Message, state: FSMContext):
    save_user(message.from_user)
    await state.clear()
    await state.set_state(Form.enter_promo)
    await message.answer("🎟 Введите промокод:")


@dp.message(Form.enter_promo)
async def promo_input(message: types.Message, state: FSMContext):
    await state.clear()
    code = (message.text or "").strip().upper()
    p = promocodes.get(code)
    if not p:
        await message.answer("❌ Такого промокода не существует.")
        return
    uid = message.from_user.id
    if uid in p["users"]:
        await message.answer("⚠️ Вы уже активировали этот промокод. Повторно нельзя.")
        return
    if p["used"] >= p["max"]:
        await message.answer("❌ Лимит активаций этого промокода исчерпан.")
        return
    p["used"] += 1
    p["users"].add(uid)
    reward = p.get("reward", 0)
    balances[uid] = balances.get(uid, 0) + reward
    await message.answer(
        f"✅ Промокод <code>{code}</code> активирован!\n"
        f"🎁 Награда: {reward} ⭐\n"
        f"⭐ Ваш баланс: {balances[uid]}",
        parse_mode="HTML",
    )


@dp.message(Command("balance"))
async def balance_cmd(message: types.Message, state: FSMContext):
    save_user(message.from_user)
    await state.clear()
    await message.answer(
        f"⭐ Ваш баланс: {balances.get(message.from_user.id, 0)}"
    )


@dp.message(Command("withdraw"))
async def withdraw_cmd(message: types.Message, state: FSMContext):
    save_user(message.from_user)
    await state.clear()
    uid = message.from_user.id
    bal = balances.get(uid, 0)
    if bal < 15:
        await message.answer(
            f"❌ Минимальная сумма для вывода — 15 ⭐\n"
            f"Ваш баланс: {bal} ⭐"
        )
        return
    await state.set_state(Form.withdraw_amount)
    await message.answer(
        f"⭐ Ваш баланс: {bal}\n\nСколько хотите вывести? (минимум 15)"
    )


@dp.message(Form.withdraw_amount)
async def withdraw_amount_input(message: types.Message, state: FSMContext):
    try:
        amount = int((message.text or "").strip())
    except (ValueError, AttributeError):
        await message.answer("❌ Отправьте целое число:")
        return
    if amount < 15:
        await message.answer("❌ Минимум 15 ⭐. Попробуйте ещё раз:")
        return
    uid = message.from_user.id
    bal = balances.get(uid, 0)
    if amount > bal:
        await message.answer(f"❌ Недостаточно средств. Баланс: {bal} ⭐")
        return
    await state.update_data(withdraw_amount=amount)
    await state.set_state(Form.withdraw_details)
    await message.answer(
        "📝 Отправьте реквизиты для вывода\n"
        "(например, @username, номер карты/кошелька или ID):"
    )


@dp.message(Form.withdraw_details)
async def withdraw_details_input(message: types.Message, state: FSMContext):
    details = (message.text or "").strip()
    if not details:
        await message.answer("❌ Отправьте реквизиты текстом:")
        return
    data = await state.get_data()
    amount = data["withdraw_amount"]
    uid = message.from_user.id
    balances[uid] = max(0, balances.get(uid, 0) - amount)

    wid = f"{uid}_{int(datetime.now().timestamp())}"
    withdraw_requests[wid] = {
        "uid": uid,
        "amount": amount,
        "details": details,
        "username": message.from_user.username or str(uid),
        "done": False,
    }
    await state.clear()
    await message.answer(
        f"✅ Заявка на вывод создана!\n\n"
        f"⭐ Сумма: {amount} ⭐\n"
        f"📝 Реквизиты: {details}\n\n"
        f"Средства зарезервированы. Ожидайте выплату."
    )

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Выплачено", callback_data=f"wpay:{wid}"),
                InlineKeyboardButton(text="❌ Отклонить", callback_data=f"wrej:{wid}"),
            ]
        ]
    )
    uname = f"@{message.from_user.username}" if message.from_user.username else f"ID {uid}"
    for aid in ADMIN_IDS:
        try:
            await bot.send_message(
                aid,
                f"🔔 <b>Заявка на вывод</b>\n\n"
                f"👤 Пользователь: {uname}\n"
                f"⭐ Сумма: {amount} ⭐\n"
                f"📝 Реквизиты: {details}\n\n"
                f"ID заявки: <code>{wid}</code>",
                parse_mode="HTML",
                reply_markup=kb,
            )
        except Exception:
            pass


@dp.callback_query(F.data.startswith("wpay:"))
async def withdraw_pay_cb(callback: types.CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    wid = callback.data.split(":", 1)[1]
    req = withdraw_requests.get(wid)
    if not req or req.get("done"):
        await callback.answer("Заявка уже обработана.", show_alert=True)
        return
    req["done"] = True
    try:
        await callback.message.edit_text(
            (callback.message.text or "") + "\n\n✅ <b>Выплачено</b>",
            parse_mode="HTML",
        )
    except Exception:
        pass
    await callback.answer("Отмечено как выплачено")
    try:
        await bot.send_message(
            req["uid"],
            f"✅ Ваша заявка на вывод {req['amount']} ⭐ выполнена!"
        )
    except Exception:
        pass


@dp.callback_query(F.data.startswith("wrej:"))
async def withdraw_rej_cb(callback: types.CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    wid = callback.data.split(":", 1)[1]
    req = withdraw_requests.get(wid)
    if not req or req.get("done"):
        await callback.answer("Заявка уже обработана.", show_alert=True)
        return
    req["done"] = True
    balances[req["uid"]] = balances.get(req["uid"], 0) + req["amount"]
    try:
        await callback.message.edit_text(
            (callback.message.text or "") + "\n\n❌ <b>Отклонено</b>",
            parse_mode="HTML",
        )
    except Exception:
        pass
    await callback.answer("Отклонено, средства возвращены")
    try:
        await bot.send_message(
            req["uid"],
            f"❌ Ваша заявка на вывод {req['amount']} ⭐ отклонена.\n"
            f"Средства возвращены на баланс."
        )
    except Exception:
        pass


async def send_task_details(target_message: types.Message, t: dict):
    if t.get("username"):
        url = f"https://t.me/{t['username']}"
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="📢 Подписаться на канал", url=url)],
                [InlineKeyboardButton(text="✅ Я подписался", callback_data=f"task_check:{t['id']}")],
            ]
        )
        await target_message.answer(
            f"📢 Подпишитесь на канал: {t['title']}\n"
            f"⭐ Награда: {t.get('reward', 0)}\n"
            f"После подписки нажмите «✅ Я подписался».",
            reply_markup=kb,
        )
    else:
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="✅ Я подписался", callback_data=f"task_check:{t['id']}")]
            ]
        )
        await target_message.answer(
            f"📢 Подпишитесь на канал: {t['title']} (ID: {t['chat_id']})\n"
            f"⭐ Награда: {t.get('reward', 0)}\n"
            f"После подписки нажмите «✅ Я подписался».",
            reply_markup=kb,
        )


async def send_next_task_or_none(message: types.Message, uid: int):
    available = [
        t for t in tasks.values()
        if len(t["users"]) < t["limit"] and uid not in t["users"]
    ]
    if not available:
        await message.answer("Подходящих для вас заданий не найдено.")
        return
    await send_task_details(message, available[0])


@dp.message(Command("earn"))
async def earn_menu(message: types.Message, state: FSMContext):
    save_user(message.from_user)
    await state.clear()
    uid = message.from_user.id
    available = [
        t for t in tasks.values()
        if len(t["users"]) < t["limit"] and uid not in t["users"]
    ]
    if not available:
        await message.answer("Подходящих для вас заданий не найдено.")
        return
    rows = [
        [InlineKeyboardButton(text=f"📢 {t['title']} ({len(t['users'])}/{t['limit']}) ⭐{t.get('reward',0)}", callback_data=f"task_open:{t['id']}")]
        for t in available
    ]
    await message.answer(
        "💰 Доступные задания для заработка:\nВыберите канал:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@dp.callback_query(F.data.startswith("task_open:"))
async def task_open_cb(callback: types.CallbackQuery):
    tid = callback.data.split(":", 1)[1]
    t = tasks.get(tid)
    uid = callback.from_user.id
    if not t or len(t["users"]) >= t["limit"]:
        await callback.answer("Это задание больше недоступно.", show_alert=True)
        return
    if uid in t["users"]:
        await callback.answer("Вы уже выполнили это задание.", show_alert=True)
        return
    await send_task_details(callback.message, t)
    await callback.answer()


@dp.callback_query(F.data.startswith("task_check:"))
async def task_check_cb(callback: types.CallbackQuery):
    tid = callback.data.split(":", 1)[1]
    t = tasks.get(tid)
    uid = callback.from_user.id
    if not t:
        await callback.answer("Задание не найдено.", show_alert=True)
        return
    if uid in t["users"]:
        await callback.answer("Вы уже выполнили это задание.", show_alert=True)
        return
    if len(t["users"]) >= t["limit"]:
        await callback.answer("Все места уже заняты.", show_alert=True)
        return

    subscribed = await is_user_subscribed(t["chat_id"], uid)
    if not subscribed:
        await callback.answer("❌ Вы ещё не подписались на этот канал!", show_alert=True)
        return

    t["users"].add(uid)
    used = len(t["users"])
    reward = t.get("reward", 0)
    balances[uid] = balances.get(uid, 0) + reward
    await callback.answer("✅ Подписка засчитана!")
    await callback.message.answer(
        f"✅ Задание выполнено! ({used}/{t['limit']})\n"
        f"🎁 Награда: {reward} ⭐\n"
        f"⭐ Ваш баланс: {balances[uid]}"
    )

    if used >= t["limit"]:
        for aid in ADMIN_IDS:
            try:
                await bot.send_message(
                    aid,
                    f"🔔 Все {t['limit']} пользователей подписались на канал «{t['title']}»!\n"
                    f"Задание больше не показывается пользователям.",
                )
            except Exception:
                pass

    await send_next_task_or_none(callback.message, uid)


@dp.message(Command("mychannel"))
async def mychannel(message: types.Message, state: FSMContext):
    save_user(message.from_user)
    await state.clear()
    uid = message.from_user.id
    channels = user_channels.get(uid, [])
    text = "📖 Добавить канал:\n\n"
    if channels:
        text += "Ваши каналы:\n" + channels_list_text(channels) + "\n\n"
    text += (
        "Отправьте @username / ссылку / ID (-100) или перешлите пост из канала.\n"
        "Бот и вы должны быть администраторами канала."
    )
    await message.answer(text)
    await state.update_data(channel_context="mychannel")
    await state.set_state(Form.add_channel)


@dp.message(Command("create"))
async def create(message: types.Message, state: FSMContext):
    save_user(message.from_user)
    await state.clear()
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Создать розыгрыш🏆", callback_data="create_giveaway")]
        ]
    )
    await message.answer(
        "📝 Выберите событие, которое хотите создать:\n\n"
        "💬 Присоединяйтесь к нашему чату админов.\n\n"
        "💰 Помимо событий, Вы можете создать задание в /earn: "
        "подписки/заявки/голоса в канал, актив в чат. Всё с гарантией сохранения!",
        reply_markup=kb,
    )


@dp.callback_query(F.data == "create_giveaway")
async def create_giveaway_cb(callback: types.CallbackQuery, state: FSMContext):
    uid = callback.from_user.id
    channels = user_channels.get(uid, [])
    valid = [ch for ch in channels if await is_bot_admin(ch["id"])]
    user_channels[uid] = valid
    if not valid:
        await callback.message.answer(
            "⚠️ Перед созданием события нужно подключить канал.\n\n📖 Добавить канал:"
        )
        await state.update_data(channel_context="create")
        await state.set_state(Form.add_channel)
    else:
        await callback.message.answer(
            "✏️ Отправьте текст розыгрыша или сгенерируйте его с помощью ИИ:\n\n"
            "📖 Можно прикрепить фото, видео, GIF и даже музыку."
        )
        await state.set_state(Form.content)
    await callback.answer()


@dp.message(Form.add_channel, F.forward_from_chat)
async def add_channel_forward(message: types.Message, state: FSMContext):
    ch = message.forward_from_chat
    if ch.type != "channel":
        await message.answer("❌ Это не канал.")
        return
    await process_add_channel(message, state, ch.id, ch.username or "", ch.title)


@dp.message(Form.add_channel)
async def add_channel_text(message: types.Message, state: FSMContext):
    if not message.text:
        await message.answer("❌ Отправьте @username / ссылку / ID канала или перешлите пост.")
        return
    chat = await parse_channel(message.text)
    if not chat:
        await message.answer("❌ Не удалось найти канал. Проверьте формат.")
        return
    await process_add_channel(message, state, chat.id, chat.username or "", chat.title)


async def process_add_channel(
    message: types.Message,
    state: FSMContext,
    chat_id: int,
    username: str,
    title: str,
):
    if not await is_bot_admin(chat_id):
        await message.answer("❌ Бот не администратор этого канала. Добавьте бота в админы.")
        return
    if not await is_user_admin(chat_id, message.from_user.id):
        await message.answer("❌ Вы не администратор этого канала.")
        return
    uid = message.from_user.id
    lst = user_channels.setdefault(uid, [])
    if not any(c["id"] == chat_id for c in lst):
        lst.append({"id": chat_id, "username": username, "title": title})
    data = await state.get_data()
    context = data.get("channel_context", "create")
    await message.answer(f"✅ Канал «{title}» подключён!")
    if context == "create":
        await state.update_data(
            selected_channel=chat_id,
            selected_channel_username=username,
        )
        await message.answer(
            "✏️ Отправьте текст розыгрыша или сгенерируйте его с помощью ИИ:\n\n"
            "📖 Можно прикрепить фото, видео, GIF и даже музыку."
        )
        await state.set_state(Form.content)
    else:
        await message.answer("Ваши каналы:\n" + channels_list_text(lst))
        await state.clear()


@dp.message(Form.content)
async def content_handler(message: types.Message, state: FSMContext):
    text = message.text or message.caption
    media_type, media_id = None, None
    if message.photo:
        media_type, media_id = "photo", message.photo[-1].file_id
    elif message.video:
        media_type, media_id = "video", message.video.file_id
    elif message.animation:
        media_type, media_id = "animation", message.animation.file_id
    elif message.audio:
        media_type, media_id = "audio", message.audio.file_id
    if not text:
        if media_type:
            await message.answer("📝 Добавьте подпись к медиа с текстом розыгрыша.")
        else:
            await message.answer("❌ Отправьте текст розыгрыша.")
        return
    await state.update_data(text=text, media_type=media_type, media_id=media_id)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ С капчей", callback_data="captcha_yes")],
            [InlineKeyboardButton(text="❌ Без капчи", callback_data="captcha_no")],
        ]
    )
    await message.answer(
        "🧩 Добавить капчу для участия?\n\n"
        "Если включить, при нажатии «Участвовать» нужно будет выбрать правильный смайлик.",
        reply_markup=kb,
    )
    await state.set_state(Form.captcha_choice)


@dp.callback_query(F.data.in_({"captcha_yes", "captcha_no"}), Form.captcha_choice)
async def captcha_choice_cb(callback: types.CallbackQuery, state: FSMContext):
    use_captcha = callback.data == "captcha_yes"
    await state.update_data(use_captcha=use_captcha)
    channels = user_channels.get(callback.from_user.id, [])
    kb_rows = [
        [InlineKeyboardButton(text=ch["title"], callback_data=f"selch_{ch['id']}")]
        for ch in channels
    ]
    await callback.message.answer(
        "🔔 Пора выбрать канал, в котором будет опубликовано событие:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_rows),
    )
    await state.set_state(Form.select_channel)
    await callback.answer()
@dp.callback_query(F.data.startswith("selch_"), Form.select_channel)
async def select_channel_cb(callback: types.CallbackQuery, state: FSMContext):
    chat_id = int(callback.data.replace("selch_", ""))
    channels = user_channels.get(callback.from_user.id, [])
    ch = next((c for c in channels if c["id"] == chat_id), None)
    if not ch:
        await callback.answer("Канал не найден", show_alert=True)
        return
    if not await is_bot_admin(chat_id):
        await callback.answer("Бот больше не админ этого канала", show_alert=True)
        return
    await state.update_data(
        selected_channel=chat_id,
        selected_channel_username=ch.get("username", ""),
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Дата и время", callback_data="end_datetime")],
            [InlineKeyboardButton(text="По участникам", callback_data="end_participants")],
        ]
    )
    await callback.message.answer(
        "⚙️ Хорошо, теперь определим, как завершится розыгрыш:",
        reply_markup=kb,
    )
    await state.set_state(Form.end_type)
    await callback.answer()


@dp.callback_query(F.data == "end_participants", Form.end_type)
async def end_part_cb(callback: types.CallbackQuery, state: FSMContext):
    await callback.message.answer(
        "👤 Отправьте количество участников, по достижении которого розыгрыш завершится:"
    )
    await state.set_state(Form.participants_count)
    await callback.answer()


@dp.callback_query(F.data == "end_datetime", Form.end_type)
async def end_dt_cb(callback: types.CallbackQuery, state: FSMContext):
    await callback.message.answer("⏰ Введите дату и время окончания: ДД.ММ.ГГГГ ЧЧ:ММ")
    await state.set_state(Form.datetime_input)
    await callback.answer()


@dp.message(Form.datetime_input)
async def datetime_input(message: types.Message, state: FSMContext):
    try:
        dt = datetime.strptime(message.text.strip(), "%d.%m.%Y %H:%M")
        if dt < datetime.now():
            await message.answer("❌ Дата должна быть в будущем.")
            return
    except ValueError:
        await message.answer("❌ Неверный формат. Пример: 25.12.2025 18:00")
        return
    await state.update_data(end_datetime=dt.isoformat())
    await ask_winners_count(message, state)


@dp.message(Form.participants_count)
async def participants_count_input(message: types.Message, state: FSMContext):
    try:
        count = int(message.text.strip())
        if count < 2:
            await message.answer("❌ Минимум 2 участника.")
            return
    except (ValueError, AttributeError):
        await message.answer("❌ Отправьте число.")
        return
    await state.update_data(target_participants=count)
    await ask_winners_count(message, state)


async def ask_winners_count(message: types.Message, state: FSMContext):
    await message.answer("👑 Сколько будет победителей?")
    await state.set_state(Form.winners_count)


@dp.message(Form.winners_count)
async def winners_count_input(message: types.Message, state: FSMContext):
    data = await state.get_data()
    target = data.get("target_participants")
    try:
        count = int(message.text.strip())
        if count < 1:
            await message.answer("❌ Минимум 1 победитель.")
            return
        if target and count > target:
            await message.answer(f"❌ Не больше {target}.")
            return
    except (ValueError, AttributeError):
        await message.answer("❌ Отправьте число.")
        return
    await state.update_data(winners_count=count)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Пропустить", callback_data="skip_subs")]
        ]
    )
    await message.answer(
        "📎 Хорошо, теперь добавим обязательные подписки для участия в розыгрыше.\n\n"
        "✏️ Добавить, изменить или удалить обязательные подписки можно и после создания розыгрыша.\n\n"
        "🔗 Отправить каналы можно в формате @username / ссылки / ID (-100) / "
        "пересылки поста / ссылки на пост (можно несколько сразу через пробел, запятую или с новой строки).\n\n"
        "📖 Отправьте каналы или пропустите этот этап:",
        reply_markup=kb,
    )
    await state.set_state(Form.required_subs)


@dp.callback_query(F.data == "skip_subs", Form.required_subs)
async def skip_subs_cb(callback: types.CallbackQuery, state: FSMContext):
    await state.update_data(required_subs=[])
    await callback.message.answer("Обязательные подписки пропущены.")
    await ask_button_color(callback.message, state)
    await callback.answer()


@dp.message(Form.required_subs, F.forward_from_chat)
async def req_subs_forward(message: types.Message, state: FSMContext):
    ch = message.forward_from_chat
    if ch.type != "channel":
        await message.answer("❌ Это не канал.")
        return
    await process_required_subs(message, state, [ch])


@dp.message(Form.required_subs)
async def req_subs_text(message: types.Message, state: FSMContext):
    if not message.text:
        return
    parts = re.split(r"[\s,]+", message.text.strip())
    chats = []
    for p in parts:
        if not p:
            continue
        ch = await parse_channel(p)
        if ch:
            chats.append(ch)
        else:
            await message.answer(f"⚠️ Не удалось найти: {p}")
    if not chats:
        await message.answer(
            "❌ Не удалось распознать каналы. Попробуйте ещё раз или нажмите «Пропустить»."
        )
        return
    await process_required_subs(message, state, chats)


async def process_required_subs(message: types.Message, state: FSMContext, chats: list):
    data = await state.get_data()
    existing = data.get("required_subs", [])
    added = []
    for ch in chats:
        if not await is_bot_admin(ch.id):
            await message.answer(f"⚠️ Бот не админ в «{ch.title}» — пропущен.")
            continue
        if not any(c["id"] == ch.id for c in existing):
            added.append({"id": ch.id, "username": ch.username or "", "title": ch.title})
    if not added:
        await message.answer(
            "❌ Не добавлено ни одного канала. Отправьте другие или пропустите."
        )
        return
    new_list = existing + added
    await state.update_data(required_subs=new_list)
    titles = ", ".join(f"«{c['title']}»" for c in added)
    await message.answer(f"✅ Добавлено: {titles}\nВсего обязательных: {len(new_list)}")
    await ask_button_color(message, state)


async def ask_button_color(reply_to: types.Message, state: FSMContext):
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Зелёный", callback_data="color_green")],
            [InlineKeyboardButton(text="Синий", callback_data="color_blue")],
            [InlineKeyboardButton(text="Красный", callback_data="color_red")],
        ]
    )
    await reply_to.answer("🎨 Выберите цвет кнопки участия:", reply_markup=kb)
    await state.set_state(Form.button_color)


@dp.callback_query(F.data.startswith("color_"), Form.button_color)
async def color_cb(callback: types.CallbackQuery, state: FSMContext):
    key = callback.data.replace("color_", "")
    if key not in COLOR_MAP:
        await callback.answer("Неизвестный цвет", show_alert=True)
        return
    await state.update_data(button_color=key, button_color_name=COLOR_MAP[key])
    data = await state.get_data()
    req = data.get("required_subs", [])
    ch_label = (
        "@" + data["selected_channel_username"]
        if data.get("selected_channel_username")
        else str(data.get("selected_channel", "-"))
    )
    end_label = (
        f"по {data['target_participants']} участникам"
        if data.get("target_participants")
        else "по дате/времени"
    )
    text_preview = (data.get("text", "") or "")[:150]
    captcha_label = "Да" if data.get("use_captcha") else "Нет"
    summary = (
        "📋 Проверьте данные розыгрыша:\n\n"
        f"📝 Текст: {text_preview}{'...' if len(data.get('text', '')) > 150 else ''}\n"
        f"📢 Канал: {ch_label}\n"
        f"👥 Завершение: {end_label}\n"
        f"🏆 Победителей: {data.get('winners_count', '?')}\n"
        f"📎 Обязательных подписок: {len(req)}\n"
        f"🧩 Капча: {captcha_label}\n"
        f"🎨 Цвет кнопки: {COLOR_MAP[key]}\n\n"
        "Уверены, что хотите создать розыгрыш?"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Создание", callback_data="confirm_create")]
        ]
    )
    await callback.message.answer(summary, reply_markup=kb)
    await state.set_state(Form.confirm)
    await callback.answer()


@dp.callback_query(F.data == "confirm_create", Form.confirm)
async def confirm_cb(callback: types.CallbackQuery, state: FSMContext):
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Да", callback_data="publish_yes")],
            [InlineKeyboardButton(text="Нет", callback_data="publish_no")],
        ]
    )
    await callback.message.answer("🚀 Опубликовать?", reply_markup=kb)
    await state.set_state(Form.publish)
    await callback.answer()


@dp.callback_query(F.data == "publish_no", Form.publish)
async def publish_no_cb(callback: types.CallbackQuery, state: FSMContext):
    await callback.message.answer("❌ Публикация отменена.")
    await state.clear()
    await callback.answer()


@dp.callback_query(F.data == "publish_yes", Form.publish)
async def publish_yes_cb(callback: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    chat_id = data["selected_channel"]
    chat_username = data.get("selected_channel_username", "")
    gid = f"{chat_id}_{int(datetime.now().timestamp())}"
    me = await bot.get_me()
    join_url = f"https://t.me/{me.username}?start=join_{gid}"
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Участвовать", url=join_url)]
        ]
    )
    try:
        mt = data.get("media_type")
        if mt == "photo":
            post = await bot.send_photo(chat_id, data["media_id"], caption=data["text"], reply_markup=kb)
        elif mt == "video":
            post = await bot.send_video(chat_id, data["media_id"], caption=data["text"], reply_markup=kb)
        elif mt == "animation":
            post = await bot.send_animation(chat_id, data["media_id"], caption=data["text"], reply_markup=kb)
        elif mt == "audio":
            post = await bot.send_audio(chat_id, data["media_id"], caption=data["text"], reply_markup=kb)
        else:
            post = await bot.send_message(chat_id, data["text"], reply_markup=kb)
    except Exception as e:
        await callback.message.answer(f"❌ Ошибка публикации: {e}")
        await callback.answer()
        return

    giveaways[gid] = {
        "id": gid,
        "channel_id": chat_id,
        "channel_username": chat_username,
        "message_id": post.message_id,
        "text": data["text"],
        "target_participants": data.get("target_participants"),
        "end_datetime": data.get("end_datetime"),
        "winners_count": data["winners_count"],
        "required_subs": data.get("required_subs", []),
        "button_color": data.get("button_color"),
        "use_captcha": data.get("use_captcha", False),
        "participants": {},
        "creator_id": callback.from_user.id,
        "ended": False,
    }
    if data.get("end_datetime"):
        dt = datetime.fromisoformat(data["end_datetime"])
        delay = max(0, (dt - datetime.now()).total_seconds())
        asyncio.create_task(schedule_finish(gid, delay))
    label = f"@{chat_username}" if chat_username else "канале"
    await callback.message.answer(f"✅ Розыгрыш опубликован в {label}!")
    await state.clear()
    await callback.answer()


async def schedule_finish(giveaway_id: str, delay: float):
    await asyncio.sleep(delay)
    await finish_giveaway(giveaway_id)


async def send_captcha(message: types.Message, gid: str, uid: int):
    options = random.sample(CAPTCHA_EMOJIS, 4)
    target_idx = random.randrange(4)
    target_emoji = options[target_idx]
    pending_captchas[(uid, gid)] = {"target_idx": target_idx}
    rows = [
        [
            InlineKeyboardButton(text=options[0], callback_data=f"cap:{gid}:0"),
            InlineKeyboardButton(text=options[1], callback_data=f"cap:{gid}:1"),
        ],
        [
            InlineKeyboardButton(text=options[2], callback_data=f"cap:{gid}:2"),
            InlineKeyboardButton(text=options[3], callback_data=f"cap:{gid}:3"),
        ],
    ]
    await message.answer(
        f"🧩 Подтвердите, что вы не робот.\n\n"
        f"Нажмите на правильный смайлик: {target_emoji}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


async def register_participant(message: types.Message, gid: str, user: types.User):
    g = giveaways.get(gid)
    if not g:
        await message.answer("❌ Розыгрыш не найден.")
        return
    if g["ended"]:
        await message.answer("⏳ Этот розыгрыш уже завершён.")
        return
    uid = user.id
    if uid in g["participants"]:
        await message.answer("✅ Вы уже участвуете в этом розыгрыше!")
        return
    g["participants"][uid] = {
        "username": user.username,
        "first_name": user.first_name,
    }
    count = len(g["participants"])
    if g.get("target_participants"):
        await message.answer(f"✅ Вы участвуете! ({count}/{g['target_participants']})")
        if count >= g["target_participants"]:
            await finish_giveaway(gid)
    else:
        await message.answer(f"✅ Вы участвуете! (всего: {count})")


async def handle_bot_join(message: types.Message, gid: str):
    save_user(message.from_user)
    g = giveaways.get(gid)
    if not g:
        await message.answer("❌ Розыгрыш не найден.")
        return
    if g["ended"]:
        await message.answer("⏳ Этот розыгрыш уже завершён.")
        return
    uid = message.from_user.id
    if uid in g["participants"]:
        await message.answer("✅ Вы уже участвуете в этом розыгрыше!")
        return
    missing = [
        ch for ch in g["required_subs"] if not await is_user_subscribed(ch["id"], uid)
    ]
    if missing:
        lines = [
            "❌ Вы не участвуете.\n",
            "Вам нужно подписаться на следующие каналы:\n",
        ]
        buttons = []
        for ch in missing:
            if ch.get("username"):
                lines.append(f"• @{ch['username']} — {ch['title']}")
                buttons.append(
                    [
                        InlineKeyboardButton(
                            text=f"Подписаться на {ch['title']}",
                            url=f"https://t.me/{ch['username']}",
                        )
                    ]
                )
            else:
                lines.append(f"• {ch['title']} (ID: {ch['id']})")
        kb = InlineKeyboardMarkup(inline_keyboard=buttons) if buttons else None
        await message.answer("\n".join(lines), reply_markup=kb)
        return
    if g.get("use_captcha"):
        await send_captcha(message, gid, uid)
    else:
        await register_participant(message, gid, message.from_user)


@dp.callback_query(F.data.startswith("cap:"))
async def captcha_answer_cb(callback: types.CallbackQuery):
    try:
        _, gid, idx_str = callback.data.split(":")
        idx = int(idx_str)
    except Exception:
        await callback.answer("Ошибка капчи.", show_alert=True)
        return
    uid = callback.from_user.id
    pending = pending_captchas.get((uid, gid))
    if not pending:
        await callback.answer("Капча устарела. Нажмите «Участвовать» ещё раз.", show_alert=True)
        return
    if idx != pending["target_idx"]:
        await callback.answer("❌ Неправильно! Попробуйте ещё раз.", show_alert=True)
        return
    pending_captchas.pop((uid, gid), None)
    await callback.answer("✅ Верно!")
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await register_participant(callback.message, gid, callback.from_user)


async def finish_giveaway(giveaway_id: str):
    g = giveaways.get(giveaway_id)
    if not g or g["ended"]:
        return
    g["ended"] = True
    pids = list(g["participants"].keys())
    if not pids:
        return
    n = min(g["winners_count"], len(pids))
    winners = random.sample(pids, n)
    lines = []
    for uid in winners:
        p = g["participants"][uid]
        first_name = p.get("first_name", "Участник")
        if p.get("username"):
            lines.append(f"🎉 @{p['username']}")
        else:
            lines.append(f'🎉 <a href="tg://user?id={uid}">{first_name}</a>')
    text = "🏆 Розыгрыш завершён!\n\n" + "\n".join(lines)
    try:
        await bot.send_message(g["channel_id"], text, parse_mode="HTML")
    except Exception as e:
        print(f"Error sending winner: {e}")


async def start_dummy_server():
    port = int(os.environ.get("PORT", 10000))
    app = web.Application()
    app.router.add_get("/", lambda r: web.Response(text="Bot is running"))
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()


async def main():
    asyncio.create_task(start_dummy_server())
    await bot.delete_webhook(drop_pending_updates=True)

    base_commands = [
        BotCommand(command="start", description="🚀 Запустить бота"),
        BotCommand(command="create", description="📝 Создать событие"),
        BotCommand(command="mychannel", description="📖 Мои каналы"),
        BotCommand(command="promo", description="🎁 Промокод"),
        BotCommand(command="earn", description="💰 Заработать"),
        BotCommand(command="balance", description="⭐ Баланс"),
        BotCommand(command="withdraw", description="💸 Вывести звёзды"),
    ]
    await bot.set_my_commands(base_commands)

    admin_commands = base_commands + [
        BotCommand(command="admin", description="🛠 Админ панель"),
    ]
    for aid in ADMIN_IDS:
        try:
            await bot.set_my_commands(
                admin_commands,
                scope=BotCommandScopeChat(chat_id=aid),
            )
        except Exception:
            pass

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())

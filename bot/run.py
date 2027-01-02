from aiogram import Bot, Dispatcher, types
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest
from func.answer_format import LIMIT, messages as split_answer
from aiogram.filters.command import Command, CommandStart
from aiogram.types import Message
from aiogram.utils.keyboard import InlineKeyboardBuilder
import func.interactions
from func.interactions import *
from func import web_search

import asyncio
import traceback
import io
import base64
import sqlite3
import os
import aiohttp
import logging

# -----------------------------------------------------------------------------
# LOGGING
# -----------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)

# -----------------------------------------------------------------------------
# BOT INIT
# -----------------------------------------------------------------------------

bot = Bot(token=token)
dp = Dispatcher()


@dp.update.outer_middleware()
async def only_allowed(handler, event, data):
    """One door for everything: commands and buttons had no check of their own, so anyone could pull or delete models."""
    user, chat = data.get("event_from_user"), data.get("event_chat")
    known = func.interactions.admin_ids + func.interactions.allowed_ids  # ADMIN_IDS and USER_IDS, never who registered himself
    if user and (user.id in known or (allow_all_users_in_groups and event.message and chat.type in ("group", "supergroup")
                                      and not (event.message.text or event.message.caption or "").lstrip().startswith("/"))):
        return await handler(event, data)
    if event.callback_query:
        await event.callback_query.answer("Access Denied")
    elif event.message and chat.type == "private":
        await event.message.answer("Access Denied")

start_kb = InlineKeyboardBuilder()
settings_kb = InlineKeyboardBuilder()

# -----------------------------------------------------------------------------
# KEYBOARDS
# -----------------------------------------------------------------------------

start_kb.row(
    types.InlineKeyboardButton(text="ℹ️ About", callback_data="about"),
    types.InlineKeyboardButton(text="⚙️ Settings", callback_data="settings"),
    types.InlineKeyboardButton(text="📝 Register", callback_data="register"),
)

settings_kb.row(
    types.InlineKeyboardButton(text="🔄 Switch LLM", callback_data="switchllm"),
    types.InlineKeyboardButton(text="🗑️ Delete LLM", callback_data="delete_model"),
)

settings_kb.row(
    types.InlineKeyboardButton(
        text="📋 Select System Prompt",
        callback_data="select_prompt"
    ),
    types.InlineKeyboardButton(
        text="🗑️ Delete System Prompt",
        callback_data="delete_prompt"
    ),
)

settings_kb.row(
    types.InlineKeyboardButton(
        text="📋 List Users and remove User",
        callback_data="list_users"
    ),
)

# -----------------------------------------------------------------------------
# COMMANDS
# -----------------------------------------------------------------------------

commands = [
    types.BotCommand(command="start", description="Start"),
    types.BotCommand(command="reset", description="Reset Chat"),
    types.BotCommand(command="history", description="Look through messages"),
    types.BotCommand(command="pullmodel", description="Pull a model from Ollama"),
    types.BotCommand(command="addglobalprompt", description="Add a global prompt"),
    types.BotCommand(command="addprivateprompt", description="Add a private prompt"),
]

# -----------------------------------------------------------------------------
# GLOBALS
# -----------------------------------------------------------------------------

ACTIVE_CHATS = {}
NEWS_SHOWN = {}  # the last news list of each user
ACTIVE_CHATS_LOCK = contextLock()

modelname = os.getenv("INITMODEL")

mention = None

# Per-user selected prompts
selected_prompt_ids = {}

CHAT_TYPE_GROUP = "group"
CHAT_TYPE_SUPERGROUP = "supergroup"

# -----------------------------------------------------------------------------
# DATABASE
# -----------------------------------------------------------------------------

def init_db():
    conn = sqlite3.connect("users.db")
    c = conn.cursor()

    c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            name TEXT
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS chats (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            role TEXT,
            content TEXT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS system_prompts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            prompt TEXT,
            is_global BOOLEAN,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
        )
    """)

    conn.commit()
    conn.close()


def register_user(user_id, user_name):
    conn = sqlite3.connect("users.db")
    c = conn.cursor()

    c.execute(
        "INSERT OR REPLACE INTO users VALUES (?, ?)",
        (user_id, user_name)
    )

    conn.commit()
    conn.close()


def save_chat_message(user_id, role, content):
    conn = sqlite3.connect("users.db")
    c = conn.cursor()

    c.execute(
        "INSERT INTO chats (user_id, role, content) VALUES (?, ?, ?)",
        (user_id, role, content)
    )

    conn.commit()
    conn.close()

# -----------------------------------------------------------------------------
# CALLBACKS
# -----------------------------------------------------------------------------

@dp.callback_query(lambda query: query.data == "register")
async def register_callback_handler(query: types.CallbackQuery):
    user_id = query.from_user.id
    user_name = query.from_user.full_name

    register_user(user_id, user_name)

    await query.answer("You have been registered successfully!")


async def get_bot_info():
    global mention

    if mention is None:
        get = await bot.get_me()
        mention = f"@{get.username}"

    return mention

# -----------------------------------------------------------------------------
# START
# -----------------------------------------------------------------------------

@dp.message(CommandStart())
async def command_start_handler(message: Message) -> None:
    start_message = f"Welcome, <b>{message.from_user.full_name}</b>!"

    await message.answer(
        start_message,
        parse_mode=ParseMode.HTML,
        reply_markup=start_kb.as_markup(),
        disable_web_page_preview=True,
    )

# -----------------------------------------------------------------------------
# RESET
# -----------------------------------------------------------------------------

@dp.message(Command("reset"))
async def command_reset_handler(message: Message) -> None:
    if message.from_user.id in allowed_ids:

        async with ACTIVE_CHATS_LOCK:
            ACTIVE_CHATS.pop(message.from_user.id, None)

        logging.info(
            f"Chat reset for {message.from_user.first_name}"
        )

        await bot.send_message(
            chat_id=message.chat.id,
            text="Chat has been reset",
        )

# -----------------------------------------------------------------------------
# HISTORY
# -----------------------------------------------------------------------------

@dp.message(Command("history"))
async def command_get_context_handler(message: Message) -> None:
    if message.from_user.id in allowed_ids:

        # What someone said in private is not for a group to read
        if message.chat.type != "private":

            await bot.send_message(
                chat_id=message.chat.id,
                text="Send me /history in a private chat.",
            )

        elif ACTIVE_CHATS.get(message.from_user.id, {}).get("messages"):

            messages = ACTIVE_CHATS.get(
                message.from_user.id
            )["messages"]

            context = ""

            for msg in messages:
                context += (
                    f"*{msg['role'].capitalize()}*: "
                    f"{web_search.typed(msg['content'])}\n"
                )

            # Telegram takes 4096 characters at most: cut at a line end or a space where there is one
            while context.strip():

                cut = len(context)

                if cut > LIMIT:
                    cut = max(context.rfind("\n", 0, LIMIT), context.rfind(" ", 0, LIMIT))
                    cut = cut if cut > LIMIT // 2 else LIMIT

                await bot.send_message(
                    chat_id=message.chat.id,
                    text=context[:cut],
                    parse_mode=None,
                )

                context = context[cut:]

        else:
            await bot.send_message(
                chat_id=message.chat.id,
                text="No chat history available for this user",
            )

# -----------------------------------------------------------------------------
# PROMPTS
# -----------------------------------------------------------------------------

@dp.message(Command("addglobalprompt"))
async def add_global_prompt_handler(message: Message):

    prompt_text = (
        message.text.split(maxsplit=1)[1]
        if len(message.text.split()) > 1
        else None
    )

    if prompt_text:
        add_system_prompt(
            message.from_user.id,
            prompt_text,
            True
        )

        await message.answer(
            "Global prompt added successfully."
        )

    else:
        await message.answer(
            "Please provide a prompt text to add."
        )


@dp.message(Command("addprivateprompt"))
async def add_private_prompt_handler(message: Message):

    prompt_text = (
        message.text.split(maxsplit=1)[1]
        if len(message.text.split()) > 1
        else None
    )

    if prompt_text:
        add_system_prompt(
            message.from_user.id,
            prompt_text,
            False
        )

        await message.answer(
            "Private prompt added successfully."
        )

    else:
        await message.answer(
            "Please provide a prompt text to add."
        )

# -----------------------------------------------------------------------------
# MODEL MANAGEMENT
# -----------------------------------------------------------------------------

@dp.message(Command("pullmodel"))
async def pull_model_handler(message: Message) -> None:

    model_name = (
        message.text.split(maxsplit=1)[1]
        if len(message.text.split()) > 1
        else None
    )

    logging.info(f"Downloading model: {model_name}")

    if model_name:

        response = await manage_model("pull", model_name)

        if response.status == 200:
            await message.answer(
                f"Model '{model_name}' is being pulled."
            )

        else:
            await message.answer(
                f"Failed to pull model '{model_name}': "
                f"{response.reason}"
            )

    else:
        await message.answer(
            "Please provide a model name to pull."
        )

# -----------------------------------------------------------------------------
# SETTINGS
# -----------------------------------------------------------------------------

@dp.callback_query(lambda query: query.data == "settings")
async def settings_callback_handler(query: types.CallbackQuery):

    await bot.send_message(
        chat_id=query.message.chat.id,
        text="Choose the right option.",
        parse_mode=ParseMode.HTML,
        disable_web_page_preview=True,
        reply_markup=settings_kb.as_markup(),
    )

# -----------------------------------------------------------------------------
# SWITCH LLM
# -----------------------------------------------------------------------------

@dp.callback_query(lambda query: query.data == "switchllm")
async def switchllm_callback_handler(query: types.CallbackQuery):

    models = await model_list()

    switchllm_builder = InlineKeyboardBuilder()

    for model in models:

        current_model_name = model["name"]

        modelfamilies = ""

        if model["details"]["families"]:

            modelicon = {
                "llama": "🦙",
                "clip": "📷"
            }

            try:
                modelfamilies = "".join(
                    [
                        modelicon[family]
                        for family in model["details"]["families"]
                    ]
                )

            except KeyError:
                modelfamilies = "✨"

        switchllm_builder.row(
            types.InlineKeyboardButton(
                text=f"{current_model_name} {modelfamilies}",
                callback_data=f"model_{current_model_name}"
            )
        )

    await query.message.edit_text(
        (
            f"{len(models)} models available.\n"
            f"🦙 = Regular\n"
            f"🦙📷 = Multimodal"
        ),
        reply_markup=switchllm_builder.as_markup(),
    )

# -----------------------------------------------------------------------------
# MODEL SELECT
# -----------------------------------------------------------------------------

@dp.callback_query(lambda query: query.data.startswith("model_"))
async def model_callback_handler(query: types.CallbackQuery):

    global modelname

    modelname = query.data.split("model_")[1]

    await query.answer(
        f"Chosen model: {modelname}"
    )

# -----------------------------------------------------------------------------
# ABOUT
# -----------------------------------------------------------------------------

@dp.callback_query(lambda query: query.data == "about")
@perms_admins
async def about_callback_handler(query: types.CallbackQuery):

    dotenv_model = os.getenv("INITMODEL")

    global modelname

    await bot.send_message(
        chat_id=query.message.chat.id,
        text=(
            f"<b>Your LLMs</b>\n"
            f"Currently using: <code>{modelname}</code>\n"
            f"Default in .env: <code>{dotenv_model}</code>\n"
            f"This project is under "
            f"<a href='https://github.com/ruecat/ollama-telegram/blob/main/LICENSE'>"
            f"MIT License.</a>\n"
            f"<a href='https://github.com/ruecat/ollama-telegram'>"
            f"Source Code</a>"
        ),
        parse_mode=ParseMode.HTML,
        disable_web_page_preview=True,
    )

# -----------------------------------------------------------------------------
# USER LIST
# -----------------------------------------------------------------------------

@dp.callback_query(lambda query: query.data == "list_users")
@perms_admins
async def list_users_callback_handler(query: types.CallbackQuery):

    users = get_all_users_from_db()

    user_kb = InlineKeyboardBuilder()

    for user_id, user_name in users:

        user_kb.row(
            types.InlineKeyboardButton(
                text=f"{user_name} ({user_id})",
                callback_data=f"remove_{user_id}"
            )
        )

    user_kb.row(
        types.InlineKeyboardButton(
            text="Cancel",
            callback_data="cancel_remove"
        )
    )

    await query.message.answer(
        "Select a user to remove:",
        reply_markup=user_kb.as_markup()
    )

# -----------------------------------------------------------------------------
# REMOVE USER
# -----------------------------------------------------------------------------

@dp.callback_query(lambda query: query.data.startswith("remove_"))
@perms_admins
async def remove_user_from_list_handler(query: types.CallbackQuery):

    user_id = int(query.data.split("_")[1])

    if remove_user_from_db(user_id):

        await query.answer(
            f"User {user_id} has been removed."
        )

        await query.message.edit_text(
            f"User {user_id} has been removed."
        )

    else:
        await query.answer(
            f"User {user_id} not found."
        )

# -----------------------------------------------------------------------------
# CANCEL REMOVE
# -----------------------------------------------------------------------------

@dp.callback_query(lambda query: query.data == "cancel_remove")
@perms_admins
async def cancel_remove_handler(query: types.CallbackQuery):

    await query.message.edit_text(
        "User removal cancelled."
    )

# -----------------------------------------------------------------------------
# SELECT PROMPT
# -----------------------------------------------------------------------------

@dp.callback_query(lambda query: query.data == "select_prompt")
async def select_prompt_callback_handler(
    query: types.CallbackQuery
):

    prompts = get_system_prompts(
        user_id=query.from_user.id
    )

    prompt_kb = InlineKeyboardBuilder()

    for prompt in prompts:

        prompt_id, _, prompt_text, _, _ = prompt

        prompt_kb.row(
            types.InlineKeyboardButton(
                text=prompt_text,
                callback_data=f"prompt_{prompt_id}"
            )
        )

    await query.message.edit_text(
        f"{len(prompts)} system prompts available.",
        reply_markup=prompt_kb.as_markup()
    )

# -----------------------------------------------------------------------------
# PROMPT SELECT CALLBACK
# -----------------------------------------------------------------------------

@dp.callback_query(lambda query: query.data.startswith("prompt_"))
async def prompt_callback_handler(query: types.CallbackQuery):

    prompt_id = int(query.data.split("prompt_")[1])

    selected_prompt_ids[query.from_user.id] = prompt_id

    await query.answer(
        f"Selected prompt ID: {prompt_id}"
    )

# -----------------------------------------------------------------------------
# DELETE PROMPT
# -----------------------------------------------------------------------------

@dp.callback_query(lambda query: query.data == "delete_prompt")
async def delete_prompt_callback_handler(
    query: types.CallbackQuery
):

    prompts = get_system_prompts(
        user_id=query.from_user.id
    )

    delete_prompt_kb = InlineKeyboardBuilder()

    for prompt in prompts:

        prompt_id, _, prompt_text, _, _ = prompt

        delete_prompt_kb.row(
            types.InlineKeyboardButton(
                text=prompt_text,
                callback_data=f"delete_prompt_{prompt_id}"
            )
        )

    await query.message.edit_text(
        (
            f"{len(prompts)} system prompts "
            f"available for deletion."
        ),
        reply_markup=delete_prompt_kb.as_markup()
    )

# -----------------------------------------------------------------------------
# DELETE PROMPT CONFIRM
# -----------------------------------------------------------------------------

@dp.callback_query(
    lambda query: query.data.startswith("delete_prompt_")
)
async def delete_prompt_confirm_handler(
    query: types.CallbackQuery
):

    prompt_id = int(
        query.data.split("delete_prompt_")[1]
    )

    delete_ystem_prompt(prompt_id)

    await query.answer(
        f"Deleted prompt ID: {prompt_id}"
    )

# -----------------------------------------------------------------------------
# DELETE MODEL
# -----------------------------------------------------------------------------

@dp.callback_query(lambda query: query.data == "delete_model")
async def delete_model_callback_handler(
    query: types.CallbackQuery
):

    models = await model_list()

    delete_model_kb = InlineKeyboardBuilder()

    for model in models:

        current_model_name = model["name"]

        delete_model_kb.row(
            types.InlineKeyboardButton(
                text=current_model_name,
                callback_data=f"delete_model_{current_model_name}"
            )
        )

    await query.message.edit_text(
        f"{len(models)} models available for deletion.",
        reply_markup=delete_model_kb.as_markup()
    )

# -----------------------------------------------------------------------------
# DELETE MODEL CONFIRM
# -----------------------------------------------------------------------------

@dp.callback_query(
    lambda query: query.data.startswith("delete_model_")
)
async def delete_model_confirm_handler(
    query: types.CallbackQuery
):

    current_model_name = query.data.split(
        "delete_model_"
    )[1]

    response = await manage_model(
        "delete",
        current_model_name
    )

    if response.status == 200:

        await query.answer(
            f"Deleted model: {current_model_name}"
        )

    else:

        await query.answer(
            f"Failed to delete model: "
            f"{current_model_name}"
        )

# -----------------------------------------------------------------------------
# MAIN MESSAGE ROUTER
# -----------------------------------------------------------------------------

@dp.message()
@perms_allowed
async def handle_message(message: types.Message):

    await get_bot_info()

    user_text = message.text or message.caption or ""

    # -------------------------------------------------------------------------
    # WEB SEARCH: "search ..." always, otherwise when the question needs it
    # -------------------------------------------------------------------------

    results = []

    system_instruction = ""

    effective_user_prompt = user_text

    for_bot = (
        message.chat.type == "private"
        or await is_mentioned_in_group_or_supergroup(message)
    )

    if for_bot and user_text and not message.photo:

        if user_text.lower().startswith("search "):

            query = effective_user_prompt = user_text[7:].strip()

            headline = ""

            if not query:

                await message.answer(
                    "Please provide a search query."
                )

                return

        else:

            await bot.send_chat_action(
                message.chat.id,
                "typing"
            )

            asked = user_text.replace(mention or "", "").strip()

            headline = web_search.follow_up(
                asked,
                NEWS_SHOWN.get(message.from_user.id, [])
            )

            query = headline or await web_search.decide(
                asked,
                modelname,
                f"http://{ollama_base_url}:{ollama_port}"
            )

            if headline:
                effective_user_prompt = f"{asked} ({headline})"

        if query:

            await bot.send_message(
                message.chat.id,
                "🔍 Searching the web...",
                parse_mode=None
            )

            results, news = await web_search.search(query, False if headline else None)

            if results and news:

                found = web_search.headlines(results)

                NEWS_SHOWN[message.from_user.id] = results

                await send_response(
                    message,
                    found
                )

                # Kept in the conversation, so that "tell me more about 3" works
                async with ACTIVE_CHATS_LOCK:

                    chat = ACTIVE_CHATS.setdefault(
                        message.from_user.id,
                        {"model": modelname, "messages": [], "stream": True}
                    )

                    chat["messages"] += [
                        {"role": "user", "content": query, "images": []},
                        {"role": "assistant", "content": found}
                    ]

                return

            if results:
                system_instruction = web_search.prepare(results)
            else:
                await bot.send_message(
                    message.chat.id,
                    "The web search found nothing. I answer from memory, which can be old.",
                    parse_mode=None
                )

    # -------------------------------------------------------------------------
    # PRIVATE CHAT
    # -------------------------------------------------------------------------

    if message.chat.type == "private":

        prompt = (
            f"{system_instruction}"
            f"User Question: "
            f"{effective_user_prompt}"
        )

        await ollama_request(
            message,
            prompt=prompt,
            results=results
        )

        return

    # -------------------------------------------------------------------------
    # GROUP / SUPERGROUP
    # -------------------------------------------------------------------------

    elif await is_mentioned_in_group_or_supergroup(
        message
    ):

        thread = await collect_message_thread(
            message
        )

        prompt = (
            f"{system_instruction}"
            f"{format_thread_for_prompt(thread)}"
        )

        await ollama_request(
            message,
            prompt,
            results
        )

# -----------------------------------------------------------------------------
# GROUP MENTION DETECTION
# -----------------------------------------------------------------------------

async def is_mentioned_in_group_or_supergroup(
    message: types.Message
):

    if message.chat.type not in [
        CHAT_TYPE_GROUP,
        CHAT_TYPE_SUPERGROUP
    ]:
        return False

    is_mentioned = (
        (
            message.text
            and message.text.startswith(mention)
        )
        or
        (
            message.caption
            and message.caption.startswith(mention)
        )
    )

    is_reply_to_bot = (
        message.reply_to_message
        and message.reply_to_message.from_user.id == bot.id
    )

    return is_mentioned or is_reply_to_bot

# -----------------------------------------------------------------------------
# THREAD COLLECTION
# -----------------------------------------------------------------------------

async def collect_message_thread(
    message: types.Message,
    thread=None
):

    if thread is None:
        thread = []

    current = message

    while current:
        thread.insert(0, current)
        current = current.reply_to_message

    return thread

# -----------------------------------------------------------------------------
# THREAD FORMATTER
# -----------------------------------------------------------------------------

def format_thread_for_prompt(thread):

    prompt = "Conversation thread:\n\n"

    for msg in thread:

        sender = (
            "User"
            if msg.from_user.id != bot.id
            else "Bot"
        )

        content = (
            msg.text
            or msg.caption
            or "[No text content]"
        )

        prompt += (
            f"{sender}: {content}\n\n"
        )

    prompt += "History:"

    return prompt

# -----------------------------------------------------------------------------
# IMAGE PROCESSING
# -----------------------------------------------------------------------------

async def process_image(message):

    image_base64 = ""

    if message.content_type == "photo":

        image_buffer = io.BytesIO()

        await bot.download(
            message.photo[-1],
            destination=image_buffer
        )

        image_base64 = base64.b64encode(
            image_buffer.getvalue()
        ).decode("utf-8")

    return image_base64

# -----------------------------------------------------------------------------
# ACTIVE CHAT BUILDER
# -----------------------------------------------------------------------------

async def add_prompt_to_active_chats(
    message,
    prompt,
    image_base64,
    modelname,
    system_prompt=None
):

    async with ACTIVE_CHATS_LOCK:

        messages = []

        if system_prompt:

            existing_system_messages = [
                msg
                for msg in ACTIVE_CHATS.get(
                    message.from_user.id,
                    {}
                ).get("messages", [])
                if msg.get("role") == "system"
            ]

            if not existing_system_messages:

                messages.append({
                    "role": "system",
                    "content": system_prompt
                })

        if ACTIVE_CHATS.get(message.from_user.id):

            messages.extend([
                msg
                for msg in ACTIVE_CHATS[
                    message.from_user.id
                ].get("messages", [])
                if msg.get("role") != "system"
            ])

        messages.append({
            "role": "user",
            "content": prompt,
            "images": (
                [image_base64]
                if image_base64
                else []
            ),
        })

        ACTIVE_CHATS[message.from_user.id] = {
            "model": modelname,
            "messages": messages,
            "stream": True,
        }

# -----------------------------------------------------------------------------
# RESPONSE HANDLER
# -----------------------------------------------------------------------------

async def handle_response(
    message,
    response_data,
    full_response,
    results=()
):

    full_response_stripped = full_response.strip()

    if full_response_stripped == "":
        return

    if response_data.get("done"):

        links = (
            f"{web_search.sources(results, full_response_stripped)}\n\n"
            if results else ""
        )

        text = (
            f"{full_response_stripped}\n\n"
            f"{links}"
            f"⚙️ {modelname}\n"
            f"Generated in "
            f"{response_data.get('total_duration') / 1e9:.2f}s."
        )

        await send_response(
            message,
            text
        )

        async with ACTIVE_CHATS_LOCK:

            if ACTIVE_CHATS.get(
                message.from_user.id
            ) is not None:

                ACTIVE_CHATS[
                    message.from_user.id
                ]["messages"].append({
                    "role": "assistant",
                    "content": full_response_stripped
                })

        # Only the length: the answer itself does not belong in the server's log
        logging.info(
            f"[Response]: {len(full_response_stripped)} characters "
            f"for {message.from_user.id}"
        )

        return True

    return False

# -----------------------------------------------------------------------------
# SEND RESPONSE
# -----------------------------------------------------------------------------

async def send_response(message, text):

    for shown, plain in split_answer(text):

        try:
            await bot.send_message(
                chat_id=message.chat.id,
                text=shown,
                parse_mode=ParseMode.HTML,
            )

        except TelegramBadRequest:
            await bot.send_message(
                chat_id=message.chat.id,
                text=plain,
                parse_mode=None,
            )

# -----------------------------------------------------------------------------
# OLLAMA REQUEST
# -----------------------------------------------------------------------------

async def ollama_request(
    message: types.Message,
    prompt: str = None,
    results=()
):

    try:

        full_response = ""

        await bot.send_chat_action(
            message.chat.id,
            "typing"
        )

        image_base64 = await process_image(
            message
        )

        if prompt is None:
            prompt = (
                message.text
                or message.caption
            )

        system_prompt = None

        selected_prompt_id = selected_prompt_ids.get(
            message.from_user.id
        )

        if selected_prompt_id is not None:

            system_prompts = get_system_prompts(
                user_id=message.from_user.id,
                is_global=None
            )

            if system_prompts:

                for sp in system_prompts:

                    if sp[0] == selected_prompt_id:
                        system_prompt = sp[2]
                        break

                if system_prompt is None:

                    logging.warning(
                        f"Selected prompt ID "
                        f"{selected_prompt_id} "
                        f"not found for user "
                        f"{message.from_user.id}"
                    )

        save_chat_message(
            message.from_user.id,
            "user",
            prompt
        )

        await add_prompt_to_active_chats(
            message,
            prompt,
            image_base64,
            modelname,
            system_prompt
        )

        logging.info(
            f"[OllamaAPI]: Processing "
            f"{len(prompt or '')} characters "
            f"for "
            f"{message.from_user.first_name} "
            f"{message.from_user.last_name}"
        )

        payload = ACTIVE_CHATS.get(
            message.from_user.id
        )

        async for response_data in generate(
            payload,
            modelname,
            prompt
        ):

            msg = response_data.get("message")

            if msg is None:
                continue

            chunk = msg.get("content", "")

            full_response += chunk

            if (
                any([
                    c in chunk
                    for c in ".\n!?"
                ])
                or response_data.get("done")
            ):

                if await handle_response(
                    message,
                    response_data,
                    full_response,
                    results
                ):

                    save_chat_message(
                        message.from_user.id,
                        "assistant",
                        full_response
                    )

                    break

    except Exception:

        logging.exception(
            "[OllamaAPI-ERR] CAUGHT FAULT"
        )

        await bot.send_message(
            chat_id=message.chat.id,
            text="Something went wrong.",
            parse_mode=None,
        )

# -----------------------------------------------------------------------------
# MAIN
# -----------------------------------------------------------------------------

async def main():

    global allowed_ids

    init_db()

    # The people from ADMIN_IDS and USER_IDS too: with the database alone /reset and /history answered nobody
    allowed_ids = sorted({*admin_ids, *allowed_ids, *load_allowed_ids_from_db()})

    logging.info(
        f"Loaded allowed_ids: {allowed_ids}"
    )

    await bot.set_my_commands(commands)

    await dp.start_polling(
        bot,
        skip_updates=True
    )

# -----------------------------------------------------------------------------
# ENTRYPOINT
# -----------------------------------------------------------------------------

if __name__ == "__main__":
    asyncio.run(main())

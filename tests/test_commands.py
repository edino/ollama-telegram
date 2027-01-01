"""python3 tests/test_commands.py: /reset and /history answer after the start, /history stays private, a user can be removed. No network."""
import asyncio, os, pathlib, sys, tempfile, time
os.environ.update(TOKEN="1000:" + "A" * 35, ADMIN_IDS="1", USER_IDS="1,2", ALLOW_ALL_USERS_IN_GROUPS="0")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "bot"))
os.chdir(tempfile.mkdtemp())  # users.db is made where the bot runs
import run
import func.interactions as inter
from aiogram.types import Update

sent = []
async def telegram(bot, method, timeout=None):
    sent.append((getattr(method, "chat_id", None), getattr(method, "text", "")))
    return True
run.bot.session.make_request = telegram
async def nothing(*x, **y): pass

async def command(text, group=False, n=[0]):
    n[0] += 1
    sent.clear()
    await run.dp.feed_update(run.bot, Update.model_validate({"update_id": n[0], "message": {
        "message_id": n[0], "date": int(time.time()), "text": text, "from": {"id": 1, "is_bot": False, "first_name": "x"},
        "chat": {"id": -5, "type": "supergroup", "title": "g"} if group else {"id": 1, "type": "private"},
        "entities": [{"type": "bot_command", "offset": 0, "length": len(text)}]}}))
    return [t for _, t in sent]

async def main():
    # The real start, with an empty database
    run.bot.set_my_commands = run.dp.start_polling = nothing
    await run.main()
    assert await command("/history") == ["No chat history available for this user"], sent
    assert await command("/reset") == ["Chat has been reset"], sent

    long = [{"role": "user", "content": "secret " + "word " * 1500}, {"role": "assistant", "content": "x" * 9000 + " the end"}]
    run.ACTIVE_CHATS[1] = {"messages": long}
    said = await command("/history", group=True)
    assert len(said) == 1 and "secret" not in said[0] and "private chat" in said[0], str(said)[:300]
    parts = await command("/history")
    assert len(parts) > 3 and all(0 < len(p) <= 4096 for p in parts), [len(p) for p in parts]
    whole = "".join("".join(parts).split())
    assert whole == "".join(f"*{m['role'].capitalize()}*:{m['content']}" for m in long).replace(" ", ""), "text lost"

    run.register_user(2, "two")
    assert inter.remove_user_from_db(2) is True
    assert 2 not in inter.allowed_ids and 1 in inter.allowed_ids, inter.allowed_ids
    assert inter.remove_user_from_db(2) is False
    print("all good")
asyncio.run(main())

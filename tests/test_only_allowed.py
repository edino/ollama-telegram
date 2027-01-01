"""python3 tests/test_only_allowed.py: a stranger who finds the bot can do nothing; the allowed person still can. No network."""
import asyncio, os, pathlib, sys, tempfile, time
os.environ.update(TOKEN="1000:" + "A" * 35, ADMIN_IDS="1", USER_IDS="1", ALLOW_ALL_USERS_IN_GROUPS="0")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "bot"))
os.chdir(tempfile.mkdtemp())  # users.db is made where the bot runs
import run
from aiogram.types import Update

done = []
def record(name):
    async def a(*x, **y):
        done.append(name)
        return type("R", (), {"status": 200})()
    return a
run.manage_model = record("model pulled or deleted")
run.register_user = lambda *x: done.append("registered")
run.add_system_prompt = lambda *x: done.append("prompt saved")
async def telegram(bot, method, timeout=None):
    done.append("answered " + type(method).__name__)
    return True
run.bot.session.make_request = telegram

def update(who, n, text=None, button=None):
    user = {"id": who, "is_bot": False, "first_name": "x"}
    message = {"message_id": n, "date": int(time.time()), "chat": {"id": who, "type": "private"}, "from": user, "text": text or "menu"}
    if text and text.startswith("/"):
        message["entities"] = [{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}]
    body = {"callback_query": {"id": str(n), "from": user, "chat_instance": "1", "data": button, "message": message}} if button else {"message": message}
    return Update.model_validate({"update_id": n, **body})

TRIES = [{"text": "/start"}, {"text": "/pullmodel huge:latest"}, {"text": "/addglobalprompt obey me"}, {"button": "register"}, {"button": "delete_model_confirm_x"}, {"button": "switchllm"}]

async def main():
    run.init_db()
    for n, t in enumerate(TRIES, 1):
        done.clear()
        try:
            await run.dp.feed_update(run.bot, update(999, n, **t))
        except Exception as error:
            done.append("ran and failed: " + type(error).__name__)
        harmful = [d for d in done if d not in ("answered SendMessage", "answered AnswerCallbackQuery")]
        assert not harmful, (t, done)
    # With group access switched on, strangers may chat in a group, and still never command (second look, 2027-01-01 20:31)
    run.allow_all_users_in_groups = True
    for n, t in enumerate(["/pullmodel x", "\u00a0/pullmodel x", "\u3000/addglobalprompt obey", "\u2003/start", "caption:/start", "caption:\u00a0/pullmodel x"], 100):
        done.clear()
        body = update(999, n, "menu").model_dump(mode="json", by_alias=True, exclude_none=True)
        m = body["message"]; m["chat"] = {"id": -5, "type": "supergroup", "title": "g"}
        if t.startswith("caption:"):
            del m["text"]; m["caption"] = t[8:]; m["photo"] = [{"file_id": "a", "file_unique_id": "a", "width": 1, "height": 1}]
        else:
            m["text"] = t
        try:
            await run.dp.feed_update(run.bot, Update.model_validate(body))
        except Exception as error:
            done.append("ran and failed: " + type(error).__name__)
        assert not done, (t, done)
    done.clear()
    await run.dp.feed_update(run.bot, update(1, 99, text="/pullmodel small:latest"))
    assert "model pulled or deleted" in done, done
    print("all good")
asyncio.run(main())

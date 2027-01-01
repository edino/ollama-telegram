"""python3 tests/test_search_retry.py: what happens when the news source is silent? A stand-in search server, no network."""
import asyncio, os, pathlib, sys
from aiohttp import web
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "bot"))
os.environ["SEARXNG_URL"] = "http://127.0.0.1:8899/search"
from func.web_search import search
asked, silent = [], 0
async def answer(request):
    asked.append(request.query["categories"]); news = request.query["categories"] == "news"
    titles = ([] if len(asked) <= silent else ["Lisboa abre o ano", "Greve no metro de Lisboa"]) if news else ["MEO", "Notícias de Lisboa - SAPO"]
    return web.json_response({"results": [{"title": t, "url": "https://x", "content": ""} for t in titles]})
async def main():
    global silent
    app = web.Application(); app.router.add_get("/search", answer); runner = web.AppRunner(app); await runner.setup(); await web.TCPSite(runner, "127.0.0.1", 8899).start()
    for silent, titles, last in ((0, 2, "news"), (4, 2, "news"), (99, 1, "general")):
        asked.clear(); found, news = await search("top 2 news in Lisbon today")
        assert news and len(found) == titles and asked[-1] == last and "MEO" not in str(found), (silent, asked, found)
    await runner.cleanup(); print("all good")
asyncio.run(main())
